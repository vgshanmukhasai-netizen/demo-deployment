"""Embedding providers with incremental re-indexing support.

* ``TfidfEmbedder``   - local, zero-cost, works offline. Uses scikit-learn when
                        available and falls back automatically to a pure-NumPy
                        word (1-2 gram) + char (3-5 gram) TF-IDF implementation
                        so the platform runs out-of-the-box in any Python 3.10+
                        environment.
* ``BedrockEmbedder`` - Amazon Titan Text Embeddings v2 through Bedrock, used
                        in AWS for semantic recall.
"""
from __future__ import annotations

import json
import math
import pickle
import re
from collections import Counter
from pathlib import Path
from typing import Protocol, Sequence

import numpy as np

try:
    from scipy.sparse import csr_matrix, hstack, vstack  # type: ignore
    from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore

    HAS_SKLEARN = True
except Exception:  # pragma: no cover - pure-NumPy fallback
    HAS_SKLEARN = False
    csr_matrix = hstack = vstack = TfidfVectorizer = None  # type: ignore

_STOP_WORDS = frozenset(
    "a an the and or but if in on at to for of with by from is are was were be been being "
    "do does did can could will would should may might i me my we our you your it its this that "
    "these those what which who whom whose how when where why please tell give want know about".split()
)
_WORD_RE = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    name: str

    def fit(self, texts: Sequence[str]) -> "Embedder": ...

    def embed_documents(self, texts: Sequence[str]): ...

    def embed_new_documents(self, texts: Sequence[str]): ...

    def embed_query(self, text: str): ...

    def save(self, directory: Path) -> None: ...


class _NumpyTfidf:
    """Pure-NumPy word (1-2) + char_wb (3-4) sublinear TF-IDF with L2 normalization."""

    def __init__(self, max_features: int = 16000) -> None:
        self.max_features = max_features
        self.vocab: dict[str, int] = {}
        self.idf: np.ndarray = np.empty(0, dtype="float32")

    @staticmethod
    def _features(text: str) -> list[str]:
        low = text.lower()
        words = [w for w in _WORD_RE.findall(low) if w not in _STOP_WORDS]
        feats: list[str] = [f"w:{w}" for w in words]
        feats.extend(f"b:{words[i]}_{words[i + 1]}" for i in range(len(words) - 1))
        for tok in _WORD_RE.findall(low):
            padded = f" {tok} "
            for n in (3, 4):
                if len(padded) >= n:
                    feats.extend(f"c:{padded[i : i + n]}" for i in range(len(padded) - n + 1))
        return feats

    def fit(self, texts: Sequence[str]) -> "_NumpyTfidf":
        n_docs = max(1, len(texts))
        df: Counter[str] = Counter()
        for t in texts:
            df.update(set(self._features(t)))
        most_common = df.most_common(self.max_features)
        self.vocab = {term: idx for idx, (term, _) in enumerate(most_common)}
        self.idf = np.asarray(
            [math.log((1.0 + n_docs) / (1.0 + count)) + 1.0 for _, count in most_common],
            dtype="float32",
        )
        return self

    def transform(self, texts: Sequence[str]) -> np.ndarray:
        dim = len(self.vocab)
        mat = np.zeros((len(texts), dim), dtype="float32")
        if dim == 0:
            return mat
        vocab = self.vocab
        idf = self.idf
        for row_idx, text in enumerate(texts):
            counts = Counter(f for f in self._features(text) if f in vocab)
            if not counts:
                continue
            for feat, tf in counts.items():
                col = vocab[feat]
                mat[row_idx, col] = (1.0 + math.log(tf)) * idf[col]
            norm = float(np.linalg.norm(mat[row_idx]))
            if norm > 0.0:
                mat[row_idx] /= norm
        return mat


class TfidfEmbedder:
    name = "tfidf"

    def __init__(self) -> None:
        self.backend = "sklearn" if HAS_SKLEARN else "numpy"
        if HAS_SKLEARN:
            self.word = TfidfVectorizer(
                analyzer="word", ngram_range=(1, 2), sublinear_tf=True, stop_words="english", min_df=1
            )
            self.char = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=1)
            self._np = None
        else:
            self.word = None
            self.char = None
            self._np = _NumpyTfidf()
        self._fitted = False

    def fit(self, texts: Sequence[str]) -> "TfidfEmbedder":
        if self.backend == "sklearn":
            self.word.fit(texts)
            self.char.fit(texts)
        else:
            self._np.fit(texts)
        self._fitted = True
        return self

    def _transform(self, texts: Sequence[str]):
        if self.backend == "sklearn":
            return (hstack([self.word.transform(texts), self.char.transform(texts)]) * (1 / np.sqrt(2))).tocsr()
        return self._np.transform(texts)

    def embed_documents(self, texts: Sequence[str]):
        if not self._fitted:
            self.fit(texts)
        return self._transform(texts)

    def embed_new_documents(self, texts: Sequence[str]):
        """Embed only newly added or modified documents using the fitted vocabulary."""
        if not self._fitted:
            self.fit(texts)
        return self._transform(texts)

    def embed_query(self, text: str):
        return self._transform([text])

    def save(self, directory: Path) -> None:
        with (directory / "tfidf.pkl").open("wb") as fh:
            pickle.dump(self, fh)

    @staticmethod
    def load(directory: Path) -> "TfidfEmbedder":
        with (directory / "tfidf.pkl").open("rb") as fh:
            obj: TfidfEmbedder = pickle.load(fh)
        if getattr(obj, "backend", "sklearn") == "sklearn" and not HAS_SKLEARN:
            raise RuntimeError("Saved sklearn TF-IDF index requires rebuild for NumPy runtime")
        return obj


class BedrockEmbedder:
    name = "bedrock"

    def __init__(self, model_id: str, region: str, dimensions: int = 512) -> None:
        import boto3

        self.model_id = model_id
        self.dimensions = dimensions
        self.client = boto3.client("bedrock-runtime", region_name=region)

    def fit(self, texts: Sequence[str]) -> "BedrockEmbedder":
        return self

    def _embed(self, text: str) -> np.ndarray:
        body = json.dumps({"inputText": text[:8000], "dimensions": self.dimensions, "normalize": True})
        resp = self.client.invoke_model(modelId=self.model_id, body=body)
        vec = json.loads(resp["body"].read())["embedding"]
        return np.asarray(vec, dtype="float32")

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype="float32")
        return np.vstack([self._embed(t) for t in texts])

    def embed_new_documents(self, texts: Sequence[str]) -> np.ndarray:
        return self.embed_documents(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed(text).reshape(1, -1)

    def save(self, directory: Path) -> None:
        (directory / "bedrock_embedder.json").write_text(
            json.dumps({"model_id": self.model_id, "dimensions": self.dimensions})
        )


def make_embedder(provider: str, *, model_id: str = "", region: str = "") -> Embedder:
    if provider == "bedrock":
        return BedrockEmbedder(model_id=model_id, region=region)
    if provider == "tfidf":
        return TfidfEmbedder()
    raise ValueError(f"Unknown EMBEDDINGS_PROVIDER '{provider}' (use 'tfidf' or 'bedrock')")

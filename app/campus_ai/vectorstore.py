"""Persistent multi-tenant vector store with incremental delta updates.

Supports:
* Full build (``VectorStore.build``)
* Incremental delta update (``apply_delta``) that embeds ONLY newly added or
  modified documents and prunes deleted/outdated document IDs without
  re-embedding unchanged documents.
* Dense vectors (FAISS inner-product when installed, NumPy otherwise) and
  sparse CSR vectors (when scikit-learn/scipy are installed).
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import numpy as np

from .config import Settings
from .embeddings import BedrockEmbedder, Embedder, TfidfEmbedder, make_embedder
from .knowledge import Document, load_documents

log = logging.getLogger(__name__)

try:  # optional dependency
    import faiss  # type: ignore
except Exception:  # pragma: no cover
    faiss = None


@dataclass
class SearchResult:
    document: Document
    score: float


class VectorStore:
    def __init__(self, embedder: Embedder, documents: list[Document], vectors) -> None:
        self.embedder = embedder
        self.documents = list(documents)
        self.vectors = vectors
        self.is_sparse = hasattr(vectors, "tocsr")
        self._faiss = None
        self._rebuild_ann()

    def _rebuild_ann(self) -> None:
        self._faiss = None
        if not self.is_sparse and faiss is not None and len(self.documents) > 0:
            dense = np.ascontiguousarray(self.vectors, dtype="float32")
            self._faiss = faiss.IndexFlatIP(dense.shape[1])
            self._faiss.add(dense)

    # ------------------------------------------------------------------ build
    @classmethod
    def build(cls, documents: list[Document], embedder: Embedder) -> "VectorStore":
        texts = [d.text for d in documents]
        embedder.fit(texts)
        return cls(embedder, documents, embedder.embed_documents(texts))

    # --------------------------------------------------- incremental updates
    def apply_delta(
        self,
        *,
        upserts: list[Document] = (),
        delete_ids: set[str] | list[str] = (),
    ) -> dict[str, int]:
        """Incrementally update the vector store in place.

        Only ``upserts`` (added + modified documents) are embedded; unchanged
        vectors are reused directly and ``delete_ids`` are sliced out.
        """
        del_set = set(delete_ids)
        upsert_map = {d.id: d for d in upserts}
        replace_or_remove = del_set | set(upsert_map.keys())

        keep_indices = [i for i, d in enumerate(self.documents) if d.id not in replace_or_remove]
        kept_docs = [self.documents[i] for i in keep_indices]
        new_docs = list(upsert_map.values())

        if not kept_docs and not new_docs:
            return {"kept": 0, "embedded": 0, "deleted": len(del_set)}

        # Embed ONLY the added/modified documents
        new_vecs = self.embedder.embed_new_documents([d.text for d in new_docs]) if new_docs else None

        if self.is_sparse:
            from scipy.sparse import vstack

            parts = []
            if keep_indices:
                parts.append(self.vectors[keep_indices])
            if new_vecs is not None and len(new_docs) > 0:
                parts.append(new_vecs)
            combined = vstack(parts).tocsr()
        else:
            parts_np = []
            if keep_indices:
                parts_np.append(np.asarray(self.vectors)[keep_indices])
            if new_vecs is not None and len(new_docs) > 0:
                parts_np.append(np.asarray(new_vecs, dtype="float32"))
            combined = np.vstack(parts_np)

        self.documents = kept_docs + new_docs
        self.vectors = combined
        self._rebuild_ann()
        return {"kept": len(kept_docs), "embedded": len(new_docs), "deleted": len(del_set)}

    # ----------------------------------------------------------------- search
    def search(self, query: str, k: int = 4) -> list[SearchResult]:
        if not self.documents:
            return []
        q = self.embedder.embed_query(query)
        k = min(k, len(self.documents))
        if self._faiss is not None:
            scores, idx = self._faiss.search(np.asarray(q, dtype="float32"), k)
            pairs = zip(idx[0].tolist(), scores[0].tolist())
        else:
            sims = self.vectors @ q.T
            sims = np.asarray(sims.todense() if hasattr(sims, "todense") else sims).ravel()
            top = np.argsort(-sims)[:k]
            pairs = ((int(i), float(sims[i])) for i in top)
        return [SearchResult(self.documents[i], float(s)) for i, s in pairs if i >= 0]

    # ------------------------------------------------------------ persistence
    def save(self, directory: Path, fingerprint: str = "") -> None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "documents.json").write_text(
            json.dumps([d.to_dict() for d in self.documents], ensure_ascii=False), encoding="utf-8"
        )
        if self.is_sparse:
            from scipy.sparse import save_npz

            save_npz(directory / "vectors.npz", self.vectors)
        else:
            np.save(directory / "vectors.npy", np.asarray(self.vectors, dtype="float32"))
        self.embedder.save(directory)
        meta = {
            "provider": self.embedder.name,
            "sparse": self.is_sparse,
            "documents": len(self.documents),
            "fingerprint": fingerprint,
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        (directory / "meta.json").write_text(json.dumps(meta, indent=2))

    @classmethod
    def load(cls, directory: Path, settings: Settings) -> "VectorStore":
        meta = json.loads((directory / "meta.json").read_text())
        docs = [Document(**d) for d in json.loads((directory / "documents.json").read_text(encoding="utf-8"))]
        if meta["provider"] == "tfidf":
            embedder: Embedder = TfidfEmbedder.load(directory)
            if meta.get("sparse", (directory / "vectors.npz").exists()):
                from scipy.sparse import load_npz

                vectors = load_npz(directory / "vectors.npz").tocsr()
            else:
                vectors = np.load(directory / "vectors.npy")
        else:
            cfg = json.loads((directory / "bedrock_embedder.json").read_text())
            embedder = BedrockEmbedder(cfg["model_id"], settings.bedrock_region, cfg["dimensions"])
            vectors = np.load(directory / "vectors.npy")
        return cls(embedder, docs, vectors)


# ---------------------------------------------------------------------- S3 sync
def _split_s3(uri: str) -> tuple[str, str]:
    p = urlparse(uri)
    return p.netloc, p.path.lstrip("/").rstrip("/")


def download_prefix(uri: str, target: Path) -> int:
    """Copy every object under s3://bucket/prefix into ``target``. Returns file count."""
    import boto3

    bucket, prefix = _split_s3(uri)
    s3 = boto3.client("s3")
    count = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix + "/"):
        for obj in page.get("Contents", []):
            rel = obj["Key"][len(prefix) + 1 :]
            if not rel or rel.endswith("/"):
                continue
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, obj["Key"], str(dest))
            count += 1
    return count


def upload_dir(directory: Path, uri: str) -> None:
    import boto3

    bucket, prefix = _split_s3(uri)
    s3 = boto3.client("s3")
    for f in directory.rglob("*"):
        if f.is_file():
            s3.upload_file(str(f), bucket, f"{prefix}/{f.relative_to(directory).as_posix()}")


def data_fingerprint(data_dir: Path) -> str:
    """Hash of every CSV/JSON/MD knowledge file in ``data_dir``."""
    h = hashlib.sha256()
    for ext in ("*.csv", "*.json", "*.md", "*.txt"):
        for f in sorted(data_dir.glob(ext)):
            h.update(f.name.encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


def _matches(directory: Path, provider: str, fingerprint: str) -> bool:
    meta_file = directory / "meta.json"
    if not meta_file.exists():
        return False
    try:
        meta = json.loads(meta_file.read_text())
    except Exception:
        return False
    return meta.get("provider") == provider and meta.get("fingerprint") == fingerprint


def load_or_build(settings: Settings) -> VectorStore:
    """Return a vector index that matches the current knowledge base."""
    s3 = settings.knowledge_s3_uri.rstrip("/")
    if s3:
        try:
            n = download_prefix(s3 + "/data", settings.data_dir)
            log.info("Synced %d knowledge-base files from %s/data", n, s3)
        except Exception as exc:  # pragma: no cover
            log.warning("Could not sync knowledge base from S3, using bundled data: %s", exc)

    provider = settings.embeddings_provider
    fingerprint = data_fingerprint(settings.data_dir)
    index_dir = settings.index_dir

    if _matches(index_dir, provider, fingerprint):
        try:
            log.info("Using local %s index at %s", provider, index_dir)
            return VectorStore.load(index_dir, settings)
        except Exception as exc:
            log.warning("Local index incompatible (%s), rebuilding", exc)

    if s3:
        cache_dir = index_dir.parent / (index_dir.name + "-s3")
        try:
            download_prefix(f"{s3}/index/{provider}-{fingerprint}", cache_dir)
            if _matches(cache_dir, provider, fingerprint):
                log.info("Using cached %s index from S3", provider)
                return VectorStore.load(cache_dir, settings)
        except Exception as exc:  # pragma: no cover
            log.warning("No usable cached index in S3: %s", exc)

    docs = load_documents(settings.data_dir)
    embedder = make_embedder(provider, model_id=settings.bedrock_embed_model_id, region=settings.bedrock_region)
    log.info("Building %s index over %d documents", embedder.name, len(docs))
    store = VectorStore.build(docs, embedder)
    try:
        store.save(index_dir, fingerprint)
        if s3:
            upload_dir(index_dir, f"{s3}/index/{provider}-{fingerprint}")
    except Exception as exc:
        log.warning("Could not persist index: %s", exc)
    return store

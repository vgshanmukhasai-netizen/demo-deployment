"""Build the vector index + intent model, optionally uploading them to S3.

    python scripts/build_index.py                         # local TF-IDF index
    EMBEDDINGS_PROVIDER=bedrock python scripts/build_index.py --upload s3://bucket/knowledge
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campus_ai.config import get_settings  # noqa: E402
from campus_ai.embeddings import make_embedder  # noqa: E402
from campus_ai.intent import IntentClassifier  # noqa: E402
from campus_ai.knowledge import load_documents  # noqa: E402
from campus_ai.vectorstore import VectorStore, data_fingerprint, upload_dir  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upload", help="s3://bucket/prefix to upload data/ and the index cache to")
    args = ap.parse_args()

    s = get_settings()
    t0 = time.perf_counter()
    docs = load_documents(s.data_dir)
    fingerprint = data_fingerprint(s.data_dir)
    embedder = make_embedder(s.embeddings_provider, model_id=s.bedrock_embed_model_id, region=s.bedrock_region)
    if s.index_dir.exists():
        shutil.rmtree(s.index_dir)
    store = VectorStore.build(docs, embedder)
    store.save(s.index_dir, fingerprint)
    IntentClassifier.train_from_csv(s.data_dir).save(s.index_dir / "intent.pkl")
    print(
        f"Built {embedder.name} index ({fingerprint}): {len(docs)} documents -> {s.index_dir} "
        f"in {time.perf_counter() - t0:.1f}s"
    )

    if args.upload:
        uri = args.upload.rstrip("/")
        upload_dir(s.data_dir, uri + "/data")
        upload_dir(s.index_dir, f"{uri}/index/{embedder.name}-{fingerprint}")
        print(f"Uploaded data and index to {uri}")


if __name__ == "__main__":
    main()

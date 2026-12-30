import os
import sys
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))


@pytest.fixture(scope="session", autouse=True)
def _local_env(tmp_path_factory):
    """Force the offline providers and a throwaway index directory."""
    os.environ["INDEX_DIR"] = str(tmp_path_factory.mktemp("index"))
    os.environ["EMBEDDINGS_PROVIDER"] = "tfidf"
    os.environ["LLM_PROVIDER"] = "extractive"
    os.environ["KNOWLEDGE_S3_URI"] = ""
    os.environ["EMIT_METRICS"] = "false"
    yield


@pytest.fixture(scope="session")
def assistant(_local_env):
    from campus_ai.rag import CampusAssistant

    return CampusAssistant.from_settings()

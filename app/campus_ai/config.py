"""Runtime configuration, read from environment variables.

Every setting has a safe local default so the assistant runs on a laptop with
no AWS account (TF-IDF embeddings + extractive answers). In AWS the ECS task
definition created by Terraform sets the Bedrock / S3 variables.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    app_name: str = "KL University Campus AI Assistant"
    environment: str = field(default_factory=lambda: _env("APP_ENV", "local"))

    # Knowledge base
    data_dir: Path = field(
        default_factory=lambda: Path(_env("DATA_DIR", str(_ROOT / "data" / "kl_university_datasets")))
    )
    index_dir: Path = field(default_factory=lambda: Path(_env("INDEX_DIR", str(_ROOT / "artifacts" / "index"))))
    # Optional s3://bucket/prefix holding a prebuilt index and/or the raw CSVs.
    knowledge_s3_uri: str = field(default_factory=lambda: _env("KNOWLEDGE_S3_URI", ""))

    # Providers: "tfidf" | "bedrock" for embeddings, "extractive" | "bedrock" for the LLM.
    embeddings_provider: str = field(default_factory=lambda: _env("EMBEDDINGS_PROVIDER", "tfidf"))
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "extractive"))
    aws_region: str = field(default_factory=lambda: _env("AWS_REGION", _env("AWS_DEFAULT_REGION", "ap-south-1")))
    # Bedrock may live in a different region from the app (model availability).
    bedrock_region: str = field(
        default_factory=lambda: _env("BEDROCK_REGION", _env("AWS_REGION", _env("AWS_DEFAULT_REGION", "us-east-1")))
    )
    bedrock_llm_model_id: str = field(
        default_factory=lambda: _env("BEDROCK_LLM_MODEL_ID", "amazon.nova-lite-v1:0")
    )
    bedrock_embed_model_id: str = field(
        default_factory=lambda: _env("BEDROCK_EMBED_MODEL_ID", "amazon.titan-embed-text-v2:0")
    )

    # Retrieval / generation
    top_k: int = field(default_factory=lambda: _env_int("TOP_K", 4))
    # Below this cosine score the assistant refuses instead of guessing.
    min_score: float = field(default_factory=lambda: _env_float("MIN_SCORE", 0.18))
    max_tokens: int = field(default_factory=lambda: _env_int("MAX_TOKENS", 400))
    temperature: float = field(default_factory=lambda: _env_float("TEMPERATURE", 0.1))

    # Observability: emit CloudWatch Embedded Metric Format lines on stdout.
    emit_metrics: bool = field(default_factory=lambda: _env("EMIT_METRICS", "false").lower() == "true")
    metrics_namespace: str = field(default_factory=lambda: _env("METRICS_NAMESPACE", "CampusAI"))

    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", "*"))


def get_settings() -> Settings:
    return Settings()

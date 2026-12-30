"""CloudWatch metrics via the Embedded Metric Format (EMF).

ECS ships container stdout to CloudWatch Logs (awslogs driver); CloudWatch
extracts any EMF JSON line into real metrics, so no SDK call or extra IAM
permission is needed on the request path.
"""
from __future__ import annotations

import json
import sys
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from .config import Settings
    from .rag import ChatResponse


def emit_metrics(settings: "Settings", resp: "ChatResponse") -> None:
    if not settings.emit_metrics:
        return
    top_score = resp.passages[0]["score"] if resp.passages else 0.0
    record = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": settings.metrics_namespace,
                    "Dimensions": [["Environment"], ["Environment", "Provider"]],
                    "Metrics": [
                        {"Name": "ResponseLatency", "Unit": "Milliseconds"},
                        {"Name": "RetrievalScore", "Unit": "None"},
                        {"Name": "Queries", "Unit": "Count"},
                        {"Name": "UngroundedAnswers", "Unit": "Count"},
                    ],
                }
            ],
        },
        "Environment": settings.environment,
        "Provider": resp.provider,
        "Intent": resp.intent,
        "ResponseLatency": resp.latency_ms,
        "RetrievalScore": top_score,
        "Queries": 1,
        "UngroundedAnswers": 0 if resp.grounded else 1,
    }
    sys.stdout.write(json.dumps(record) + "\n")
    sys.stdout.flush()

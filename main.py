"""Root ASGI entrypoint for Vercel / Uvicorn when deployed from repository root."""
from __future__ import annotations

import sys
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parent / "app"
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from campus_ai.api import app  # noqa: E402

__all__ = ["app"]

"""ASGI entrypoint for Vercel / Uvicorn when Root Directory is ``app/``."""
from __future__ import annotations

from campus_ai.api import app

__all__ = ["app"]

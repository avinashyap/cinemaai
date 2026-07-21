"""CinemaAI HTTP API package.

The network surface over the reasoning pipeline. Importing this package must
stay cheap and side-effect free beyond settings loading — `app` is imported by
uvicorn, by the test suite, and (in Phase 3) by the Atlas orchestrator.
"""
from __future__ import annotations

__version__ = "0.5.0"

__all__ = ["__version__"]

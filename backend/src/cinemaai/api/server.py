"""Server entry point — `cinemaai-api` on the command line.

Kept separate from app.py so that importing the app (tests, Atlas in Phase 3)
never starts a listener.
"""
from __future__ import annotations

import uvicorn

from .settings import settings


def main() -> None:
    uvicorn.run(
        "cinemaai.api.app:app",
        host=settings.host,
        port=settings.port,
        log_level="debug" if settings.debug else "info",
        # SSE is a long-lived response; uvicorn must not buffer or time it out.
        timeout_keep_alive=75,
    )


if __name__ == "__main__":
    main()

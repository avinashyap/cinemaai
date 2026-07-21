# CinemaAI backend — FastAPI + Atlas + memory
#
# Build context is the REPO ROOT, not this directory, because the backend
# resolves the repo root from its own path to locate memory/ and .env.
#
#   docker build -f docker/backend.Dockerfile -t cinemaai-backend .

FROM python:3.12-slim AS base

# Bytecode writing is pointless in a container that is rebuilt rather than
# re-run from source, and unbuffered stdout means logs appear in `docker logs`
# immediately instead of when a buffer happens to flush.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies are installed from pyproject alone first, so editing source does
# not invalidate the dependency layer on every rebuild.
COPY backend/pyproject.toml backend/pyproject.toml
COPY backend/src/cinemaai/__init__.py backend/src/cinemaai/__init__.py
RUN pip install --no-cache-dir ./backend

COPY backend/ backend/
RUN pip install --no-cache-dir --no-deps -e ./backend

# Runtime data lives on a volume. Created here so the directory exists with the
# right ownership even on a fresh volume.
RUN mkdir -p /app/memory /app/uploads /app/outputs /app/knowledge

# Never run as root. Done after the installs so pip can still write site-packages.
RUN useradd --create-home --uid 10001 cinemaai \
    && chown -R cinemaai:cinemaai /app
USER cinemaai

# Dual-stack: binding 127.0.0.1 would make the service unreachable from outside
# the container, and IPv4-only costs a ~200ms resolver penalty for clients that
# try ::1 first.
ENV HOST=:: \
    PORT=8787 \
    CINEMAAI_MEMORY_DIR=/app/memory

EXPOSE 8787

# Hits the real readiness surface: /api/health reports provider configuration
# and memory state, so a container that starts but cannot serve is marked
# unhealthy rather than silently accepting traffic.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=4).status==200 else 1)"

CMD ["python", "-m", "cinemaai.api.server"]

# Deployment

CinemaAI ships as two containers: a Python backend (FastAPI + Atlas + memory)
and an nginx-served frontend that reverse-proxies `/api` to it. The browser
only ever talks to one origin, so no vendor key is exposed.

---

## Local, with Docker

```bash
cp .env.example .env        # add OPENAI_API_KEY or ANTHROPIC_API_KEY
docker compose up --build
open http://localhost:8090
```

Change the published port with `CINEMAAI_PORT=9000 docker compose up`.

**Verified working:** both images build, both containers report healthy, and a
real Atlas turn streams 83 token frames end to end through nginx.

## Local, without Docker

```bash
cp .env.example .env
pip install -e ./backend
cd frontend && npm install

cinemaai-api                 # terminal 1 — API on :8787
cd frontend && npm run dev   # terminal 2 — UI on :5173
```

---

## Two networking details that will bite you

**1. The backend binds a different address locally than in a container.**

| Context | `HOST` | Why |
|---|---|---|
| Local dev | `::` | Clients resolving `localhost` try `::1` first. An IPv4-only bind makes every request eat a ~200 ms connect-refused penalty before falling back. |
| Container | `0.0.0.0` | Docker's default bridge network is IPv4-only, and `::` binds **IPv6-only** in the slim Python image — nginx cannot reach the backend at all. |

Both defaults are set for you. This was caught by actually running the stack:
the container came up, logged a clean startup, and was still unreachable.

**2. nginx buffers proxied responses by default, which destroys streaming.**

`docker/nginx.conf` sets `proxy_buffering off`, `proxy_cache off` and clears the
`Connection` header, and the backend sends `X-Accel-Buffering: no`. Both are
present because only one of them survives some proxy chains. Without them Atlas
appears to hang and then dumps a whole answer at once.

`proxy_read_timeout` is 300s — a long generation would otherwise be severed
mid-sentence by the 60s default.

---

## Persistence

Memory **must** be on a volume or every restart is amnesia:

```yaml
volumes:
  - cinemaai-memory:/app/memory
```

`uploads` and `outputs` are mounted the same way. Nothing else is stateful — the
backend holds no session state, so it scales horizontally *except* for the
orchestration event bus, which is in-process (see Limitations).

---

## Production checklist (public HTTPS deploy)

Run through this before pointing a domain at the stack. Everything here is
already wired; the list is the set of things that must be *true at deploy time*.

**1. Serve over HTTPS — required, not optional.**
The microphone (`getUserMedia`) and the Web Speech API (`SpeechRecognition`)
only work in a **secure context**. `localhost` is exempt, so dev works over
plain HTTP; a public domain over HTTP will have voice input **silently blocked
by the browser**. Put the stack behind a TLS-terminating edge — **Cloudflare,
Vercel, Cloud Run, Render, or Fly all provide HTTPS automatically** and forward
to the frontend container's port 80. No nginx change is needed for this; the
provided `docker/nginx.conf` intentionally serves plain HTTP and lets the edge
terminate TLS. Self-managed nginx TLS (a `:443` server block + certs) is only
needed on a bare VM with no edge in front.

Once TLS is in front, nothing else changes: SSE streaming, the `/api` reverse
proxy, and same-origin cookies all work identically over HTTPS.

**2. Build the frontend with `VITE_ORCHESTRATOR=backend`.**
`VITE_*` values are compiled into the bundle at **build time**, not read at
runtime — setting it as a runtime secret has no effect. The default is now
`backend` in both `docker-compose.yml` and `docker/frontend.Dockerfile`, so a
normal build is already correct. If your platform builds the Dockerfile
directly, pass it as a **build arg** (`--build-arg VITE_ORCHESTRATOR=backend`)
and never override it to `local` in production — `local` is the in-browser
`engine.js` fallback and does not run the real Atlas orchestrator.

**3. Set provider keys as platform secrets, never in the image.**
`OPENAI_API_KEY` / `ANTHROPIC_API_KEY` are read only by the backend. `.env` is
excluded by `.dockerignore` so nothing is baked in. Confirm `/api/health` lists
the providers after deploy.

**4. Make `/app/memory` writable by uid 10001.**
The backend runs as a non-root user (uid 10001). Docker **named volumes**
inherit the right ownership automatically, but a **bind mount or platform disk**
(EFS, Azure Files, a host path) can mount as root — memory writes then fail
silently and every restart loses history. Set `CINEMAAI_MEMORY_DIR` to the
mount and verify it is writable.

**5. Run a single backend instance.**
The orchestration event bus is in-process (see Limitations). Multi-replica
needs Redis pub/sub behind the existing `EventBus` seam.

---

## Platform notes

All platforms need: the two container images, one env var set (`PORT` is usually
injected), and a persistent volume for `memory/`.

| Platform | Notes |
|---|---|
| **Cloud Run** | Honours `$PORT` — set `PORT` and leave `HOST=0.0.0.0`. Needs `--min-instances=1`; a cold start loses in-flight SSE. Use a GCS-backed volume or accept ephemeral memory. |
| **Railway / Render** | Both detect the Dockerfiles. Add a persistent disk mounted at `/app/memory`. Set `CINEMAAI_MEMORY_DIR` to match. |
| **Fly.io** | `fly volumes create cinemaai_memory` then mount at `/app/memory`. Fly is IPv6-native internally — keep `HOST=::` there, unlike plain Docker. |
| **AWS ECS / Azure Container Apps** | Standard task definitions. Mount EFS / Azure Files at `/app/memory`. Health check path `/api/health`. |

Set secrets through the platform's secret store, never in the image. The
`.dockerignore` excludes `.env` precisely so a stray key cannot be baked in.

---

## Health

`GET /api/health` returns:

```json
{
  "status": "ok",
  "version": "0.5.0",
  "providers": ["openai", "anthropic"],
  "memoryRoot": "/app/memory",
  "orchestrationSubscribers": 0
}
```

It reports which providers actually have keys, so a misconfigured deploy is
visible immediately rather than at the first user request. Both containers
declare `HEALTHCHECK`s, and compose gates the frontend on
`condition: service_healthy` so the first request cannot race the backend's
memory warm-up.

---

## Limitations to know before you scale

**The orchestration event bus is in-process.** Mission Control events are
fanned out from memory, so with more than one backend replica a browser
connected to instance A will not see events from a turn served by instance B.
Single instance is correct today. Multi-instance needs Redis pub/sub behind the
existing `EventBus` interface — the seam is already there.

**Memory recall is O(n) per collection.** Fine to roughly 5k records
(13 ms at 5 000). See `docs/Memory.md` for the measured ceiling and the two
mitigations, both of which sit behind the existing `SearchIndex` interface.

**`VITE_*` values are baked in at build time.** Changing `VITE_ORCHESTRATOR`
requires `docker compose build frontend`, not just a restart. That is a Vite
property, not a choice made here.

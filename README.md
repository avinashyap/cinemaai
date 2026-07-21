# CinemaAI

An AI operating system for creative intelligence. Atlas coordinates a living
organization of specialist agents — Mercer, Ines, Vale, Koto, Orion and Nova —
across strategy, creative, production, marketing, sales and client success.

This repository is the unified monorepo: the React/Vite Mission Control
interface and the Python reasoning pipeline in one project.

---

## Repository layout

| Path        | Contents |
|-------------|----------|
| `frontend/` | React 18 + Vite Mission Control UI. Presentation only. |
| `backend/`  | Python 3.11 reasoning pipeline — agents, contracts, providers, orchestration. The source of truth for everything AI-related. |
| `shared/`   | Contracts and constants shared across the language boundary. |
| `memory/`   | Persistent memory store (runtime data, not tracked). |
| `knowledge/`| Knowledge-engine corpus and indexes. |
| `uploads/`  | User-uploaded source material (runtime data, not tracked). |
| `outputs/`  | Generated deliverables (runtime data, not tracked). |
| `scripts/`  | Developer and operational scripts. |
| `docs/`     | Architecture, API, agent and [memory](docs/Memory.md) documentation. |
| `docker/`   | Container definitions. |

---

## Requirements

- **Node.js 18+** (the frontend build and the current Node API server)
- **Python 3.11+** (the reasoning pipeline)

---

## Setup

```bash
# 1. Environment
cp .env.example .env        # then fill in the keys you have

# 2. Frontend
cd frontend && npm install && cd ..

# 3. Backend
pip install -e ./backend
```

No API keys are required to start the app. Without them Atlas falls back to its
built-in templated responses and the interface behaves normally.

---

## Running with Docker (recommended)

```bash
cp .env.example .env        # add OPENAI_API_KEY or ANTHROPIC_API_KEY
docker compose up --build
open http://localhost:8090
```

See [`docs/Deployment.md`](docs/Deployment.md) for cloud platforms.

## Running locally

Two processes, in separate terminals:

```bash
# API server (FastAPI) — holds every vendor key; the browser never sees one
cinemaai-api                      # or: cd frontend && npm run server

# UI — proxies /api to the server above
cd frontend && npm run dev
```

The legacy Node API server is retained but no longer used. It remains
available as `npm run server:legacy` until Phase 3 parity is signed off, for
the same reason `engine.js` does.

Interactive API documentation is served at
<http://localhost:8787/api/docs>.

The UI is served at <http://localhost:5173> and proxies `/api` to
<http://localhost:8787>.

The Python pipeline also runs standalone:

```bash
cinemaai --help
```

---

## Architecture

```
User → React UI → API layer → Atlas → Agents → Memory → Knowledge → LLMs → Response
```

The frontend owns presentation: layout, animation, Mission Control, agent
visualization, voice capture, streaming display, uploads and the output viewer.
It holds no business logic.

The backend owns everything else: orchestration, agent execution, research,
memory, knowledge retrieval, tool execution, media generation, prompt and
session management, streaming, logging and analytics.

- [`docs/Atlas.md`](docs/Atlas.md) — orchestrator, decision engine, diagrams
- [`docs/Memory.md`](docs/Memory.md) — memory architecture and benchmarks
- [`docs/Deployment.md`](docs/Deployment.md) — Docker and cloud deployment

## Verification

Every layer has a runnable harness. None of them mock the thing they verify:

```bash
python scripts/verify_live_model.py     # real API calls, whole chain      23/23
python scripts/verify_atlas_parity.py   # Python Atlas vs engine.js      307/307
python scripts/verify_api_parity.py     # FastAPI vs the legacy Node API   37/37
cd backend && python -m pytest tests/   # unit + integration                 210
cd frontend && npm run smoke            # orchestration event contract      10/10
```

---

## Migration status

This repo is mid-migration from two separate projects into one. Progress:

- [x] **Phase 0** — monorepo structure, git history preserved, cruft removed
- [x] **Phase 1** — FastAPI backend replaces the Node API server
- [x] **Phase 2** — modular memory: six domains, swappable providers
- [x] **Phase 3** — Atlas orchestration in Python behind a feature flag
- [x] **Phase 4** — real-model verification, live Mission Control, Docker
- [ ] **Cleanup** — remove `engine.js` and legacy code once parity is verified

Until Phase 3 completes, `frontend/src/engine.js` remains the active
orchestrator and is retained deliberately as a zero-regression fallback.

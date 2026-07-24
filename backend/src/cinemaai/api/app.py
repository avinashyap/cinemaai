"""CinemaAI HTTP API — the single backend the browser talks to.

Replaces frontend/server/index.js endpoint for endpoint. The wire contract is
identical, so the frontend needs no change beyond pointing its dev proxy here.

Contract notes that are load-bearing (BackendProvider.js asserts on these):

  * Every stream must carry Content-Type: text/event-stream. The client throws
    a specific, actionable error if it sees anything else, because a proxy
    misroute otherwise looks like "Atlas silently didn't respond".
  * Frames are `data: {json}\\n\\n` carrying {token} | {done, full} | {error}.
  * The provider chain fails over only BEFORE the first token. Once a token has
    been sent the answer is already streaming into the UI, so switching
    providers mid-answer would splice two different responses together.

This is the ONLY place vendor API keys are read. Nothing reaches the browser.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

import re

from . import __version__
from ..atlas import Atlas
from ..atlas.orchestrator import _plan_wire
from .email_sender import EmailSendError, send_deliverable_email
from .events import event_bus
from .llm_providers import PROVIDERS, ProviderError
from .memory_store import memory_store
from .pdf_export import build_project_pdf
from .settings import settings

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

log = logging.getLogger("cinemaai.api")

def _publish_atlas_event(event: dict[str, Any]) -> None:
    """Forward an Atlas orchestration event to every connected client.

    Stamped here rather than in Atlas so the orchestrator stays free of
    transport concerns. `ts` matches the shape bridge.js already receives from
    the browser-side engine, so subscribers need no special handling.
    """
    event_bus.publish({**event, "ts": int(time.time() * 1000)})


#: Atlas owns every request. Its stream function is attached per-request in
#: /api/atlas/turn once the provider chain for that turn is known.
atlas = Atlas(memory_store.manager, emit=_publish_atlas_event)

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    # Nginx and friends buffer proxied responses by default, which destroys
    # token-by-token streaming. This opts out.
    "X-Accel-Buffering": "no",
}

# How long an orchestration stream may sit silent before a keepalive comment.
_HEARTBEAT_SECONDS = 15.0


def _frame(payload: dict[str, Any]) -> str:
    """One SSE frame, byte-identical to the Node server's output."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _dbg(*args: Any) -> None:
    if settings.debug:
        log.info("[cai-debug] %s", " ".join(str(a) for a in args))


app = FastAPI(
    title="CinemaAI API",
    version=__version__,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


@app.on_event("startup")
async def _startup() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    log.info("cinemaai api %s listening on %s:%s",
             __version__, settings.host, settings.port)
    for line in settings.startup_banner():
        log.info("%s", line)

    # Import anything the Node store left behind before serving a request, so
    # a user's existing history is never invisible for the first few turns.
    migrated = await memory_store.migrate_legacy()
    if any(migrated.values()):
        log.info("memory      : migrated %s conversations, %s facts from the "
                 "legacy store", migrated["conversations"], migrated["facts"])

    # Build every collection's index up front — the first user request should
    # not pay the one-time load cost.
    await memory_store.manager.warm()
    stats = await memory_store.stats()
    log.info("memory      : embedder=%s index=%s records=%s",
             stats["embedder"],
             stats["collections"]["conversation"]["index"],
             sum(c["records"] for c in stats["collections"].values()))
    from ..atlas import identity as _identity
    log.info("identity    : local self-knowledge v%s loaded (%s specialists) "
             "— identity questions never call a model",
             _identity.IDENTITY_VERSION,
             len(_identity.SPECIALISTS_IDENTITY))


# ----------------------------------------------------------------- LLM stream
@app.post("/api/llm/stream")
async def llm_stream(request: Request) -> Response:
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        _dbg("BODY parse failed")
        return Response(content="bad json", status_code=400)

    chain = payload.get("providerChain") or ["openai"]
    if not isinstance(chain, list) or not chain:
        chain = ["openai"]
    _dbg("CHAIN selected", chain)

    async def generate() -> AsyncIterator[str]:
        last_error: Exception | None = None
        started = time.perf_counter()

        for name in chain:
            provider = PROVIDERS.get(name)
            if provider is None:
                last_error = ProviderError(f'Unknown provider "{name}"')
                _dbg("PROVIDER unknown", name)
                continue

            saw_token = False
            full = ""
            try:
                async for token in provider(payload):
                    if not saw_token:
                        saw_token = True
                        _dbg("FIRST TOKEN", name,
                             f"{(time.perf_counter() - started) * 1000:.0f}ms")
                    full += token
                    yield _frame({"token": token})

                _dbg("PROVIDER completed", name, f"chars={len(full)}")
                yield _frame({"done": True, "full": full})
                return

            except ProviderError as exc:
                last_error = exc
                _dbg("PROVIDER failed", name, str(exc))
                if saw_token:
                    # Already streaming — never splice in another provider.
                    _dbg("STOPPING chain: token already sent")
                    break
            except Exception as exc:  # noqa: BLE001 — must not kill the stream
                last_error = exc
                log.exception("provider %s raised", name)
                if saw_token:
                    break

        message = str(last_error) if last_error else "All providers failed."
        _dbg("CHAIN exhausted", message)
        yield _frame({"error": message})

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers=SSE_HEADERS)


# --------------------------------------------------------------- orchestration
@app.get("/api/orchestrate/stream")
async def orchestrate_stream(request: Request) -> Response:
    queue = event_bus.subscribe()

    async def generate() -> AsyncIterator[str]:
        try:
            # The client skips any frame starting with ':' — this is the
            # connection-open comment the Node server sent.
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(
                        queue.get(), timeout=_HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    # An idle SSE connection that sends nothing gets reaped by
                    # proxies and load balancers, and the browser then silently
                    # stops receiving orchestration events. A comment frame
                    # keeps it alive; bridge.js ignores any ':' frame. The
                    # timeout also gives the loop a regular chance to notice a
                    # disconnect and exit.
                    yield ": heartbeat\n\n"
                    continue
                yield _frame(event)
        finally:
            event_bus.unsubscribe(queue)

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers=SSE_HEADERS)


@app.post("/api/orchestrate/emit")
async def orchestrate_emit(request: Request) -> Response:
    try:
        event = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)
    _dbg("ORCH EVENT", event.get("type"))
    event_bus.publish(event)
    return Response(status_code=204)


# --------------------------------------------------------------------- memory
@app.post("/api/memory/save")
async def memory_save(request: Request) -> Response:
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)
    try:
        return JSONResponse(await memory_store.save_conversation(payload))
    except Exception:  # noqa: BLE001
        log.exception("memory save failed")
        return Response(content="memory save failed", status_code=500)


@app.get("/api/memory/search")
async def memory_search(request: Request) -> Response:
    params = request.query_params

    def _as_int(name: str) -> int | None:
        raw = params.get(name)
        if raw in (None, "", "undefined"):
            return None
        try:
            return int(float(raw))
        except ValueError:
            return None

    # URLSearchParams serializes an absent filter as the string "undefined";
    # treating that as a real value would filter every result away.
    def _as_str(name: str) -> str | None:
        raw = params.get(name)
        return None if raw in (None, "", "undefined") else raw

    filters = {
        "project": _as_str("project"),
        "executive": _as_str("executive"),
        "from": _as_int("from"),
        "to": _as_int("to"),
        "limit": _as_int("limit"),
    }
    try:
        results = await memory_store.search(params.get("q") or "", filters)
        return JSONResponse({"results": results})
    except Exception:  # noqa: BLE001
        log.exception("memory search failed")
        return Response(content="memory search failed", status_code=500)


@app.get("/api/memory/facts")
async def memory_facts_list() -> Response:
    return JSONResponse({"facts": await memory_store.list_facts()})


@app.post("/api/memory/facts")
async def memory_facts_add(request: Request) -> Response:
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)
    fact = await memory_store.add_fact(payload.get("text"),
                                       payload.get("tags") or [])
    return JSONResponse(fact)


# ---------------------------------------------------------------------- atlas
def _atlas_stream_fn(chain: list[str]):
    """Adapt the provider chain into the single stream function Atlas expects.

    Atlas must not know about provider names, failover or HTTP — it asks for
    tokens. The failover policy (never switch provider after the first token)
    is preserved here, in one place, shared with /api/llm/stream.
    """

    async def stream(request: dict) -> AsyncIterator[str]:
        last_error: Exception | None = None
        for name in chain:
            provider = PROVIDERS.get(name)
            if provider is None:
                continue
            saw_token = False
            try:
                async for token in provider(request):
                    saw_token = True
                    yield token
                return
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if saw_token:
                    break
        if last_error:
            raise last_error

    return stream


@app.get("/api/atlas/identity")
async def atlas_identity() -> Response:
    """Atlas's Local Identity Layer — versioned, for inspection and tooling.

    The same self-knowledge that answers "who are you" locally, exposed so it
    can be read without asking. Never involves a model.
    """
    from ..atlas import identity as _identity
    return JSONResponse(_identity.snapshot())


@app.post("/api/atlas/plan")
async def atlas_plan(request: Request) -> Response:
    """The mission plan for an utterance. Pure, fast, no model, no memory.

    Verified byte-for-byte against engine.js by scripts/verify_atlas_parity.py.
    """
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)

    plan = atlas.orchestrate(payload.get("utterance") or "")
    return JSONResponse(_plan_wire(plan))


@app.post("/api/atlas/turn")
async def atlas_turn(request: Request) -> Response:
    """A full Atlas turn, streamed.

    Frames match /api/llm/stream exactly — {token} / {done, full} / {error} —
    so the browser's existing SSE reader consumes this with no changes. The
    `done` frame carries two extra fields, `route` and `trace`; the client
    ignores unknown keys, which is what makes this backwards compatible.
    """
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)

    chain = payload.get("providerChain") or ["openai"]
    if not isinstance(chain, list) or not chain:
        chain = ["openai"]

    # Only hand Atlas a model if one is actually configured. Without this it
    # would attempt a call, fail, and fall back — slower than knowing upfront.
    stream_fn = (_atlas_stream_fn(chain)
                 if settings.configured_providers() else None)
    atlas.stream_fn = stream_fn

    async def generate() -> AsyncIterator[str]:
        try:
            async for event in atlas.run_turn(
                    payload.get("utterance") or payload.get("prompt") or "",
                    session_id=payload.get("sessionId"),
                    project=payload.get("project"),
                    allow_memory_answer=payload.get("allowMemoryAnswer", True),
                    project_action=payload.get("projectAction"),
            ):
                kind = event.get("type")
                if kind == "token":
                    yield _frame({"token": event["token"]})
                elif kind == "intent":
                    # Which execution mode Atlas chose. Sent before anything
                    # else so a client can decide whether to expect
                    # orchestration at all.
                    yield _frame({"intent": event["intent"]})
                elif kind == "plan":
                    yield _frame({"plan": event["plan"]})
                elif kind == "done":
                    frame = {"done": True, "full": event["full"],
                             "route": event["route"],
                             "trace": event["trace"]}
                    # A creative task carries the finished deliverable on the
                    # done frame; the client ignores the key when absent.
                    if event.get("deliverable"):
                        frame["deliverable"] = event["deliverable"]
                    # The Phase 6 agency workflow carries its project state
                    # (discovery/concept/production/etc.) the same way.
                    if event.get("project"):
                        frame["project"] = event["project"]
                    yield _frame(frame)
        except Exception as exc:  # noqa: BLE001
            log.exception("atlas turn failed")
            yield _frame({"error": str(exc)})

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers=SSE_HEADERS)


def _pdf_filename(title: str) -> str:
    safe = re.sub(r"[^\w\- ]+", "", title or "CinemaAI Deliverable").strip() or "CinemaAI Deliverable"
    return re.sub(r"\s+", "-", safe)[:80] + ".pdf"


@app.post("/api/project/deliverable/pdf")
async def project_deliverable_pdf(request: Request) -> Response:
    """The current project (any stage — strategy/concept before approval,
    or the full package after delivery) as a downloadable PDF.

    Renders whatever the project has so far; nothing here depends on the
    project being finished, since the user asked to receive strategy and
    concept content even before approving it.
    """
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)

    session_id = payload.get("sessionId")
    project = atlas.projects.get(session_id)
    if project is None:
        return JSONResponse({"error": "No project found for this session."},
                            status_code=404)

    project_dict = project.to_dict()
    pdf_bytes = build_project_pdf(project_dict)
    filename = _pdf_filename(project_dict.get("title"))
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/api/project/deliverable/email")
async def project_deliverable_email(request: Request) -> Response:
    """Email the deliverable PDF to an address the user enters.

    Never fails hard: if SMTP isn't configured (the common case with no
    credentials set) or the send itself fails, this returns `sent: false`
    with a plain-language reason so the client can fall back to the direct
    download rather than showing a raw error.
    """
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return Response(content="bad json", status_code=400)

    session_id = payload.get("sessionId")
    email = (payload.get("email") or "").strip()
    if not _EMAIL_RE.match(email):
        return JSONResponse({"sent": False, "reason": "That doesn't look like a valid email address."},
                            status_code=400)

    project = atlas.projects.get(session_id)
    if project is None:
        return JSONResponse({"sent": False, "reason": "No project found for this session."},
                            status_code=404)

    project_dict = project.to_dict()
    pdf_bytes = build_project_pdf(project_dict)
    filename = _pdf_filename(project_dict.get("title"))
    title = project_dict.get("title") or "your CinemaAI project"

    if not settings.smtp_configured:
        log.info("deliverable email requested for %s but SMTP is not configured", email)
        return JSONResponse({
            "sent": False,
            "reason": "Email delivery isn't configured on this server yet — download the PDF directly instead.",
        })

    try:
        send_deliverable_email(
            to_email=email,
            subject=f"Your CinemaAI deliverable — {title}",
            body=(f"Hi,\n\nAttached is the CinemaAI deliverable for \"{title}\", "
                  f"directed by Atlas.\n\n— CinemaAI"),
            pdf_bytes=pdf_bytes, filename=filename,
        )
    except EmailSendError as exc:
        log.warning("deliverable email send failed: %s", exc)
        return JSONResponse({
            "sent": False,
            "reason": "Couldn't send the email right now — download the PDF directly instead.",
        })

    return JSONResponse({"sent": True})


@app.get("/api/memory/stats")
async def memory_stats() -> Response:
    """Additive endpoint — introspection for the memory system.

    Not part of the frozen contract; nothing in the frontend calls it. It
    exists so the configured providers and per-collection record counts are
    observable without reading the disk.
    """
    return JSONResponse(await memory_store.stats())


# --------------------------------------------------------------------- health
@app.get("/api/health")
async def health() -> Response:
    """Not in the Node server — added for Docker health checks in Phase 4."""
    return JSONResponse({
        "status": "ok",
        "version": __version__,
        "providers": settings.configured_providers(),
        "memoryRoot": str(settings.memory_root),
        "orchestrationSubscribers": event_bus.subscriber_count,
    })


# The Node server answered any OPTIONS with a bare 204 and 404'd everything
# else. This must be middleware, not a catch-all `@app.options("/{path:path}")`
# route: registering that route makes every unknown path *exist* for OPTIONS,
# so a GET to it returns 405 Method Not Allowed instead of 404.
@app.middleware("http")
async def _options_shortcircuit(request: Request, call_next):
    if request.method == "OPTIONS":
        return Response(status_code=204)
    return await call_next(request)

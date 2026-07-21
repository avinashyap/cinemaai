"""HTTP layer tests — the wire contract the browser depends on.

These cover what the live parity harness cannot reach without vendor API keys:
real token streaming, mid-stream failover policy, and the exact SSE framing
that BackendProvider.js parses.

If a change here breaks, the UI silently stops responding — so these assertions
are deliberately literal about bytes and ordering.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from cinemaai.api import app as app_module
from cinemaai.api.app import app
from cinemaai.api.events import EventBus
from cinemaai.api.llm_providers import ProviderError
from cinemaai.api.memory_store import MemoryStore


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def parse_frames(body: str) -> list[dict]:
    """Parse an SSE body exactly the way BackendProvider.js does."""
    frames = []
    for block in body.split("\n\n"):
        if not block.strip() or block.startswith(":"):
            continue
        for line in block.split("\n"):
            if line.startswith("data:"):
                frames.append(json.loads(line[5:].strip()))
                break
    return frames


def fake_provider(*tokens: str, fail_with: str | None = None,
                  fail_after: int | None = None):
    """Build a provider that yields tokens, optionally failing partway."""

    async def provider(_request: dict) -> AsyncIterator[str]:
        for i, token in enumerate(tokens):
            if fail_after is not None and i >= fail_after:
                raise ProviderError(fail_with or "boom")
            yield token
        if fail_with:
            raise ProviderError(fail_with)

    return provider


# ------------------------------------------------------------------ streaming
def test_stream_emits_token_frames_then_done(client, monkeypatch):
    monkeypatch.setitem(app_module.PROVIDERS, "openai",
                        fake_provider("Hel", "lo ", "Atlas"))

    response = client.post("/api/llm/stream",
                           json={"prompt": "hi", "providerChain": ["openai"]})

    assert response.status_code == 200
    # BackendProvider.js hard-fails on any other content-type.
    assert "text/event-stream" in response.headers["content-type"]

    frames = parse_frames(response.text)
    assert frames[:-1] == [{"token": "Hel"}, {"token": "lo "},
                           {"token": "Atlas"}]
    assert frames[-1] == {"done": True, "full": "Hello Atlas"}


def test_frames_use_double_newline_separator(client, monkeypatch):
    """The client splits on '\\n\\n'; anything else stalls it forever."""
    monkeypatch.setitem(app_module.PROVIDERS, "openai", fake_provider("a"))

    response = client.post("/api/llm/stream",
                           json={"prompt": "hi", "providerChain": ["openai"]})

    assert response.text.startswith('data: {"token": "a"}\n\n')
    assert response.text.endswith("\n\n")


def test_unicode_tokens_survive_framing(client, monkeypatch):
    """ensure_ascii=False must not break the frame or mangle the text."""
    monkeypatch.setitem(app_module.PROVIDERS, "openai",
                        fake_provider("café ", "— ", "naïve"))

    response = client.post("/api/llm/stream",
                           json={"prompt": "hi", "providerChain": ["openai"]})

    frames = parse_frames(response.text)
    assert frames[-1]["full"] == "café — naïve"


# ------------------------------------------------------------------- failover
def test_failover_before_first_token(client, monkeypatch):
    monkeypatch.setitem(app_module.PROVIDERS, "openai",
                        fake_provider(fail_with="OpenAI: down", fail_after=0))
    monkeypatch.setitem(app_module.PROVIDERS, "anthropic",
                        fake_provider("rescued"))

    response = client.post(
        "/api/llm/stream",
        json={"prompt": "hi", "providerChain": ["openai", "anthropic"]})

    frames = parse_frames(response.text)
    assert frames == [{"token": "rescued"},
                      {"done": True, "full": "rescued"}]


def test_no_failover_once_a_token_has_been_sent(client, monkeypatch):
    """Switching providers mid-answer would splice two different responses."""
    monkeypatch.setitem(app_module.PROVIDERS, "openai",
                        fake_provider("half ", "an ", fail_with="died",
                                      fail_after=2))
    monkeypatch.setitem(app_module.PROVIDERS, "anthropic",
                        fake_provider("SHOULD NOT APPEAR"))

    response = client.post(
        "/api/llm/stream",
        json={"prompt": "hi", "providerChain": ["openai", "anthropic"]})

    frames = parse_frames(response.text)
    assert "SHOULD NOT APPEAR" not in response.text
    assert frames[0] == {"token": "half "}
    assert frames[-1] == {"error": "died"}


def test_all_providers_failing_yields_last_error(client, monkeypatch):
    monkeypatch.setitem(app_module.PROVIDERS, "openai",
                        fake_provider(fail_with="first down", fail_after=0))
    monkeypatch.setitem(app_module.PROVIDERS, "anthropic",
                        fake_provider(fail_with="second down", fail_after=0))

    response = client.post(
        "/api/llm/stream",
        json={"prompt": "hi", "providerChain": ["openai", "anthropic"]})

    assert parse_frames(response.text) == [{"error": "second down"}]


def test_unknown_provider_is_skipped_not_fatal(client, monkeypatch):
    monkeypatch.setitem(app_module.PROVIDERS, "anthropic",
                        fake_provider("ok"))

    response = client.post(
        "/api/llm/stream",
        json={"prompt": "hi", "providerChain": ["nope", "anthropic"]})

    assert parse_frames(response.text)[-1] == {"done": True, "full": "ok"}


def test_missing_provider_chain_defaults_to_openai(client, monkeypatch):
    monkeypatch.setitem(app_module.PROVIDERS, "openai", fake_provider("d"))

    response = client.post("/api/llm/stream", json={"prompt": "hi"})

    assert parse_frames(response.text)[-1] == {"done": True, "full": "d"}


def test_provider_crash_does_not_kill_the_stream(client, monkeypatch):
    """A non-ProviderError bug must still produce a well-formed error frame."""

    async def exploding(_request):
        raise ValueError("unexpected bug")
        yield  # pragma: no cover

    monkeypatch.setitem(app_module.PROVIDERS, "openai", exploding)

    response = client.post("/api/llm/stream",
                           json={"prompt": "hi", "providerChain": ["openai"]})

    assert response.status_code == 200
    assert "error" in parse_frames(response.text)[-1]


def test_bad_json_is_rejected(client):
    response = client.post("/api/llm/stream", content="{not json",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 400


# -------------------------------------------------------------- orchestration
def test_emit_returns_204(client):
    response = client.post("/api/orchestrate/emit",
                           json={"type": "task_started", "payload": {}})
    assert response.status_code == 204


# The /api/orchestrate/stream endpoint is an intentionally endless generator,
# so it cannot be consumed by TestClient without hanging the suite. Its
# handshake is asserted against a live uvicorn in scripts/verify_api_parity.py;
# the fan-out logic underneath it is covered directly here.
@pytest.mark.asyncio
async def test_bus_fans_out_to_every_subscriber():
    bus = EventBus()
    first, second = bus.subscribe(), bus.subscribe()

    bus.publish({"type": "agent_active"})

    assert first.get_nowait() == {"type": "agent_active"}
    assert second.get_nowait() == {"type": "agent_active"}


@pytest.mark.asyncio
async def test_unsubscribed_queue_stops_receiving():
    bus = EventBus()
    queue = bus.subscribe()
    bus.unsubscribe(queue)

    bus.publish({"type": "ignored"})

    assert queue.empty()
    assert bus.subscriber_count == 0


@pytest.mark.asyncio
async def test_a_full_subscriber_never_blocks_its_peers():
    """One wedged client must not stall the publisher or the other clients."""
    bus = EventBus()
    stalled = bus.subscribe()
    healthy = bus.subscribe()
    while not stalled.full():
        stalled.put_nowait({"type": "filler"})

    bus.publish({"type": "important"})   # must not raise

    drained = []
    while not healthy.empty():
        drained.append(healthy.get_nowait())
    assert {"type": "important"} in drained


# --------------------------------------------------------------------- memory
@pytest.fixture
def store(tmp_path) -> MemoryStore:
    return MemoryStore(root=tmp_path)


@pytest.mark.asyncio
async def test_conversation_round_trip(store):
    result = await store.save_conversation({
        "sessionId": "s1",
        "userText": "How do we position the launch film?",
        "atlasText": "Lead with the prediction gap.",
        "executives": ["Mercer"],
        "project": "orbit",
    })
    assert set(result) == {"file", "summary"}

    hits = await store.search("prediction gap")
    assert len(hits) == 1
    assert hits[0]["sessionId"] == "s1"
    assert hits[0]["project"] == "orbit"


@pytest.mark.asyncio
async def test_tags_default_to_executives(store):
    """Matches the JS store: tags fall back to the executive list."""
    await store.save_conversation({
        "sessionId": "s1", "userText": "u", "atlasText": "a",
        "executives": ["Nova", "Koto"], "tags": [],
    })
    assert (await store.search("u"))[0]["tags"] == ["Nova", "Koto"]


@pytest.mark.asyncio
async def test_search_filters(store):
    for i, (project, execs) in enumerate(
            [("orbit", ["Mercer"]), ("apex", ["Nova"])]):
        await store.save_conversation({
            "sessionId": f"s{i}", "userText": "shared launch language",
            "atlasText": "reply", "executives": execs, "project": project,
        })

    assert len(await store.search("launch")) == 2
    assert len(await store.search("launch", {"project": "orbit"})) == 1
    assert len(await store.search("launch", {"executive": "Nova"})) == 1
    assert await store.search("launch", {"project": "nonexistent"}) == []


@pytest.mark.asyncio
async def test_empty_query_returns_recent_entries(store):
    """The JS scorer nudges by recency when there are no query terms."""
    for i in range(3):
        await store.save_conversation({
            "sessionId": f"s{i}", "userText": f"entry {i}",
            "atlasText": "x", "executives": [],
        })
    assert len(await store.search("")) == 3


@pytest.mark.asyncio
async def test_search_respects_limit(store):
    for i in range(8):
        await store.save_conversation({
            "sessionId": f"s{i}", "userText": "launch launch",
            "atlasText": "x", "executives": [],
        })
    assert len(await store.search("launch", {"limit": 3})) == 3


@pytest.mark.asyncio
async def test_summary_is_first_two_sentences_capped(store):
    result = await store.save_conversation({
        "sessionId": "s1", "userText": "q",
        "atlasText": "One. Two. Three. Four.", "executives": [],
    })
    assert result["summary"] == "One. Two."


@pytest.mark.asyncio
async def test_facts_round_trip(store):
    fact = await store.add_fact("prefers cinematic language", ["style"])
    assert set(fact) == {"id", "text", "tags", "ts"}
    facts = await store.list_facts()
    assert facts[-1]["text"] == "prefers cinematic language"


@pytest.mark.asyncio
async def test_store_root_is_independent_of_cwd(tmp_path, monkeypatch):
    """The bug the JS store had: data location followed process.cwd()."""
    store = MemoryStore(root=tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    await store.save_conversation({
        "sessionId": "s1", "userText": "u", "atlasText": "a",
        "executives": [],
    })
    assert (tmp_path / "collections" / "conversation.jsonl").exists()


@pytest.mark.asyncio
async def test_legacy_node_data_is_migrated(tmp_path):
    """Upgrading must not make an existing user's history vanish."""
    index_dir = tmp_path / "Memory" / "Index"
    facts_dir = tmp_path / "Memory" / "Facts"
    index_dir.mkdir(parents=True)
    facts_dir.mkdir(parents=True)
    (index_dir / "index.json").write_text(json.dumps([{
        "file": "Memory/Conversations/2025/old.json", "ts": 1700000000000,
        "sessionId": "legacy", "project": "orbit", "executives": ["Mercer"],
        "tags": ["Mercer"], "summary": "Lead with the prediction gap.",
        "terms": ["lead", "prediction", "gap"],
    }]), encoding="utf-8")
    (facts_dir / "facts.json").write_text(json.dumps([{
        "id": "1-abc", "text": "prefers cinematic language",
        "tags": ["style"], "ts": 1700000000001,
    }]), encoding="utf-8")

    store = MemoryStore(root=tmp_path)
    moved = await store.migrate_legacy()
    assert moved == {"conversations": 1, "facts": 1}

    hits = await store.search("prediction gap")
    assert hits[0]["sessionId"] == "legacy"
    assert hits[0]["ts"] == 1700000000000
    # The original path is preserved so the archived file stays reachable.
    assert hits[0]["file"] == "Memory/Conversations/2025/old.json"
    assert (await store.list_facts())[0]["text"] == "prefers cinematic language"


@pytest.mark.asyncio
async def test_migration_runs_only_once(tmp_path):
    facts_dir = tmp_path / "Memory" / "Facts"
    facts_dir.mkdir(parents=True)
    (facts_dir / "facts.json").write_text(json.dumps([
        {"id": "1", "text": "once", "tags": [], "ts": 1}]), encoding="utf-8")

    first = MemoryStore(root=tmp_path)
    assert (await first.migrate_legacy())["facts"] == 1
    # A second process must not duplicate everything on restart.
    second = MemoryStore(root=tmp_path)
    assert (await second.migrate_legacy())["facts"] == 0
    assert len(await second.list_facts()) == 1


# --------------------------------------------------------------------- health
def test_health_reports_status(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert "providers" in body


def test_unknown_route_is_404(client):
    assert client.get("/api/nope").status_code == 404


def test_options_returns_204(client):
    assert client.options("/api/llm/stream").status_code == 204

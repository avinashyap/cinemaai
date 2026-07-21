"""Atlas orchestration and decision-engine tests.

Two concerns, both critical:

  1. The plan must match engine.js. Cross-language parity is proven against the
     live JavaScript by scripts/verify_atlas_parity.py; the tests here lock in
     the behaviours that script depends on.

  2. The decision engine must fail *towards* calling the model. A wrongly
     replayed answer is far worse than a wasted call, so most of these tests
     assert that Atlas refused to reuse memory.
"""
from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from cinemaai.atlas import Atlas, PolicyConfig, Route, Verdict
from cinemaai.atlas.policy import (confidence_for, meaningful_terms,
                                   normalize_utterance)
from cinemaai.atlas.reasoning import (Communication, Reasoning, Retrieval,
                                      Selection, Synthesis, Validation)
from cinemaai.atlas.roster import OWNER_IDX, SPECIALISTS
from cinemaai.memory import MemoryManager

JS_ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src"


@pytest.fixture
def atlas(tmp_path) -> Atlas:
    return Atlas(MemoryManager(tmp_path))


def fake_stream(*tokens: str, fail: bool = False):
    async def stream(_request: dict) -> AsyncIterator[str]:
        for token in tokens:
            yield token
        if fail:
            raise RuntimeError("provider exploded")

    return stream


async def collect(generator) -> list[dict]:
    return [event async for event in generator]


# --------------------------------------------------------------- source drift
# The Python roster mirrors the JavaScript one. If someone edits the JS without
# the Python, the two orchestrators silently disagree about who owns what — so
# drift fails the build here rather than surfacing as a wrong agent on screen.
def test_specialist_roster_matches_the_javascript_source():
    source = (JS_ROOT / "specialists.js").read_text(encoding="utf-8")
    names = re.findall(r"name:\s*'([^']+)'", source)
    owners = re.findall(r"owner:\s*'([^']+)'", source)

    assert names == [s.name for s in SPECIALISTS]
    assert owners == [s.owner for s in SPECIALISTS]


def test_knowledge_index_ids_match_the_javascript_source():
    from cinemaai.atlas.roster import KNOWLEDGE

    source = (JS_ROOT / "engine.js").read_text(encoding="utf-8")
    ids = re.findall(r"\{\s*id:\s*'([a-z]+)',\s*doc:", source)
    assert ids == [k.id for k in KNOWLEDGE]


# ------------------------------------------------------------------ reasoning
def test_classify_scores_every_keyword_hit():
    scored = {s.id: s.score for s in Reasoning.classify("price this package")}
    assert scored["services"] >= 2      # "price" and "package"
    assert scored["production"] == 0


def test_atlas_owned_documents_never_select_a_specialist():
    """The Playbook is the fallback authority, not a department."""
    docs, authority = Retrieval.select(Reasoning.classify("who are we"))
    assert authority.id == "playbook"
    assert all(d.entry.owner != "Atlas" for d in docs)


def test_selection_falls_back_to_strategy_and_creative():
    _engaged, _primary, owners = Selection.choose([])
    assert owners == ["Strategy", "Creative"]


def test_lead_is_connected_to_every_collaborator():
    """A specialist must never appear engaged but visually detached."""
    engaged = [OWNER_IDX["Sales"], OWNER_IDX["Production"]]
    edges = Communication.edges(engaged)
    lead = engaged[0]
    for idx in engaged[1:]:
        assert any(sorted(e) == sorted([lead, idx]) for e in edges)


def test_confidence_is_boosted_by_match_strength_and_capped():
    docs, _ = Retrieval.select(Reasoning.classify("price package quote scope"))
    assert Validation.confidence("Marketing", docs) <= 97
    assert Validation.confidence("Marketing", docs) >= 86


def test_synthesis_uses_names_never_department_strings():
    line = Synthesis.respond(["Strategy", "Creative"])
    assert line.startswith("Mercer's on it")
    assert "Nova is already weighing in" in line
    assert "Creative" not in line


def test_synthesis_pluralizes_multiple_supporters():
    line = Synthesis.respond(["Sales", "Strategy", "Creative"])
    assert "are already weighing in" in line


def test_plan_is_pure_and_repeatable(atlas):
    first = atlas.orchestrate("price the launch film")
    second = atlas.orchestrate("price the launch film")
    assert first == second


# ------------------------------------------------------------ policy scoring
def test_stopwords_are_excluded_from_coverage():
    assert meaningful_terms("how should we do the thing") == ["thing"]


def test_normalize_strips_punctuation_and_case():
    assert (normalize_utterance("Price, this PROJECT!")
            == normalize_utterance("price this project"))


# ------------------------------------------------------------- decision engine
@pytest.mark.asyncio
async def test_empty_memory_always_routes_onward(atlas):
    atlas.stream_fn = fake_stream("fresh ", "answer")
    events = await collect(atlas.run_turn("a brand new question"))

    done = events[-1]
    assert done["route"] == Route.LLM.value
    assert done["trace"]["llmCalls"] == 1


@pytest.mark.asyncio
async def test_an_exact_repeat_is_answered_from_memory(atlas):
    atlas.stream_fn = fake_stream("the considered answer about positioning")
    question = "how should we position the launch film"
    await collect(atlas.run_turn(question))

    # Same question again — must not reach the model.
    atlas.stream_fn = fake_stream("SHOULD NOT BE CALLED")
    events = await collect(atlas.run_turn(question))

    done = events[-1]
    assert done["route"] == Route.MEMORY.value
    assert done["trace"]["llmCalls"] == 0
    assert done["trace"]["llmCallsAvoided"] == 1
    assert "SHOULD NOT BE CALLED" not in done["full"]


@pytest.mark.asyncio
async def test_a_different_question_is_not_answered_from_memory(atlas):
    atlas.stream_fn = fake_stream("an answer about pricing structures here")
    await collect(atlas.run_turn("what should we charge for a launch film"))

    atlas.stream_fn = fake_stream("a different answer entirely")
    events = await collect(atlas.run_turn("render the final shot in 4k"))

    assert events[-1]["route"] == Route.LLM.value


@pytest.mark.asyncio
async def test_a_stored_fragment_is_never_replayed(tmp_path):
    """Too short to be a real answer — Atlas must call the model instead."""
    atlas = Atlas(MemoryManager(tmp_path))
    await atlas.memory.conversation.remember_turn(
        session_id="s", user_text="how should we position the launch film",
        atlas_text="ok", executives=[])

    atlas.stream_fn = fake_stream("a proper answer this time around")
    events = await collect(
        atlas.run_turn("how should we position the launch film"))

    assert events[-1]["route"] == Route.LLM.value


@pytest.mark.asyncio
async def test_a_stale_memory_is_never_replayed(tmp_path):
    atlas = Atlas(MemoryManager(tmp_path))
    record = await atlas.memory.conversation.remember_turn(
        session_id="s", user_text="how should we position the launch film",
        atlas_text="a long enough answer about positioning strategy",
        executives=[])
    record.ts = 0   # 1970 — far outside the replay window
    await atlas.memory.conversation.store.put(record)
    await atlas.memory.conversation.index.add(record)

    atlas.stream_fn = fake_stream("a fresh answer")
    events = await collect(
        atlas.run_turn("how should we position the launch film"))

    assert events[-1]["route"] == Route.LLM.value


@pytest.mark.asyncio
async def test_memory_answer_can_be_disabled_per_request(atlas):
    atlas.stream_fn = fake_stream("the considered answer about positioning")
    question = "how should we position the launch film"
    await collect(atlas.run_turn(question))

    atlas.stream_fn = fake_stream("a deliberately fresh answer")
    events = await collect(
        atlas.run_turn(question, allow_memory_answer=False))

    assert events[-1]["route"] == Route.LLM.value
    skipped = [s for s in events[-1]["trace"]["steps"]
               if s["verdict"] == Verdict.SKIPPED.value]
    assert skipped


@pytest.mark.asyncio
async def test_threshold_is_configurable(tmp_path):
    """An operator must be able to tune how eager replay is."""
    strict = Atlas(MemoryManager(tmp_path),
                   policy=PolicyConfig(memory_answer_threshold=1.01))
    strict.stream_fn = fake_stream("a long enough considered answer here")
    question = "how should we position the launch film"
    await collect(strict.run_turn(question))

    strict.stream_fn = fake_stream("called again because nothing can pass")
    events = await collect(strict.run_turn(question))
    # Even an exact repeat scores 0.99, below an impossible 1.01 bar.
    assert events[-1]["route"] == Route.LLM.value


# ----------------------------------------------------------------- no model
@pytest.mark.asyncio
async def test_no_provider_falls_back_to_deterministic_synthesis(atlas):
    """The documented no-key mode is a real answer, not an error."""
    atlas.stream_fn = None
    events = await collect(atlas.run_turn("plan the launch campaign"))

    done = events[-1]
    assert done["route"] == Route.TEMPLATE.value
    assert done["full"]
    assert done["trace"]["llmCalls"] == 0


@pytest.mark.asyncio
async def test_a_failing_model_degrades_to_synthesis_not_an_error(atlas):
    atlas.stream_fn = fake_stream(fail=True)
    events = await collect(atlas.run_turn("plan the launch campaign"))

    done = events[-1]
    assert done["full"]                      # the user still gets an answer
    assert done["route"] == Route.TEMPLATE.value


@pytest.mark.asyncio
async def test_a_mid_stream_failure_keeps_what_arrived(atlas):
    atlas.stream_fn = fake_stream("half an answer ", fail=True)
    events = await collect(atlas.run_turn("plan the launch campaign"))
    assert "half an answer " in events[-1]["full"]


# --------------------------------------------------------------- turn shape
@pytest.mark.asyncio
async def test_turn_emits_intent_plan_tokens_then_done(atlas):
    """Intent now precedes the plan: Atlas classifies before it orchestrates."""
    atlas.stream_fn = fake_stream("a", "b")
    events = await collect(atlas.run_turn("plan the launch campaign"))

    assert events[0]["type"] == "intent"
    assert events[1]["type"] == "plan"
    assert [e["type"] for e in events[2:-1]] == ["token", "token"]
    assert events[-1]["type"] == "done"


@pytest.mark.asyncio
async def test_plan_event_carries_the_fields_the_ui_renders(atlas):
    atlas.stream_fn = fake_stream("x")
    events = await collect(atlas.run_turn("price the launch film"))

    plan = next(e for e in events if e["type"] == "plan")["plan"]
    assert set(plan) == {"userText", "engaged", "primary", "edges", "briefs",
                         "atlas", "sources", "domains"}
    # Brief keys are JSON object keys, therefore strings.
    assert all(isinstance(k, str) for k in plan["briefs"])


@pytest.mark.asyncio
async def test_the_turn_is_persisted_for_future_recall(atlas):
    atlas.stream_fn = fake_stream("a durable answer worth remembering")
    await collect(atlas.run_turn("how do we price a launch film"))

    assert await atlas.memory.conversation.count() == 1


@pytest.mark.asyncio
async def test_trace_records_every_question_asked(atlas):
    atlas.stream_fn = fake_stream("answer")
    events = await collect(atlas.run_turn("plan the launch campaign"))

    questions = [s["question"] for s in events[-1]["trace"]["steps"]]
    assert "Does memory contain anything relevant?" in questions
    assert "Can memory answer this outright?" in questions


@pytest.mark.asyncio
async def test_a_persistence_failure_never_breaks_the_response(atlas,
                                                               monkeypatch):
    async def broken(**_kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(atlas.memory.conversation, "remember_turn", broken)
    atlas.stream_fn = fake_stream("the answer still arrives")

    events = await collect(atlas.run_turn("plan the launch campaign"))
    assert events[-1]["full"] == "the answer still arrives"

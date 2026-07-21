"""Narration and orchestration-event tests.

The product promise here is truthfulness: every line the user sees must be a
report of something that actually happened, carrying that thing's real data.
These tests exist to make that promise enforceable rather than aspirational.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from cinemaai.atlas import Atlas
from cinemaai.atlas import narration
from cinemaai.memory import MemoryManager


@pytest.fixture
def captured(tmp_path):
    """An Atlas whose published events are captured rather than broadcast."""
    events: list[dict] = []
    atlas = Atlas(MemoryManager(tmp_path), emit=events.append)
    return atlas, events


def fake_stream(*tokens: str):
    async def stream(_request: dict) -> AsyncIterator[str]:
        for token in tokens:
            yield token

    return stream


async def run(atlas: Atlas, utterance: str, **kwargs) -> dict:
    last = {}
    async for event in atlas.run_turn(utterance, **kwargs):
        if event["type"] == "done":
            last = event
    return last


# ------------------------------------------------------------------- phrasing
def test_lines_are_built_from_real_data_not_fixed_copy():
    one = narration.specialists_selected(["Mercer"], "Mercer")
    three = narration.specialists_selected(["Orion", "Mercer", "Nova"],
                                           "Orion")
    # The line changes because the underlying facts changed.
    assert one.line != three.line
    assert "Mercer on this." == one.line
    assert three.line == "Orion leads, with Mercer and Nova."


def test_memory_line_reports_the_actual_counts():
    empty = narration.memory_searched(domains=5, candidates=0, ms=1.2)
    found = narration.memory_searched(domains=5, candidates=3, ms=1.2)
    assert "Nothing on this yet" in empty.line
    assert "3 related entries" in found.line
    assert found.data["candidates"] == 3
    assert found.data["domains"] == 5


def test_singular_and_plural_are_handled():
    one = narration.memory_searched(domains=5, candidates=1, ms=1.0)
    assert "1 related entry" in one.line


def test_completion_line_distinguishes_a_memory_answer():
    from_memory = narration.complete("memory", 0, 1, 12.0)
    from_model = narration.complete("llm", 1, 0, 2400.0)
    assert "no model call needed" in from_memory.line
    assert "no model call needed" not in from_model.line


def test_events_carry_their_measurements():
    event = narration.memory_searched(domains=5, candidates=2,
                                      ms=1.234).to_event()
    assert event["payload"]["ms"] == 1.23
    assert event["payload"]["line"]


# ----------------------------------------------------------------- turn scope
def test_turn_id_is_attached_when_supplied():
    event = narration.received("hello").to_event("abc123")
    assert event["payload"]["turnId"] == "abc123"


def test_turn_id_is_omitted_when_absent():
    assert "turnId" not in narration.received("hello").to_event()["payload"]


@pytest.mark.asyncio
async def test_every_event_in_a_turn_shares_one_turn_id(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("an answer")
    await run(atlas, "plan the launch campaign")

    ids = {e["payload"]["turnId"] for e in events}
    assert len(ids) == 1


@pytest.mark.asyncio
async def test_separate_turns_get_separate_ids(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("an answer")
    await run(atlas, "plan the launch campaign")
    await run(atlas, "render the final shot in 4k")

    ids = {e["payload"]["turnId"] for e in events}
    assert len(ids) == 2


# ------------------------------------------------------------------ emission
@pytest.mark.asyncio
async def test_acknowledgement_is_the_very_first_event(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("answer")
    await run(atlas, "plan the launch campaign")

    assert events[0]["type"] == narration.ATLAS_RECEIVED


@pytest.mark.asyncio
async def test_selected_specialists_match_the_plan(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("answer")
    utterance = ("We just got a lead from a fintech founder — are they a fit, "
                 "and how would we price a launch film?")
    await run(atlas, utterance)

    plan = atlas.orchestrate(utterance)
    selected = next(e for e in events
                    if e["type"] == narration.ATLAS_SPECIALISTS_SELECTED)
    from cinemaai.atlas.roster import SPECIALISTS
    assert selected["payload"]["specialists"] == [
        SPECIALISTS[i].name for i in plan["engaged"]]
    assert selected["payload"]["lead"] == SPECIALISTS[plan["primary"]].name


@pytest.mark.asyncio
async def test_a_memory_hit_event_fires_only_on_an_actual_replay(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("a considered answer about positioning")
    question = "how should we position the launch film"

    await run(atlas, question)
    assert not [e for e in events
                if e["type"] == narration.ATLAS_MEMORY_HIT]

    events.clear()
    await run(atlas, question)
    assert [e for e in events if e["type"] == narration.ATLAS_MEMORY_HIT]


@pytest.mark.asyncio
async def test_model_events_do_not_fire_when_no_model_runs(captured):
    atlas, events = captured
    atlas.stream_fn = None
    await run(atlas, "plan the launch campaign")

    types = {e["type"] for e in events}
    assert narration.ATLAS_MODEL_CALLED not in types
    assert narration.ATLAS_RESPONDING not in types


@pytest.mark.asyncio
async def test_responding_fires_on_the_first_real_token(captured):
    """Not on a timer, and not before the model has actually produced text."""
    atlas, events = captured
    atlas.stream_fn = fake_stream("first", "second")
    await run(atlas, "plan the launch campaign")

    types = [e["type"] for e in events]
    assert types.index(narration.ATLAS_MODEL_CALLED) < \
           types.index(narration.ATLAS_RESPONDING)


@pytest.mark.asyncio
async def test_a_broken_subscriber_cannot_fail_the_turn(tmp_path):
    def explode(_event):
        raise RuntimeError("subscriber is broken")

    atlas = Atlas(MemoryManager(tmp_path), emit=explode)
    atlas.stream_fn = fake_stream("the answer still arrives")

    done = await run(atlas, "plan the launch campaign")
    assert done["full"] == "the answer still arrives"


@pytest.mark.asyncio
async def test_no_emitter_is_a_silent_no_op(tmp_path):
    atlas = Atlas(MemoryManager(tmp_path))   # emit=None
    atlas.stream_fn = fake_stream("fine")
    done = await run(atlas, "plan the launch campaign")
    assert done["full"] == "fine"


@pytest.mark.asyncio
async def test_completion_event_reports_the_route_actually_taken(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("a considered answer about positioning")
    question = "how should we position the launch film"

    await run(atlas, question)
    first = next(e for e in reversed(events)
                 if e["type"] == narration.ATLAS_COMPLETE)
    assert first["payload"]["route"] == "llm"

    events.clear()
    await run(atlas, question)
    second = next(e for e in reversed(events)
                  if e["type"] == narration.ATLAS_COMPLETE)
    assert second["payload"]["route"] == "memory"
    assert second["payload"]["llmCallsAvoided"] == 1

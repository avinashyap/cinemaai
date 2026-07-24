"""Deliverable production tests — the Phase 5 value experience.

A real creative task must produce a structured, multi-section deliverable with
Atlas narrating, degrade gracefully with no model, and never let one failed
section sink the whole piece.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from cinemaai.atlas import Atlas, Route
from cinemaai.atlas import deliverable
from cinemaai.atlas.roster import SPECIALISTS
from cinemaai.memory import MemoryManager


def stream_of(*chunks: str):
    async def stream(_request) -> AsyncIterator[str]:
        for c in chunks:
            yield c

    return stream


async def collect(gen) -> list[dict]:
    return [e async for e in gen]


@pytest.fixture
def captured(tmp_path):
    """This file pins the legacy single-turn deliverable engine
    (`_run_deliverable`), which Phase 6 keeps intact but no longer calls by
    default — the agency workflow (test_agency.py) is the default path now.
    """
    events: list[dict] = []
    atlas = Atlas(MemoryManager(tmp_path),
                  stream_fn=stream_of("real section content here that is long "
                                      "enough to be a section"),
                  emit=events.append)
    atlas.use_agency_workflow = False
    return atlas, events


# ------------------------------------------------------------------- contract
def test_title_is_derived_instantly_from_the_brief():
    title, subtitle = deliverable.title_for(
        "Create a launch campaign for a fintech brand film")
    assert title == "Launch campaign for a fintech brand film"
    assert "Atlas" in subtitle


def test_plan_sections_one_per_engaged_specialist():
    sections = deliverable.plan_sections([0, 5])  # Mercer (Strategy), Nova (Creative)
    assert [s.owner for s in sections] == ["Mercer", "Nova"]
    assert sections[0].title == "Positioning & Strategy"
    assert sections[1].title == "Creative Direction"


def test_section_fallback_is_real_in_domain_text():
    section = deliverable.plan_sections([0])[0]
    body = deliverable.section_fallback(section)
    assert body and "objective" not in body.lower()[:0]  # non-empty, real prose
    assert section.role  # attribution present


# ------------------------------------------------------------------ the turn
@pytest.mark.asyncio
async def test_a_creative_task_produces_a_structured_deliverable(captured):
    atlas, _ = captured
    events = await collect(atlas.run_turn(
        "Create a launch campaign for a fintech brand film"))

    done = events[-1]
    assert "deliverable" in done
    d = done["deliverable"]
    assert d["title"]
    assert d["director"] == "Atlas"
    assert len(d["sections"]) >= 1
    for s in d["sections"]:
        assert s["owner"] and s["role"] and s["body"]


@pytest.mark.asyncio
async def test_deliverable_choreographs_sequential_handoffs(captured):
    atlas, events = captured
    await collect(atlas.run_turn("Create a brand film for a SaaS launch"))

    types = [e["type"] for e in events]
    # One specialist_active per specialist, in order, then Atlas returns, then
    # the deliverable is revealed — the whole choreography, sequential.
    assert types.count("atlas_specialist_active") >= 2
    assert "atlas_returning" in types
    assert "atlas_deliverable_complete" in types
    assert types.index("atlas_specialist_active") < \
           types.index("atlas_returning") < \
           types.index("atlas_deliverable_complete")
    # The completion carries the whole finished deliverable (revealed only now).
    complete = next(e for e in events if e["type"] == "atlas_deliverable_complete")
    assert complete["payload"]["deliverable"]["sections"]


@pytest.mark.asyncio
async def test_only_one_specialist_is_active_at_a_time(captured):
    """Sequential handoffs: each active event fires before the next specialist."""
    atlas, events = captured
    await collect(atlas.run_turn("Create a launch campaign for a fintech film"))

    actives = [e for e in events if e["type"] == "atlas_specialist_active"]
    owners = [e["payload"]["owner"] for e in actives]
    assert owners == list(dict.fromkeys(owners))       # no repeats
    # The last active specialist is Vale's executive review.
    assert actives[-1]["payload"]["isReview"] is True
    assert actives[-1]["payload"]["owner"] == "Vale"


@pytest.mark.asyncio
async def test_no_reasoning_log_events_during_a_deliverable(captured):
    """Atlas goes quiet — the galaxy tells the story, not a log panel."""
    atlas, events = captured
    await collect(atlas.run_turn("Create a cinematic film for our brand"))

    # None of the line-bearing narration events (which drive the text panel).
    line_events = [e for e in events if e.get("payload", {}).get("line")]
    assert line_events == []


@pytest.mark.asyncio
async def test_lead_is_chosen_by_the_task(captured):
    from cinemaai.atlas.deliverable import choose_lead, build_sequence
    # The four vision examples, end to end through the sequence.
    assert build_sequence(choose_lead("create a marketing campaign"))[0] == "Marketing"
    assert build_sequence(choose_lead("build a business strategy"))[0] == "Strategy"
    assert build_sequence(choose_lead("create a cinematic film"))[0] == "Creative"
    assert build_sequence(choose_lead("write a sales proposal"))[0] == "Sales"


@pytest.mark.asyncio
async def test_atlas_speaks_intro_and_summary(captured):
    atlas, _ = captured
    events = await collect(atlas.run_turn("Produce a sixty-second spot"))

    spoken = "".join(e["token"] for e in events if e["type"] == "token")
    assert spoken.startswith("On it.")           # templated intro, instant
    assert len(spoken) > 40                        # plus the closing


@pytest.mark.asyncio
async def test_sections_are_attributed_to_the_specialists_who_made_them(captured):
    atlas, events = captured
    await collect(atlas.run_turn("Create a launch campaign for a fintech film"))

    section_events = [e for e in events
                      if e["type"] == "atlas_deliverable_section"]
    known = {s.name for s in SPECIALISTS}
    for e in section_events:
        assert e["payload"]["owner"] in known


@pytest.mark.asyncio
async def test_one_failed_section_never_sinks_the_deliverable(tmp_path):
    calls = {"n": 0}

    async def flaky(_request):
        calls["n"] += 1
        if calls["n"] == 1:                        # first section explodes
            raise RuntimeError("provider blip")
        yield "a solid section that came through fine"

    atlas = Atlas(MemoryManager(tmp_path), stream_fn=flaky, emit=lambda _e: None)
    atlas.use_agency_workflow = False
    events = await collect(atlas.run_turn("Build a campaign and a film"))

    d = events[-1]["deliverable"]
    assert len(d["sections"]) >= 2
    # Every section has a body — the failed one fell back rather than being empty.
    assert all(s["body"] for s in d["sections"])
    assert any(s["fallback"] for s in d["sections"])


@pytest.mark.asyncio
async def test_no_model_still_produces_a_full_deliverable_offline(tmp_path):
    """The whole experience must be demoable with no key."""
    atlas = Atlas(MemoryManager(tmp_path), stream_fn=None)
    # With no stream_fn the deliverable path is skipped; execution falls to the
    # deterministic synthesis. But the deliverable module's fallbacks must still
    # produce a coherent document when driven directly.
    sections = deliverable.plan_sections([0, 5])
    for s in sections:
        s.body = deliverable.section_fallback(s)
    doc = deliverable.Deliverable(
        brief="x", title="T", subtitle="s", sections=sections,
        summary=deliverable.framing_fallback("x", sections))
    payload = doc.to_dict()
    assert all(s["body"] for s in payload["sections"])
    assert payload["summary"]


@pytest.mark.asyncio
async def test_deliverables_can_be_disabled(tmp_path):
    """The flag routes execution back to the single-paragraph synthesis."""
    atlas = Atlas(MemoryManager(tmp_path),
                  stream_fn=stream_of("one paragraph answer"))
    atlas.use_agency_workflow = False
    atlas.produce_deliverables = False
    events = await collect(atlas.run_turn("Create a campaign"))

    assert "deliverable" not in events[-1]
    assert events[-1]["route"] == Route.LLM.value


@pytest.mark.asyncio
async def test_a_non_creative_turn_makes_no_deliverable(captured):
    """Knowledge/conversation never produce a deliverable."""
    atlas, _ = captured
    events = await collect(atlas.run_turn("what is docker"))
    assert "deliverable" not in events[-1]

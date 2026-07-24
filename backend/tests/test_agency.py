"""Phase 6 — the CinemaAI Creative Agency Workflow.

A real production request is no longer resolved in one turn: discovery and a
creative concept happen, then Atlas stops and waits for the user to approve or
request changes. Only approval unlocks production, review, and delivery.
These tests drive that whole lifecycle through `Atlas.run_turn()`, across
multiple turns, exactly as the real client would.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from cinemaai.atlas import Atlas
from cinemaai.atlas import agency
from cinemaai.atlas.project import CreativeConcept, Stage
from cinemaai.memory import MemoryManager


async def collect(gen) -> list[dict]:
    return [e async for e in gen]


def _fake_model():
    """Routes each call by a cue in its system prompt, so one fake model can
    drive every stage of the workflow realistically.
    """
    async def stream(request: dict) -> AsyncIterator[str]:
        system = request.get("system", "")
        if "SCENE" in system:
            yield ("SCENE 1\nPURPOSE: open\nDESCRIPTION: wide shot of the "
                   "product\nCAMERA_ANGLE: wide\nLENS: 35mm\nMOVEMENT: dolly in\n"
                   "LIGHTING: soft key\nPERFORMANCE_NOTES: confident\n"
                   "TRANSITION: cut\nIMAGE_PROMPT: a sleek product hero shot\n"
                   "VIDEO_PROMPT: slow dolly in, ambient hum, no music\n"
                   "---\n"
                   "SCENE 2\nPURPOSE: reveal\nDESCRIPTION: close on the logo\n"
                   "CAMERA_ANGLE: close-up\nLENS: 85mm\nMOVEMENT: static\n"
                   "LIGHTING: rim light\nPERFORMANCE_NOTES: calm\n"
                   "TRANSITION: fade\nIMAGE_PROMPT: a glowing logo close-up\n"
                   "VIDEO_PROMPT: static hold, soft foley, no music\n"
                   "---\n"
                   "PRODUCTION_NOTES: continuity holds across both shots")
        elif "TITLE" in system:
            yield ("TITLE: Quiet Confidence\nSUMMARY: A calm, premium launch "
                   "film.\nSTORY: We open on stillness, then reveal the "
                   "product.\nWHY_IT_WORKS: It stands apart by not shouting.\n"
                   "AUDIENCE: Discerning early adopters\nKEY_MESSAGE: Made "
                   "with intent\nEMOTIONAL_DIRECTION: Calm confidence\n"
                   "VISUAL_DIRECTION: Minimal, high-contrast\nMOOD: Serene\n"
                   "PALETTE: charcoal, ivory, copper\n"
                   "REFERENCES: Kubrick lighting, Apple product films")
        elif "continuity" in system and "production-readiness" in system:
            yield ("The shot list holds together — continuity and pacing are "
                   "consistent, and the brand tone lands cleanly.")
        elif "handing the finished production package" in system:
            yield "That's the finished package — ready for production."
        else:
            yield ("A grounded read on the audience and the competitive "
                   "landscape for this brief.")

    return stream


@pytest.fixture
def atlas(tmp_path, monkeypatch):
    """Every test gets a fast, deterministic double for the dedicated
    Anthropic calls (human_response / research_correction) by default — a
    real key may be configured in this environment's .env, and without this
    every revision-flow test would silently make real, paid, network-bound
    API calls. Tests that specifically exercise this behavior override it
    explicitly with their own monkeypatch.setattr, which still wins.
    """
    from cinemaai.atlas import orchestrator as orchestrator_module

    async def fake_human_response(utterance, brief, history=None):
        return "Got it."

    async def fake_research_correction(utterance, brief, concept_summary):
        return None

    monkeypatch.setattr(orchestrator_module, "human_response", fake_human_response)
    monkeypatch.setattr(orchestrator_module, "research_correction", fake_research_correction)

    events: list[dict] = []
    a = Atlas(MemoryManager(tmp_path), stream_fn=_fake_model(),
              emit=events.append)
    return a, events


# --------------------------------------------------------------- project.py
def test_stage_values_are_stable_strings():
    assert Stage.DISCOVERY.value == "discovery"
    assert Stage.CONCEPT_REVIEW.value == "concept_review"
    assert Stage.REVISING_CONCEPT.value == "revising_concept"
    assert Stage.PRODUCTION.value == "production"
    assert Stage.REVIEW.value == "review"
    assert Stage.DELIVERED.value == "delivered"


# -------------------------------------------------------------------- agency.py
def test_parse_concept_extracts_every_field():
    text = ("TITLE: X\nSUMMARY: Y\nSTORY: Z\nWHY_IT_WORKS: W\nAUDIENCE: A\n"
            "KEY_MESSAGE: K\nEMOTIONAL_DIRECTION: E\nVISUAL_DIRECTION: V\n"
            "MOOD: M\nPALETTE: red, blue\nREFERENCES: ref one, ref two")
    concept = agency.parse_concept(text)
    assert concept.title == "X" and concept.summary == "Y"
    assert concept.palette == ["red", "blue"]
    assert concept.references == ["ref one", "ref two"]
    assert not concept.fallback


def test_parse_concept_falls_back_gracefully_on_unlabeled_text():
    concept = agency.parse_concept("just a paragraph, no labels at all")
    assert concept.fallback is True
    assert concept.summary
    assert concept.title


def test_parse_production_builds_shots_and_notes():
    package = agency.parse_production(
        "SCENE 1\nDESCRIPTION: a\nIMAGE_PROMPT: b\nVIDEO_PROMPT: c\n---\n"
        "SCENE 2\nDESCRIPTION: d\nIMAGE_PROMPT: e\nVIDEO_PROMPT: f\n---\n"
        "PRODUCTION_NOTES: keep continuity")
    assert [s.number for s in package.shots] == [1, 2]
    assert package.shots[0].image_prompt == "b"
    assert package.production_notes == "keep continuity"
    assert not package.fallback


def test_koto_prompt_bounds_shot_count_and_bans_music():
    request = agency.compose_production_prompt(
        "brief", CreativeConcept(title="t", summary="s"))
    assert "between 4 and 10" in request["system"]
    assert "NEVER include music" in request["system"]


def test_koto_prompt_requires_a_complete_image_prompt():
    request = agency.compose_production_prompt(
        "brief", CreativeConcept(title="t", summary="s"))
    system = request["system"]
    for cue in ("composition and framing", "camera angle and lens",
                "character reference", "continuity", "cinematic style"):
        assert cue in system


def test_koto_prompt_requires_a_sound_design_clause_ending_no_music():
    request = agency.compose_production_prompt(
        "brief", CreativeConcept(title="t", summary="s"))
    system = request["system"]
    assert "SOUND DESIGN clause" in system
    assert "literal words" in system and "no music" in system


# ------------------------------------------------------------ the full lifecycle
@pytest.mark.asyncio
async def test_a_production_request_pauses_at_the_concept_gate(atlas):
    a, events = atlas
    done = (await collect(a.run_turn(
        "Create a launch film for a premium headphone brand",
        session_id="s1")))[-1]

    assert done["project"]["stage"] == "concept_review"
    assert done["project"]["concept"]["title"] == "Quiet Confidence"
    assert len(done["project"]["strategy"]) == 2   # Mercer + Ines

    actives = [e["payload"]["domain"] for e in events
               if e["type"] == "atlas_specialist_active"]
    assert actives == ["Strategy", "Marketing", "Creative"]
    assert any(e["type"] == "atlas_project_awaiting_approval" for e in events)

    project = a.projects.get("s1")
    assert project.stage is Stage.CONCEPT_REVIEW


@pytest.mark.asyncio
async def test_ambiguous_reply_asks_for_clarification_and_does_not_advance(atlas):
    a, events = atlas
    await collect(a.run_turn("Create a launch film", session_id="s2"))

    done = (await collect(a.run_turn("hmm okay", session_id="s2")))[-1]

    assert done["project"]["stage"] == "concept_review"
    assert "clear" in done["full"].lower() or "clarify" in done["full"].lower() \
        or "?" in done["full"]
    assert a.projects.get("s2").stage is Stage.CONCEPT_REVIEW


@pytest.mark.asyncio
async def test_request_changes_then_feedback_regenerates_the_concept(atlas):
    a, events = atlas
    await collect(a.run_turn("Create a launch film", session_id="s3"))

    asked = (await collect(a.run_turn("I'd like some changes",
                                      session_id="s3")))[-1]
    assert asked["project"]["stage"] == "revising_concept"
    assert a.projects.get("s3").stage is Stage.REVISING_CONCEPT

    revised = (await collect(a.run_turn(
        "make the tone bolder and more energetic", session_id="s3")))[-1]
    assert revised["project"]["stage"] == "concept_review"
    assert revised["project"]["concept"]["revision"] == 1
    assert a.projects.get("s3").stage is Stage.CONCEPT_REVIEW


@pytest.mark.asyncio
async def test_project_remembers_its_own_turns_across_the_lifecycle(atlas):
    """Atlas must be able to look back at THIS project's own conversation
    when handling a revision — not just the single latest message. Each
    stage of the project (start, request-changes, feedback) should append to
    the project's own history, independent of the general cross-session
    memory store.
    """
    a, _ = atlas
    await collect(a.run_turn("Create a launch film", session_id="s12"))
    proj = a.projects.get("s12")
    assert len(proj.history) == 1
    assert proj.history[0]["utterance"] == "Create a launch film"

    await collect(a.run_turn("I'd like some changes", session_id="s12"))
    assert len(proj.history) == 2

    await collect(a.run_turn("make the tone bolder", session_id="s12"))
    assert len(proj.history) == 3
    assert proj.history[-1]["utterance"] == "make the tone bolder"


@pytest.mark.asyncio
async def test_request_changes_falls_back_gracefully_with_no_anthropic_key(
        atlas, monkeypatch):
    """Without an Anthropic API key configured, both the initial 'request
    changes' click and the feedback turn must still work end to end via the
    documented fallback text — the human-like Anthropic response is an
    enhancement, never a hard dependency.
    """
    import dataclasses

    from cinemaai.atlas import orchestrator as orchestrator_module
    from cinemaai.atlas import research as research_module
    # Restore the REAL human_response/research_correction (the atlas fixture
    # replaces both with fast doubles by default) so this test exercises the
    # actual no-key fallback path inside them, not the fixture's stand-in.
    monkeypatch.setattr(orchestrator_module, "human_response",
                        research_module.human_response)
    monkeypatch.setattr(orchestrator_module, "research_correction",
                        research_module.research_correction)
    monkeypatch.setattr(research_module, "settings",
                        dataclasses.replace(research_module.settings,
                                            anthropic_api_key=""))

    a, _ = atlas
    await collect(a.run_turn("Create a launch film", session_id="s13"))
    asked = (await collect(a.run_turn("I'd like some changes",
                                      session_id="s13")))[-1]
    assert asked["project"]["stage"] == "revising_concept"
    assert asked["full"]  # non-empty fallback reply

    revised = (await collect(a.run_turn(
        "make it bolder", session_id="s13")))[-1]
    assert revised["project"]["stage"] == "concept_review"
    assert revised["full"]


def test_project_title_prefers_the_concepts_own_title_once_it_exists():
    """Regression: the page header was derived purely from a template of the
    ORIGINAL brief text and never updated — so a revision that changed the
    concept's actual direction (and Nova's own title for it) left the header
    frozen on the very first pass forever. The displayed title must reflect
    whatever the current, approved concept is actually called.
    """
    from cinemaai.atlas.project import Project

    proj = Project(id="p1", session_id="s1", brief="Image for a 10 second advert")
    title, _ = proj.title_and_subtitle()
    assert title == "Image for a 10 second advert"  # placeholder, no concept yet

    proj.concept = CreativeConcept(title="Fast-Track Finance with NatWest",
                                   summary="...", revision=0)
    title, _ = proj.title_and_subtitle()
    assert title == "Fast-Track Finance with NatWest"

    # A revision renames the concept — the header must follow it, not stick
    # to whatever the concept was FIRST called.
    proj.concept = CreativeConcept(title="Speed and Trust, Reimagined",
                                   summary="...", revision=1)
    title, _ = proj.title_and_subtitle()
    assert title == "Speed and Trust, Reimagined"


def test_project_title_falls_back_to_the_brief_when_concept_is_a_fallback():
    """A fallback concept (model produced nothing parseable) has no real
    title worth showing — the brief-derived placeholder is still correct."""
    from cinemaai.atlas.project import Project

    proj = Project(id="p1", session_id="s1", brief="Create a launch film")
    proj.concept = CreativeConcept(title="Creative Concept", summary="x",
                                   fallback=True)
    title, _ = proj.title_and_subtitle()
    assert title == "Launch film"


def test_concept_revision_prompt_marks_research_finding_as_ground_truth():
    """Regression: a literal correction must be set apart from the loose
    feedback text and marked non-negotiable, or the creative rewrite can
    smooth it over instead of applying it exactly.
    """
    concept = CreativeConcept(title="X", summary="A film for Acme Corp.")
    req = agency.compose_concept_revision_prompt(
        "brief", concept, "you got the company name wrong",
        research_finding="The correct company name is Acme Industries, not Acme Corp.")
    assert "VERIFIED CORRECTION" in req["prompt"]
    assert "Acme Industries" in req["prompt"]
    assert "do not rephrase" in req["prompt"]


def test_concept_revision_prompt_without_research_finding_is_unchanged():
    concept = CreativeConcept(title="X", summary="A calm film.")
    req = agency.compose_concept_revision_prompt("brief", concept, "make it bolder")
    assert "VERIFIED CORRECTION" not in req["prompt"]


@pytest.mark.asyncio
async def test_revision_relays_research_finding_to_mercer_and_into_the_prompt(
        atlas, monkeypatch):
    """The bug this fixes: revisions ignoring/garbling literal corrections.
    A dedicated Anthropic-only research step should verify the correction and
    relay it to Mercer (Strategy) so it isn't lost, and the concept-revision
    prompt actually sent to the (OpenAI) revision call should carry it.
    """
    from cinemaai.atlas import orchestrator as orchestrator_module

    async def fake_research(feedback, brief, concept_summary):
        assert "company name" in feedback
        return "The correct company name is Acme Industries."

    monkeypatch.setattr(orchestrator_module, "research_correction", fake_research)

    seen_prompts: list[dict] = []
    original_compose = agency.compose_concept_revision_prompt

    def spying_compose(*args, **kwargs):
        req = original_compose(*args, **kwargs)
        seen_prompts.append(req)
        return req

    monkeypatch.setattr(agency, "compose_concept_revision_prompt", spying_compose)

    a, events = atlas
    await collect(a.run_turn("Create a launch film for Acme Corp", session_id="s9"))
    await collect(a.run_turn("I'd like some changes", session_id="s9"))
    await collect(a.run_turn("you got the company name wrong",
                             session_id="s9"))

    proj = a.projects.get("s9")
    mercer_notes = [s for s in proj.strategy if s.title == "Correction Research"]
    assert mercer_notes, "research finding was not relayed to Mercer"
    assert "Acme Industries" in mercer_notes[0].body
    assert mercer_notes[0].owner == "Mercer"

    assert seen_prompts, "compose_concept_revision_prompt was never called"
    assert "Acme Industries" in seen_prompts[-1]["prompt"]


@pytest.mark.asyncio
async def test_approval_unlocks_production_review_and_delivery(atlas):
    a, events = atlas
    await collect(a.run_turn("Create a launch film", session_id="s4"))

    done = (await collect(a.run_turn("Looks great, approved",
                                     session_id="s4")))[-1]

    assert done["project"]["stage"] == "delivered"
    shots = done["project"]["production"]["shots"]
    assert len(shots) == 2
    assert all(s["imagePrompt"] and s["videoPrompt"] for s in shots)
    assert done["project"]["reviewNotes"]

    actives = [(e["payload"]["domain"], e["payload"]["isReview"])
               for e in events if e["type"] == "atlas_specialist_active"
               and e["payload"]["from"] is not None or
               e["payload"].get("domain") in ("Production", "Client Success")]
    domains = [e["payload"]["domain"] for e in events
               if e["type"] == "atlas_specialist_active"
               and e["payload"]["domain"] in ("Production", "Client Success")]
    assert domains == ["Production", "Client Success"]
    assert any(e["type"] == "atlas_project_delivered" for e in events)

    project = a.projects.get("s4")
    assert project.stage is Stage.DELIVERED


@pytest.mark.asyncio
async def test_project_action_button_overrides_ambiguous_text(atlas):
    """The explicit Approve/Request-Changes button is a deterministic signal —
    it must win even if the accompanying text (or silence) would otherwise be
    read as ambiguous.
    """
    a, _ = atlas
    await collect(a.run_turn("Create a launch film", session_id="s5"))

    done = (await collect(a.run_turn(
        "", session_id="s5", project_action="approve")))[-1]

    assert done["project"]["stage"] == "delivered"


@pytest.mark.asyncio
async def test_a_new_brief_mid_project_does_not_leak_into_a_normal_turn(atlas):
    """Sanity check: a session with no project at all is unaffected."""
    a, _ = atlas
    done = (await collect(a.run_turn("hello", session_id="s6")))[-1]
    assert "project" not in done or done.get("project") is None


@pytest.mark.asyncio
async def test_a_new_brief_starts_a_fresh_concept_instead_of_getting_stuck(atlas):
    """A brand-new creative brief while a concept is pending must NOT be read as
    an ambiguous reply — it abandons the pending concept and opens a new one, so
    a user can never be trapped by a concept whose window they no longer see.
    """
    a, _ = atlas
    first = (await collect(a.run_turn(
        "Create a launch film for a headphone brand", session_id="s7")))[-1]
    assert first["project"]["stage"] == "concept_review"
    first_id = first["project"]["id"]

    # A clear new brief — not an approve/revise reply.
    second = (await collect(a.run_turn(
        "Create a completely different film for a coffee brand",
        session_id="s7")))[-1]

    # A brand-new project, awaiting its own approval — not a clarification.
    assert second["project"]["stage"] == "concept_review"
    assert second["project"]["id"] != first_id
    assert "clear" not in second["full"].lower()  # not the ambiguity prompt
    assert a.projects.get("s7").id == second["project"]["id"]


@pytest.mark.asyncio
async def test_an_ad_shaped_new_brief_abandons_a_pending_concept(atlas):
    """Regression: 'a 15 second advert for Natwest Bank' — the real-world
    phrasing reported by a user — has no recognized production verb and no
    'my'/'I want' opener. Before the intent fix, this classified as REASONING,
    so the escape hatch never fired and the new brief was swallowed as
    ambiguous feedback on the old, unrelated project.
    """
    a, _ = atlas
    first = (await collect(a.run_turn(
        "Create a launch film for a boutique tea brand", session_id="s10")))[-1]
    assert first["project"]["stage"] == "concept_review"
    first_id = first["project"]["id"]

    second = (await collect(a.run_turn(
        "15 second advert for Natwest Bank", session_id="s10")))[-1]

    assert second["project"]["stage"] == "concept_review"
    assert second["project"]["id"] != first_id
    assert "clear" not in second["full"].lower()
    assert a.projects.get("s10").id == second["project"]["id"]


@pytest.mark.asyncio
async def test_a_short_reply_still_stays_with_the_pending_concept(atlas):
    """The escape hatch is only for genuine new briefs. A short approve/revise
    reply must still act on the pending concept, not start over.
    """
    a, _ = atlas
    first = (await collect(a.run_turn("Create a launch film", session_id="s8")))[-1]
    first_id = first["project"]["id"]

    # "make it bolder" is feedback, not a new brief → stays with the concept.
    revised = (await collect(a.run_turn("make it bolder", session_id="s8")))
    # request-changes path asks for feedback OR revises; either way same project.
    assert a.projects.get("s8").id == first_id

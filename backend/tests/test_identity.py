"""Local Identity Layer tests.

The product requirement: Atlas's self-knowledge is answered locally, never by a
model. Two things must both hold, and they pull against each other:

  * Every identity question resolves — asking "who are you" must not reach the
    cloud.
  * NO real request is captured — answering "who are our competitors" with
    Atlas's biography would be worse than a wasted model call.

So the resolver biases toward precision and falls through on doubt, and the
tests below pin both directions.
"""
from __future__ import annotations

import time

import pytest

from cinemaai.atlas import identity
from cinemaai.atlas.identity import IDENTITY_VERSION, resolve, snapshot
from cinemaai.atlas.roster import SPECIALISTS


# ------------------------------------------------------ the specified examples
# Every one of these is from the feature request and must be answered locally.
SPECIFIED = [
    "Who are you?",
    "What can you do?",
    "Who is Mercer?",
    "Who is Nova?",
    "How many agents do you have?",
    "What does CinemaAI do?",
    "Who leads strategy?",
    "What problems can your team solve?",
    "What is your personality?",
    "What is your mission?",
    "What is your role?",
    "What are your roles?",
]


@pytest.mark.parametrize("question", SPECIFIED)
def test_specified_questions_resolve_locally(question):
    answer = resolve(question)
    assert answer is not None, f"{question!r} must be answered locally"
    assert answer.text.strip()


@pytest.mark.parametrize("question", SPECIFIED)
def test_specified_questions_are_fast(question):
    """The budget is 50ms; this is deterministic string work, so microseconds."""
    start = time.perf_counter()
    for _ in range(50):
        resolve(question)
    per_call_ms = (time.perf_counter() - start) / 50 * 1000
    assert per_call_ms < 50, f"{per_call_ms:.3f}ms exceeds the 50ms budget"


# ------------------------------------------------------- must NOT be captured
# A false positive here is worse than a missed one: it answers a real request
# with Atlas's biography instead of doing the work.
@pytest.mark.parametrize("question", [
    "Create a launch campaign",
    "build me a film",
    "Generate a storyboard",
    "Who are our best clients?",
    "Compare GPT and Claude",
    "Mercer, look at this",           # addressing a specialist, not asking about
    "what should we charge for a launch film",
    "how do we position against three incumbents",
])
def test_real_requests_fall_through(question):
    assert resolve(question) is None, f"{question!r} must NOT be captured"


# ------------------------------------------------------------- content checks
def test_atlas_speaks_in_the_first_person():
    assert resolve("who are you").text.startswith("I'm Atlas")


def test_a_specialist_is_described_in_the_third_person():
    """The one-voice rule: Atlas talks about Mercer, never as Mercer."""
    answer = resolve("who is Mercer")
    assert answer.text.startswith("Mercer is my")
    assert answer.fields == ["Mercer"]


def test_every_specialist_is_answerable_by_name():
    for spec in SPECIALISTS:
        answer = resolve(f"who is {spec.name}")
        assert answer is not None
        assert spec.name in answer.text
        assert spec.role in answer.text


def test_domain_lead_maps_the_discipline_to_the_person():
    assert "Mercer" in resolve("who leads strategy").text
    assert "Nova" in resolve("who handles creative").text
    assert "Koto" in resolve("who runs production").text
    assert "Orion" in resolve("who owns sales").text


def test_count_reports_the_real_roster_size():
    answer = resolve("how many specialists do you have")
    assert str(len(SPECIALISTS)) in answer.text
    for spec in SPECIALISTS:
        assert spec.name in answer.text


def test_team_question_lists_what_each_solves():
    answer = resolve("what problems can your team solve")
    for spec in SPECIALISTS:
        assert spec.name in answer.text


def test_mission_personality_philosophy_company_each_resolve():
    assert resolve("what is your mission").topic == "mission"
    assert resolve("what is your personality").topic == "personality"
    assert resolve("what is your product philosophy").topic == "philosophy"
    assert resolve("what does cinemaai do").topic == "company"
    assert resolve("what can you do").topic == "capabilities"
    assert resolve("what can you produce").topic == "workflows"


# ----------------------------------------------------------- versioning / data
def test_answers_carry_the_version():
    assert resolve("who are you").version == IDENTITY_VERSION


def test_snapshot_is_complete_and_versioned():
    snap = snapshot()
    assert snap["version"] == IDENTITY_VERSION
    assert snap["atlas"]["name"] == "Atlas"
    assert snap["company"]["name"] == "CinemaAI"
    assert len(snap["specialists"]) == len(SPECIALISTS)
    for entry in snap["specialists"]:
        assert entry["name"] and entry["role"] and entry["solves"]


def test_identity_stays_in_sync_with_the_roster():
    """Names and roles come from the shared roster, so they cannot drift."""
    identity_names = [s.name for s in identity.SPECIALISTS_IDENTITY]
    assert identity_names == [s.name for s in SPECIALISTS]
    for ident, spec in zip(identity.SPECIALISTS_IDENTITY, SPECIALISTS):
        assert ident.role == spec.role
        assert ident.domain == spec.owner


def test_empty_input_resolves_to_nothing():
    assert resolve("") is None
    assert resolve("   ") is None


# ------------------------------------------------------------- turn integration
@pytest.mark.asyncio
async def test_identity_turn_never_calls_the_model(tmp_path):
    from cinemaai.atlas import Atlas, Route
    from cinemaai.memory import MemoryManager

    async def exploding_stream(_request):
        raise AssertionError("identity must never reach the model")
        yield  # pragma: no cover

    atlas = Atlas(MemoryManager(tmp_path), stream_fn=exploding_stream)
    events = [e async for e in atlas.run_turn("who is Mercer")]

    done = events[-1]
    assert done["route"] == Route.IDENTITY.value
    assert done["trace"]["llmCalls"] == 0
    assert done["trace"]["llmCallsAvoided"] == 1
    assert "Mercer is my" in done["full"]


@pytest.mark.asyncio
async def test_identity_short_circuits_before_the_direct_path(tmp_path):
    """Even with a working model, an identity question is answered for free."""
    from cinemaai.atlas import Atlas, Route
    from cinemaai.memory import MemoryManager

    async def stream(_request):
        yield "MODEL WAS CALLED"

    atlas = Atlas(MemoryManager(tmp_path), stream_fn=stream)
    events = [e async for e in atlas.run_turn("what can you do")]

    done = events[-1]
    assert done["route"] == Route.IDENTITY.value
    assert "MODEL WAS CALLED" not in done["full"]


@pytest.mark.asyncio
async def test_a_real_request_still_reaches_orchestration(tmp_path):
    from cinemaai.atlas import Atlas, Route
    from cinemaai.memory import MemoryManager

    atlas = Atlas(MemoryManager(tmp_path))   # no model configured
    events = [e async for e in atlas.run_turn("create a launch campaign")]

    done = events[-1]
    assert done["route"] != Route.IDENTITY.value


# ------------------------------------------------------------- out-of-domain
@pytest.mark.parametrize("utterance", [
    "build me code",
    "write me some code",
    "can you build code for a signup form",
    "debug my python function",
    "write a javascript function for me",
    "create an api for user auth",
    "generate a sql query",
    "fix this bug in my script",
])
def test_software_engineering_requests_are_recognized_as_out_of_domain(utterance):
    """Regression: CinemaAI is a creative/advertising studio, not a coding
    assistant. 'build' and 'create' are recognized execution verbs for a
    creative brief, so 'build me code' previously matched the execution-verb
    check and opened a full agency project — Mercer/Ines/Nova all doing
    "discovery" on a literal software request. Atlas must recognize this is
    outside what it does and say so directly, with no model call.
    """
    answer = resolve(utterance)
    assert answer is not None
    assert answer.topic == "out_of_domain"
    assert "don't write software" in answer.text


@pytest.mark.parametrize("utterance", [
    "build a launch film for Acme",
    "write a script for the launch film",
    "create a brand campaign for Acme",
    "build a concept for a coffee brand",
    "15 second advert for Natwest Bank",
    "develop a marketing plan",
    "make me a proposal",
])
def test_out_of_domain_pattern_does_not_swallow_real_creative_briefs(utterance):
    """The out-of-domain check is deliberately narrow — it requires an
    unambiguous software noun (code, an API, a bug, a named language), never
    the bare execution verb alone, so genuine creative briefs that happen to
    use "build"/"create"/"write"/"develop" are never misrouted.
    """
    answer = resolve(utterance)
    assert answer is None or answer.topic != "out_of_domain"

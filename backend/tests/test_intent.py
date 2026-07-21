"""Intent classification and execution-mode tests.

The product requirement: Atlas must not expose internal orchestration for
every request. Greeting someone should not wake six specialists.

Two properties matter, and they are not equally important:

  * CONVERSATION must never trigger orchestration. This is the fix.
  * A real request must NEVER be misrouted to CONVERSATION. This is the risk —
    under-serving a genuine request is a visible failure, whereas over-serving
    a casual one costs a panel flash.

Ambiguity therefore resolves upward, and the tests below encode that.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from cinemaai.atlas import Atlas, Mode, Route, classify_intent
from cinemaai.atlas import narration
from cinemaai.atlas.prompts import (compose_conversation_prompt,
                                    conversation_fallback)
from cinemaai.memory import MemoryManager


@pytest.fixture
def captured(tmp_path):
    events: list[dict] = []
    return Atlas(MemoryManager(tmp_path), emit=events.append), events


def fake_stream(*tokens: str):
    async def stream(_request: dict) -> AsyncIterator[str]:
        for token in tokens:
            yield token

    return stream


async def collect(generator) -> list[dict]:
    return [event async for event in generator]


# --------------------------------------------------------------- the examples
# Taken verbatim from the specification.
@pytest.mark.parametrize("utterance", [
    "Hi", "Hello", "How are you?", "Good morning", "Thanks",
    "Who are you?", "What can you do?",
])
def test_specified_conversation_examples(utterance):
    assert classify_intent(utterance).mode is Mode.CONVERSATION


@pytest.mark.parametrize("utterance", [
    "Help me plan the launch campaign",
    "Explain the prediction gap",
    "Compare these two positioning angles",
    "Research the fintech market",
    "Analyse our current positioning",
])
def test_specified_reasoning_examples(utterance):
    assert classify_intent(utterance).mode is Mode.REASONING


@pytest.mark.parametrize("utterance", [
    "Create a campaign.",
    "Generate a film.",
    "Build a marketing strategy.",
    "Produce content.",
])
def test_specified_execution_examples(utterance):
    assert classify_intent(utterance).mode is Mode.EXECUTION


# ------------------------------------------------------------------ coverage
@pytest.mark.parametrize("utterance", [
    "hey", "yo", "good evening", "cheers", "ok", "got it", "bye",
    "how's it going", "tell me about yourself", "what is CinemaAI",
    "does that make sense",
])
def test_more_conversational_forms(utterance):
    assert classify_intent(utterance).mode is Mode.CONVERSATION


def test_empty_input_is_conversational():
    """A UI artifact, not a request — nothing should spin up behind it."""
    assert classify_intent("").mode is Mode.CONVERSATION
    assert classify_intent("   ").mode is Mode.CONVERSATION


# ------------------------------------------------------- ambiguity resolution
def test_production_verbs_beat_a_polite_preamble():
    """'thanks, now build me a campaign' is work, not gratitude."""
    assert classify_intent(
        "thanks — now build me a campaign").mode is Mode.EXECUTION


def test_a_real_question_behind_a_greeting_is_not_small_talk():
    intent = classify_intent("hi, what should we charge for a launch film?")
    assert intent.mode is not Mode.CONVERSATION


def test_a_long_utterance_opening_with_a_greeting_is_not_small_talk():
    intent = classify_intent(
        "hello, we are a Series B fintech and we need positioning that makes "
        "us memorable against three incumbents")
    assert intent.mode is not Mode.CONVERSATION


def test_domain_nouns_are_not_production_verbs():
    """'launch' and 'film' are nouns here — questions about work, not orders.

    Including them in the verb list misrouted both of these to EXECUTION.
    """
    assert classify_intent(
        "what should we charge for a launch film?").mode is Mode.REASONING
    assert classify_intent(
        "help me plan the launch").mode is Mode.REASONING


def test_make_requires_an_object_to_count_as_production():
    """Bare 'make' would classify 'does that make sense' as production."""
    assert classify_intent("make me a teaser").mode is Mode.EXECUTION
    assert classify_intent("does that make sense").mode is Mode.CONVERSATION


def test_an_unrecognised_substantive_request_resolves_upward():
    """Never silently downgrade something we failed to classify."""
    intent = classify_intent(
        "the Aurora account needs its next milestone scheduled before Friday")
    assert intent.mode is Mode.REASONING


def test_intent_reports_its_evidence():
    intent = classify_intent("Create a campaign")
    assert intent.reasons
    assert "confidence" in intent.to_dict()


def test_conversation_skips_orchestration_and_memory():
    intent = classify_intent("hello")
    assert intent.needs_orchestration is False
    assert intent.needs_memory is False


def test_reasoning_and_execution_want_the_full_machinery():
    for utterance in ("Explain the prediction gap", "Create a campaign"):
        intent = classify_intent(utterance)
        assert intent.needs_orchestration is True
        assert intent.needs_memory is True


# ------------------------------------------------------------- turn behaviour
@pytest.mark.asyncio
async def test_conversation_publishes_no_orchestration_events(captured):
    """The actual fix: Mission Control must never open for a greeting."""
    atlas, events = captured
    atlas.stream_fn = fake_stream("Ready when you are.")

    await collect(atlas.run_turn("Hi"))

    assert events == []


@pytest.mark.asyncio
async def test_reasoning_does_publish_orchestration_events(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("an answer")

    await collect(atlas.run_turn("Explain the prediction gap"))

    assert [e for e in events if e["type"] == narration.ATLAS_RECEIVED]


@pytest.mark.asyncio
async def test_conversation_engages_no_specialists(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("Ready when you are.")

    turn = await collect(atlas.run_turn("Good morning"))

    assert not [e for e in turn if e["type"] == "plan"]
    assert not [e for e in events
                if e["type"] == narration.ATLAS_SPECIALISTS_SELECTED]


@pytest.mark.asyncio
async def test_conversation_does_not_search_memory(captured):
    atlas, events = captured
    atlas.stream_fn = fake_stream("Ready when you are.")

    turn = await collect(atlas.run_turn("Hello"))

    questions = [s["question"] for s in turn[-1]["trace"]["steps"]]
    assert "Does memory contain anything relevant?" not in questions


@pytest.mark.asyncio
async def test_conversation_route_is_reported(captured):
    atlas, _ = captured
    atlas.stream_fn = fake_stream("Ready when you are.")

    turn = await collect(atlas.run_turn("Hi"))
    assert turn[-1]["route"] == Route.CONVERSATION.value


@pytest.mark.asyncio
async def test_intent_is_the_first_event_of_every_turn(captured):
    atlas, _ = captured
    atlas.stream_fn = fake_stream("x")

    for utterance in ("Hi", "Explain the gap", "Create a campaign"):
        turn = await collect(atlas.run_turn(utterance))
        assert turn[0]["type"] == "intent"
        assert turn[0]["intent"]["mode"]


@pytest.mark.asyncio
async def test_conversation_still_answers(captured):
    atlas, _ = captured
    atlas.stream_fn = fake_stream("Ready ", "when ", "you are.")

    turn = await collect(atlas.run_turn("Hi"))
    assert turn[-1]["full"] == "Ready when you are."


@pytest.mark.asyncio
async def test_conversation_answers_without_a_model(captured):
    atlas, _ = captured
    atlas.stream_fn = None

    turn = await collect(atlas.run_turn("Hi"))
    assert turn[-1]["full"] == "Ready when you are."
    assert turn[-1]["trace"]["llmCalls"] == 0


@pytest.mark.asyncio
async def test_a_failing_model_still_answers_conversationally(captured):
    atlas, _ = captured

    async def broken(_request):
        raise RuntimeError("provider down")
        yield  # pragma: no cover

    atlas.stream_fn = broken
    turn = await collect(atlas.run_turn("Thanks"))
    assert turn[-1]["full"] == "Anytime."


@pytest.mark.asyncio
async def test_conversation_is_still_persisted(captured):
    """The session should read as one continuous conversation."""
    atlas, _ = captured
    atlas.stream_fn = fake_stream("Ready when you are.")

    await collect(atlas.run_turn("Hi"))
    assert await atlas.memory.conversation.count() == 1


@pytest.mark.asyncio
async def test_a_greeting_never_gets_replayed_for_a_real_question(captured):
    """Persisting small talk must not pollute recall for real work."""
    atlas, _ = captured
    atlas.stream_fn = fake_stream("Ready when you are.")
    await collect(atlas.run_turn("Hi"))

    atlas.stream_fn = fake_stream("a real considered answer about pricing")
    turn = await collect(
        atlas.run_turn("what should we charge for a launch film"))

    assert turn[-1]["route"] != Route.MEMORY.value


# ----------------------------------------------------------------- responses
def test_conversation_prompt_carries_no_mission_scaffolding():
    request = compose_conversation_prompt("hello")
    blob = request["system"] + request["prompt"]
    assert "You consulted" not in blob
    assert "already delegated" not in blob
    # The persona survives, so Atlas sounds like one continuous character.
    assert "Atlas" in request["system"]


def test_conversation_fallbacks_are_distinct_and_in_voice():
    assert conversation_fallback("hi") == "Ready when you are."
    assert conversation_fallback("thanks") == "Anytime."
    assert conversation_fallback("who are you") != conversation_fallback("hi")
    # Never an assistant-voice reply.
    for probe in ("hi", "thanks", "who are you", "what can you do"):
        assert "help you" not in conversation_fallback(probe).lower()

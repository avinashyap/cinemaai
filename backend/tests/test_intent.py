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
    "What is RAG?",
    "Explain MCP.",
    "How does memory work?",
    "Compare GPT and Claude.",
    "What is Docker?",
])
def test_specified_knowledge_examples(utterance):
    assert classify_intent(utterance).mode is Mode.KNOWLEDGE


@pytest.mark.parametrize("utterance", [
    "Help me decide between these two routes",
    "Analyse this positioning",
    "Research the fintech market",
    "Compare these two positioning angles",
    "Review the proposal",
    "Think through our launch sequence",
])
def test_specified_reasoning_examples(utterance):
    assert classify_intent(utterance).mode is Mode.REASONING


# The distinction the verb cannot make. Both of these are "compare".
def test_knowledge_and_reasoning_are_separated_by_ownership_not_verb():
    assert classify_intent(
        "compare GPT and Claude").mode is Mode.KNOWLEDGE
    assert classify_intent(
        "compare our two positioning angles").mode is Mode.REASONING
    assert classify_intent(
        "explain how vector databases work").mode is Mode.KNOWLEDGE
    assert classify_intent(
        "explain why our campaign underperformed").mode is Mode.REASONING


def test_your_is_never_mistaken_for_our_the_ownership_substring_bug():
    """Regression: "your" contains the literal substring "our" (y-OUR-),
    and the ownership list used to include unpadded needles like "our "
    with no leading space. Those match as an unanchored suffix, so "what
    are your roles" scored as analysis of "our own work" via "our " being
    found inside "your ", and was misrouted to REASONING/EXECUTION -
    Atlas launched a full campaign instead of answering the question.
    Reported live as "Atlas is not responding to... what are your roles".
    """
    for utterance in ("what are your roles", "what is your role",
                      "what's your role", "explain your process",
                      "what is your mission", "tell me about your approach"):
        intent = classify_intent(utterance)
        assert intent.mode is not Mode.EXECUTION, (
            f"{utterance!r} was misrouted to EXECUTION by the your/our bug")


def test_a_bare_question_never_summons_the_team():
    """Mission Control must never appear just because a question was asked."""
    for utterance in ("what is a storyboard?", "how does streaming work?",
                      "what does a producer do?"):
        intent = classify_intent(utterance)
        assert intent.mode is Mode.KNOWLEDGE
        assert intent.needs_orchestration is False


@pytest.mark.parametrize("utterance", [
    "Create a campaign.",
    "Generate a film.",
    "Build a marketing strategy.",
    "Produce content.",
])
def test_specified_execution_examples(utterance):
    assert classify_intent(utterance).mode is Mode.EXECUTION


@pytest.mark.parametrize("utterance", [
    "my concept for a new coffee brand",
    "here is my concept",
    "here's my concept",
    "a concept for a fitness app",
    "concept: a luxury watch brand launch",
    "I want a launch film for my SaaS product",
    "my request is a brand film for a bakery",
    "my brief for a luxury watch launch",
    "I'd like a proposal for a new client",
])
def test_presenting_a_brief_is_execution_even_with_no_recognized_verb(utterance):
    """The Mission Brief modal's whole purpose is exactly this shape of input
    — a user presenting a concept/brief/request, not ordering with an
    imperative verb. Before this, these fell through to the default
    REASONING path and Phase 6 never fired.
    """
    intent = classify_intent(utterance)
    assert intent.mode is Mode.EXECUTION


@pytest.mark.parametrize("utterance", [
    "15 second advert for Natwest Bank",
    "30-second commercial for Acme Corp",
    "a spot for Nike",
    "an ad for a local bakery",
    "campaign for Tesla's new model",
    "promo for the summer sale",
])
def test_ad_brief_shape_is_execution_even_with_no_recognized_verb(utterance):
    """Regression: a brief phrased as '<duration> <ad noun> for <brand>' (the
    common real-world shape, e.g. "15 second advert for Natwest Bank") has no
    recognized production verb and no "my"/"I want" opener, so it fell
    through to the default REASONING path — Phase 6 never fired, and a
    pending stale project's escape hatch (which requires EXECUTION intent)
    never triggered either, letting a brand-new brief get silently swallowed
    as feedback on an unrelated old project.
    """
    intent = classify_intent(utterance)
    assert intent.mode is Mode.EXECUTION


@pytest.mark.parametrize("utterance", [
    "a 30 second concept",
    "30 second concept",
    "I want a 30 second concept",
    "a 30-second concept",
    "I'd like a 15 second commercial",
    "a 60 sec campaign",
])
def test_duration_plus_ad_noun_is_execution_even_with_no_company_named(utterance):
    """Regression: 'I want a 30 second concept' (typed straight into the
    Mission Brief modal, no company named) still fell through to REASONING —
    the brief-presentation pattern required either a company via "...for X",
    or the deliverable noun to sit immediately after "my"/"I want" with no
    duration in between. A user very often gives just the duration and
    deliverable type with nothing else, and that alone is already a strong
    enough signal to be a creative brief.
    """
    intent = classify_intent(utterance)
    assert intent.mode is Mode.EXECUTION


@pytest.mark.parametrize("utterance", [
    "should we run a campaign this quarter",
    "what is a creative concept",
    "should we test a different concept",
    "help me decide between two concepts",
    "compare our concept against theirs",
    "what is a good advert",
])
def test_brief_presentation_pattern_does_not_swallow_real_reasoning_or_knowledge(utterance):
    """The brief-presentation pattern is anchored to the start of the
    utterance specifically so genuine strategy questions and explanations
    that merely mention "concept"/"campaign" are never misrouted into
    execution — none of these open with "my"/"I want"/"here's my".
    """
    assert classify_intent(utterance).mode is not Mode.EXECUTION


# ------------------------------------------------------------------ coverage
@pytest.mark.parametrize("utterance", [
    "hey", "yo", "good evening", "cheers", "ok", "got it", "bye",
    "how's it going", "tell me about yourself", "what is CinemaAI",
    "does that make sense", "good night", "how's your day?",
    "you're funny.", "nice work.", "tell me a joke.", "what do you think?",
    "well done", "love it",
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
    for utterance in ("Analyse this positioning", "Create a campaign"):
        intent = classify_intent(utterance)
        assert intent.needs_orchestration is True
        assert intent.needs_memory is True


def test_knowledge_consults_memory_but_never_orchestrates():
    """A question asked twice should be instant; it still gets no panel."""
    intent = classify_intent("what is RAG?")
    assert intent.needs_orchestration is False
    assert intent.needs_memory is True
    assert intent.is_direct_answer is True


def test_conversation_consults_nothing():
    intent = classify_intent("good morning")
    assert intent.needs_orchestration is False
    assert intent.needs_memory is False
    assert intent.is_direct_answer is True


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

    await collect(atlas.run_turn("Analyse this positioning"))

    assert [e for e in events if e["type"] == narration.ATLAS_RECEIVED]


@pytest.mark.asyncio
async def test_knowledge_publishes_no_orchestration_events(captured):
    """The Mission Control rule: a question is not coordination work."""
    atlas, events = captured
    atlas.stream_fn = fake_stream("Docker packages software into containers.")

    turn = await collect(atlas.run_turn("What is Docker?"))

    assert events == []
    assert turn[-1]["route"] == "knowledge"
    assert not [e for e in turn if e["type"] == "plan"]


@pytest.mark.asyncio
async def test_knowledge_does_consult_memory(captured):
    atlas, _ = captured
    atlas.stream_fn = fake_stream("An answer about retrieval augmentation.")

    turn = await collect(atlas.run_turn("What is RAG?"))

    questions = [s["question"] for s in turn[-1]["trace"]["steps"]]
    assert "Does memory contain anything relevant?" in questions


@pytest.mark.asyncio
async def test_a_repeated_question_is_answered_from_memory(captured):
    atlas, _ = captured
    atlas.stream_fn = fake_stream(
        "Docker packages software into portable containers.")
    await collect(atlas.run_turn("What is Docker?"))

    atlas.stream_fn = fake_stream("SHOULD NOT BE CALLED")
    turn = await collect(atlas.run_turn("What is Docker?"))

    assert turn[-1]["route"] == "memory"
    assert "SHOULD NOT BE CALLED" not in turn[-1]["full"]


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

    for utterance in ("Hi", "What is Docker?", "Analyse this",
                      "Create a campaign"):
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


# ---------------------------------------------------------- one voice, one partner
# CinemaAI's core philosophy: the user speaks with ONE intelligent person, Atlas.
# Specialists are Atlas's internal organisation — they support Atlas, they never
# replace Atlas and never address the user. These tests make that enforceable
# rather than a convention someone can quietly break with a prompt edit.
def test_specialist_prompts_are_internal_briefs_not_replies():
    from cinemaai.atlas.prompts import compose_specialist_prompt

    prompt = compose_specialist_prompt(0, "how should we position the launch")
    assert "internal brief for Atlas" in prompt
    assert "Atlas is the only one who speaks to them" in prompt
    # The phrasing that used to make a specialist address the user directly.
    assert "speaking directly to the user" not in prompt


def test_atlas_prompts_never_hand_the_conversation_over():
    from cinemaai.atlas.prompts import (compose_atlas_prompt,
                                        compose_conversation_prompt,
                                        compose_knowledge_prompt)

    plan = {"userText": "plan the launch", "domains": ["Strategy"],
            "sources": ["Marketing Operating System"]}
    for request in (compose_atlas_prompt(plan),
                    compose_conversation_prompt("hi"),
                    compose_knowledge_prompt("what is docker")):
        system = request["system"]
        assert "You are Atlas" in system


def test_atlas_refers_to_specialists_by_name_never_by_department():
    """"Creative is supporting" reads as a system; "Nova's on it" reads as a team."""
    from cinemaai.atlas.reasoning import Synthesis

    line = Synthesis.respond(["Strategy", "Creative"])
    assert "Mercer" in line and "Nova" in line
    for department in ("Strategy", "Creative", "Marketing", "Production"):
        assert department not in line

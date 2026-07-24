"""Dedicated Anthropic-only research step for revision feedback.

Bug fix (2026-07-22): a single-pass revision — feeding the user's feedback as
loose prose alongside the whole previous concept into whatever provider the
turn's chain happens to use — regularly ignored or paraphrased literal
corrections ("you got the company name wrong"). The model would rewrite the
concept wholesale instead of surgically applying the one fact the user
actually flagged.

This module is the fix: before Nova rewrites anything, a dedicated Claude
call (bypassing the turn's configured provider chain entirely) reads the
correction, does real web research when the correction concerns a verifiable
fact, and produces a short, literal finding. That finding is treated as
ground truth by the revision prompt and is also relayed into Mercer's
strategy notes so later turns don't regress on it.
"""
from __future__ import annotations

import logging

from ..api.settings import settings

log = logging.getLogger(__name__)

RESEARCH_MODEL = "claude-opus-4-8"


class ResearchError(RuntimeError):
    """Raised when the Anthropic research call can't be made or fails."""


async def research_correction(feedback: str, brief: str, concept_summary: str) -> str:
    """Verify the user's requested correction and return a literal finding.

    Uses the official Anthropic SDK directly — deliberately independent of
    `stream_fn` / the turn's `providerChain` — with the web_search tool so
    factual corrections (company names, dates, product names, etc.) are
    actually checked rather than guessed at.
    """
    if not settings.anthropic_api_key:
        raise ResearchError("Anthropic API key not configured for research step.")

    import anthropic

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    system = (
        "You are a fact-checking researcher supporting a creative agency. "
        "The client requested a specific correction to a creative concept. "
        "Your only job is to pin down, precisely and literally, what the "
        "correct fact or change is — using web search when the correction "
        "involves a verifiable real-world fact (a company name, a person, a "
        "date, a product). Respond with a short, literal finding: what was "
        "wrong, and exactly what it should be instead. Do not rewrite or "
        "improve the creative concept — that is someone else's job. If the "
        "feedback is a stylistic preference rather than a factual "
        "correction, say so plainly and restate the preference precisely."
    )
    prompt = (
        f"Client brief: \"{brief}\"\n\n"
        f"Current concept summary: \"{concept_summary}\"\n\n"
        f"Client's requested correction: \"{feedback}\"\n\n"
        f"What exactly needs to change?"
    )

    try:
        response = await client.messages.create(
            model=RESEARCH_MODEL,
            max_tokens=500,
            system=system,
            tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 3}],
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("research_correction: Anthropic call failed")
        raise ResearchError(str(exc)) from exc

    finding = "".join(
        block.text for block in response.content if getattr(block, "type", None) == "text"
    ).strip()
    if not finding:
        raise ResearchError("Anthropic research call returned no text.")
    return finding


async def human_response(utterance: str, brief: str,
                          history: list[dict] | None = None) -> str:
    """A natural, human-sounding acknowledgment of a revision request —
    always answered before any specialist is dispatched to do the actual
    work, and grounded in this project's own conversation so far (not just
    the single latest message).

    Deliberately a separate, dedicated Anthropic call rather than reusing
    whatever provider the turn's chain happens to be on — the point is that
    Atlas always sounds like it actually heard the person, every time a
    change is requested, before Mercer/Nova are handed anything.
    """
    if not settings.anthropic_api_key:
        raise ResearchError("Anthropic API key not configured for human response.")

    import anthropic

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    history_block = ""
    if history:
        lines = [f'- User: "{h["utterance"]}" → Atlas: "{h["reply"]}"'
                  for h in history[-8:]]
        history_block = (
            "This project's conversation so far, most recent last (refer "
            "back to it naturally if it's relevant — never recite it):\n"
            + "\n".join(lines) + "\n\n")

    system = (
        "You are Atlas, the operating system of CinemaAI, speaking directly "
        "to the client. They just asked for a change to a creative concept. "
        "Before anyone on the team touches it, YOU respond — briefly, "
        "warmly, like a sharp person who was actually listening, not a "
        "chatbot acknowledging a ticket. If their request references "
        "something said earlier in this conversation, show that you "
        "remember it. One or two short sentences. Never say \"I'll get the "
        "team on that\" or anything that sounds like a status update — just "
        "respond to them as a person would, then stop."
    )
    prompt = (
        f"{history_block}"
        f"The original brief: \"{brief}\"\n\n"
        f"What they just said: \"{utterance}\"\n\n"
        f"Respond to them directly."
    )

    try:
        response = await client.messages.create(
            model=RESEARCH_MODEL,
            max_tokens=200,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("human_response: Anthropic call failed")
        raise ResearchError(str(exc)) from exc

    text = "".join(
        block.text for block in response.content if getattr(block, "type", None) == "text"
    ).strip()
    if not text:
        raise ResearchError("Anthropic human-response call returned no text.")
    return text

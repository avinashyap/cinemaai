"""Narration — turning real orchestration state into Atlas's voice.

Every line here is a description of something that *has already happened*.
Nothing is emitted speculatively, nothing is emitted on a timer, and no line
exists without a corresponding real event carrying real data: the specialist
names are the ones actually selected, the domain count is the number actually
searched, the timings are measured.

That distinction is the whole point. "Bringing in Mercer, Nova and Ines" is not
a loading message — it is a report that selection ran and chose those three.
If selection had chosen differently the line would differ; if it had not run,
there would be no line.

Voice: executive creative director. Confident, calm, purposeful, brief. Never
"Please wait while I…", never a progress bar in words.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: Event types published to the orchestration bus. Named for what actually
#: occurred, not for a UI state — the panel is a view over these, never the
#: other way round.
ATLAS_RECEIVED = "atlas_received"
ATLAS_MEMORY_SEARCHED = "atlas_memory_searched"
ATLAS_MEMORY_HIT = "atlas_memory_hit"
ATLAS_SPECIALISTS_SELECTED = "atlas_specialists_selected"
ATLAS_KNOWLEDGE_CONSULTED = "atlas_knowledge_consulted"
ATLAS_PLAN_READY = "atlas_plan_ready"
ATLAS_MODEL_CALLED = "atlas_model_called"
ATLAS_RESPONDING = "atlas_responding"
ATLAS_COMPLETE = "atlas_complete"
ATLAS_SECTION_DONE = "atlas_section_done"
ATLAS_REVIEWING = "atlas_reviewing"


def _join(names: list[str]) -> str:
    """Oxford-free list joining, the way a person says it out loud."""
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} and {names[-1]}"


@dataclass
class Narration:
    """One line of Atlas's voice, bound to the event that produced it."""

    type: str
    line: str
    data: dict[str, Any]

    def to_event(self, turn_id: str | None = None) -> dict[str, Any]:
        """Serialize for the event bus.

        `turnId` scopes the line to the turn that produced it. Without it,
        two turns running at once interleave into a single unreadable stream
        — every line is individually true, but the sequence is a lie.
        """
        payload: dict[str, Any] = {"line": self.line, **self.data}
        if turn_id:
            payload["turnId"] = turn_id
        return {"type": self.type, "payload": payload}


def received(utterance: str, mode: str = "reasoning") -> Narration:
    """Fired the instant the request lands, before any work.

    Never fired for conversational turns — those bypass orchestration
    entirely, so there is nothing for a panel to report.
    """
    line = ("Reviewing your request." if mode == "reasoning"
            else "Taking this on.")
    return Narration(ATLAS_RECEIVED, line,
                     {"chars": len(utterance or ""), "mode": mode})


def memory_searched(domains: int, candidates: int, ms: float) -> Narration:
    """Fired after the memory sweep completes, with its real numbers."""
    if candidates:
        line = (f"Checked {domains} memory domains — "
                f"{candidates} related {'entry' if candidates == 1 else 'entries'} "
                f"from previous work.")
    else:
        line = f"Checked {domains} memory domains. Nothing on this yet."
    return Narration(ATLAS_MEMORY_SEARCHED, line,
                     {"domains": domains, "candidates": candidates,
                      "ms": round(ms, 2)})


def memory_hit(confidence: float) -> Narration:
    """Fired only when a stored answer actually cleared the confidence bar."""
    return Narration(
        ATLAS_MEMORY_HIT,
        "We've covered this before. Using what the team already concluded.",
        {"confidence": round(confidence, 3)})


def knowledge_consulted(titles: list[str]) -> Narration:
    """The documents retrieval actually selected."""
    return Narration(ATLAS_KNOWLEDGE_CONSULTED,
                     f"Pulling {_join(titles)}.",
                     {"documents": titles})


def specialists_selected(names: list[str], lead: str | None) -> Narration:
    """The specialists selection actually engaged, and who leads."""
    if not names:
        return Narration(ATLAS_SPECIALISTS_SELECTED,
                         "Handling this myself.", {"specialists": []})
    if lead and len(names) > 1:
        others = [n for n in names if n != lead]
        line = f"{lead} leads, with {_join(others)}."
    else:
        line = f"{_join(names)} on this."
    return Narration(ATLAS_SPECIALISTS_SELECTED, line,
                     {"specialists": names, "lead": lead})


def plan_ready(stages: int, confidence: int | None) -> Narration:
    """Planning complete — the panel's natural dismissal point."""
    if confidence is not None:
        line = f"Execution plan set. Team confidence {confidence}%."
    else:
        line = "Execution plan set."
    return Narration(ATLAS_PLAN_READY, line,
                     {"stages": stages, "confidence": confidence})


def model_called(provider_chain: list[str]) -> Narration:
    return Narration(ATLAS_MODEL_CALLED,
                     "Composing the response.",
                     {"providers": provider_chain})


def responding(route: str) -> Narration:
    return Narration(ATLAS_RESPONDING, "Responding.", {"route": route})


def complete(route: str, llm_calls: int, avoided: int,
             ms: float) -> Narration:
    if route == "memory":
        line = f"Answered from memory in {ms:.0f}ms — no model call needed."
    else:
        line = f"Done in {ms:.0f}ms."
    return Narration(ATLAS_COMPLETE, line,
                     {"route": route, "llmCalls": llm_calls,
                      "llmCallsAvoided": avoided, "ms": round(ms, 2)})


def section_done(owner: str, title: str) -> Narration:
    """Fired as one specialist's section of a deliverable lands."""
    return Narration(ATLAS_SECTION_DONE, f"{owner} finished {title.lower()}.",
                     {"owner": owner, "title": title})


def reviewing() -> Narration:
    """Fired when Atlas assembles the sections into the finished piece."""
    return Narration(ATLAS_REVIEWING, "Pulling it together.", {})

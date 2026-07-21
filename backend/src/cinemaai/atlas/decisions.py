"""Decision records — Atlas's reasoning, made inspectable.

Atlas must never be a black box that silently decided not to call a model. Every
step it considers appends a `DecisionStep`, whether or not that step changed the
outcome, and the resulting `DecisionTrace` is returned with the response and
logged.

This is what makes the cost-saving claim auditable: "memory answered this" is
only credible if you can see the score, the threshold and the record it matched.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Route(str, Enum):
    """Where a turn was ultimately answered from."""

    IDENTITY = "identity"      # answered from Atlas's local self-knowledge
    CONVERSATION = "conversation"  # answered directly; no orchestration ran
    MEMORY = "memory"          # a previous answer was reused verbatim
    KNOWLEDGE = "knowledge"    # answered from the knowledge index alone
    TEMPLATE = "template"      # deterministic synthesis, no model
    LLM = "llm"                # an external model was required
    ERROR = "error"


class Verdict(str, Enum):
    HIT = "hit"
    MISS = "miss"
    SKIPPED = "skipped"


@dataclass
class DecisionStep:
    """One question Atlas asked itself."""

    question: str
    verdict: Verdict
    detail: str = ""
    score: float | None = None
    threshold: float | None = None
    ms: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "question": self.question,
            "verdict": self.verdict.value,
            "detail": self.detail,
            "ms": round(self.ms, 2),
        }
        if self.score is not None:
            out["score"] = round(self.score, 4)
        if self.threshold is not None:
            out["threshold"] = self.threshold
        if self.data:
            out["data"] = self.data
        return out


@dataclass
class DecisionTrace:
    """The full record of how one turn was resolved."""

    utterance: str
    steps: list[DecisionStep] = field(default_factory=list)
    route: Route = Route.LLM
    llm_calls: int = 0
    llm_calls_avoided: int = 0
    started: float = field(default_factory=time.perf_counter)

    def step(self, question: str, verdict: Verdict, **kwargs: Any) -> DecisionStep:
        record = DecisionStep(question=question, verdict=verdict, **kwargs)
        self.steps.append(record)
        return record

    @property
    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.started) * 1000

    def to_dict(self) -> dict[str, Any]:
        return {
            "utterance": self.utterance,
            "route": self.route.value,
            "llmCalls": self.llm_calls,
            "llmCallsAvoided": self.llm_calls_avoided,
            "totalMs": round(self.elapsed_ms, 2),
            "steps": [s.to_dict() for s in self.steps],
        }

    def summary(self) -> str:
        """One line for the log."""
        return (f"route={self.route.value} "
                f"llm={self.llm_calls} avoided={self.llm_calls_avoided} "
                f"{self.elapsed_ms:.0f}ms "
                f"steps={len(self.steps)}")

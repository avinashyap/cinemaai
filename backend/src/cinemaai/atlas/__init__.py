"""Atlas — the central orchestrator and decision engine.

Atlas decides what happens to every request: whether memory already holds the
answer, which specialists wake, and whether an external model is needed at all.
See docs/Atlas.md.
"""
from __future__ import annotations

from .decisions import DecisionStep, DecisionTrace, Route, Verdict
from . import identity
from .identity import IDENTITY_VERSION
from .intent import Intent, Mode
from .intent import classify as classify_intent
from .orchestrator import Atlas
from .policy import MemoryDecisionEngine, PolicyConfig, confidence_for
from .roster import (AFFINITY, BRIEFS, KNOWLEDGE, MISSION_STAGES, OWNER_IDX,
                     SPECIALISTS, VOICE)

__all__ = [
    "Atlas", "DecisionStep", "DecisionTrace", "Route", "Verdict",
    "Intent", "Mode", "classify_intent",
    "identity", "IDENTITY_VERSION",
    "MemoryDecisionEngine", "PolicyConfig", "confidence_for",
    "AFFINITY", "BRIEFS", "KNOWLEDGE", "MISSION_STAGES", "OWNER_IDX",
    "SPECIALISTS", "VOICE",
]

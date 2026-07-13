"""Approved Concept — the Milestone 2 terminal artifact."""
from __future__ import annotations

from pydantic import BaseModel, Field

from .payloads import CreativeOutput, CritiqueOutput


class ApprovedConcept(BaseModel):
    """The concept that survived critique, with its full provenance chain.

    This is what Milestone 3 (Story Architect) will consume.
    """
    project: str
    run_id: str
    concept: CreativeOutput
    critique: CritiqueOutput
    positioning: str
    emotional_insight: str
    dossier_confidence: float = Field(ge=0.0, le=1.0)
    revisions_required: int = Field(
        default=0, description="Critique iterations before approval")
    approved_by: str = "critique_gate"
    prompt_versions: dict[str, str] = Field(
        default_factory=dict,
        description="agent -> prompt version that produced its artifact")

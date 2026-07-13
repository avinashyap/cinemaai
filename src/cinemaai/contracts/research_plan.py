"""Adaptive research contracts (Improvement 3).

The Research Agent composes its own search strategy instead of following a
template. Three model calls per research stage:

    1. PLAN      — what do I not know? which searches close those gaps?
    2. ASSESS    — given what came back: is this enough, or do I search again?
    3. DOSSIER   — synthesise the evidence into the structured dossier

The assess loop is bounded by `research.max_rounds` so adaptivity cannot spin.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class GapPriority(str, Enum):
    CRITICAL = "critical"     # the dossier is not credible without this
    IMPORTANT = "important"   # materially improves the dossier
    NICE = "nice_to_have"     # pursue only if budget remains


class KnowledgeGap(BaseModel):
    """Something the agent has determined it does not know."""
    gap: str = Field(description="What information is missing")
    why_it_matters: str = Field(description="What downstream decision it affects")
    priority: GapPriority = GapPriority.IMPORTANT


class PlannedQuery(BaseModel):
    query: str = Field(max_length=200)
    targets_gap: str = Field(description="Which gap this query closes")
    priority: GapPriority = GapPriority.IMPORTANT
    rationale: str = ""


class ResearchPlan(BaseModel):
    """Output of the PLAN call. The agent's own search strategy."""
    known_from_brief: list[str] = Field(
        default_factory=list,
        description="What is already established — do not search for these")
    gaps: list[KnowledgeGap] = Field(default_factory=list)
    queries: list[PlannedQuery] = Field(default_factory=list)
    stop_condition: str = Field(
        default="",
        description="What sufficient evidence looks like for this brief")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class SourceCredibility(str, Enum):
    PRIMARY = "primary"           # the company itself, filings, first-party
    REPUTABLE = "reputable"       # established press, research houses
    SECONDARY = "secondary"       # aggregators, blogs, syndicated
    UNRELIABLE = "unreliable"     # SEO spam, content farms, unattributable


class SourceAssessment(BaseModel):
    url: str
    credibility: SourceCredibility
    useful: bool = True
    reason: str = ""


class ResearchAssessment(BaseModel):
    """Output of the ASSESS call: is the evidence sufficient?"""
    sufficient: bool = Field(
        description="True when the stop condition is met and further searching "
                    "would not change the dossier")
    reasoning: str
    sources: list[SourceAssessment] = Field(default_factory=list)
    remaining_gaps: list[KnowledgeGap] = Field(default_factory=list)
    follow_up_queries: list[PlannedQuery] = Field(
        default_factory=list,
        description="Only when sufficient is False")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)

    @property
    def credible_urls(self) -> set[str]:
        return {s.url for s in self.sources
                if s.useful and s.credibility in (SourceCredibility.PRIMARY,
                                                  SourceCredibility.REPUTABLE)}

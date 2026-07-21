"""Research Dossier contract (Milestone 2).

Requirement 5: the Research Agent must never fabricate citations. Provenance
is therefore mandatory on every finding, and a SEARCH_PROVIDER-sourced finding
MUST carry a real source_url — enforced by validator, not by prompt alone.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class Provenance(str, Enum):
    """Where a finding came from. No other origins are permitted."""
    SEARCH_PROVIDER = "search_provider"
    CLIENT_BRIEF = "client_brief"
    UPLOADED_DOCUMENT = "uploaded_document"
    USER_INPUT = "user_input"
    INTERNAL_KNOWLEDGE = "internal_knowledge"


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ResearchFinding(BaseModel):
    """One claim with mandatory provenance."""
    claim: str
    provenance: Provenance
    source_url: Optional[str] = None
    source_ref: Optional[str] = Field(
        default=None,
        description="Document name / brief section when not a URL")
    confidence: Confidence = Confidence.MEDIUM

    @model_validator(mode="after")
    def _search_findings_need_urls(self) -> "ResearchFinding":
        if self.provenance is Provenance.SEARCH_PROVIDER and not self.source_url:
            raise ValueError(
                "finding claims SEARCH_PROVIDER provenance but has no source_url — "
                "fabricated citations are forbidden")
        return self

    @model_validator(mode="after")
    def _internal_knowledge_has_no_url(self) -> "ResearchFinding":
        if self.provenance is Provenance.INTERNAL_KNOWLEDGE and self.source_url:
            raise ValueError(
                "INTERNAL_KNOWLEDGE findings must not carry a source_url — "
                "cite SEARCH_PROVIDER or drop the URL")
        return self


class CompetitorProfile(BaseModel):
    name: str
    positioning: str = ""
    advertising_pattern: str = ""
    weakness: str = ""
    findings: list[ResearchFinding] = Field(default_factory=list)


class AudienceProfile(BaseModel):
    segment: str
    demographics: str = ""
    psychographics: str = ""
    current_beliefs: str = ""
    unmet_needs: str = ""
    where_they_are: str = ""


class EmotionalOpportunity(BaseModel):
    """The Research Agent's most strategically valuable output."""
    insight: str = Field(description="A human truth the category ignores")
    tension: str = Field(description="The unresolved conflict it creates")
    why_unexploited: str = ""
    supporting_findings: list[ResearchFinding] = Field(default_factory=list)


class ResearchDossier(BaseModel):
    """Structured research artifact consumed by the Strategy Agent."""
    company_analysis: str
    product_analysis: str
    market_analysis: str
    positioning_analysis: str
    existing_advertising_analysis: str
    competitors: list[CompetitorProfile] = Field(default_factory=list)
    audiences: list[AudienceProfile] = Field(default_factory=list)
    emotional_opportunities: list[EmotionalOpportunity] = Field(default_factory=list)
    findings: list[ResearchFinding] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    search_enabled: bool = False
    confidence: float = Field(
        default=0.5, ge=0.0, le=1.0,
        description="Self-assessed dossier confidence; drives escalation")

    # ------------------------------------------------------------ helpers
    def all_findings(self) -> list[ResearchFinding]:
        out = list(self.findings)
        for competitor in self.competitors:
            out.extend(competitor.findings)
        for opportunity in self.emotional_opportunities:
            out.extend(opportunity.supporting_findings)
        return out

    def cited_urls(self) -> set[str]:
        return {f.source_url for f in self.all_findings()
                if f.source_url}

    def provenance_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.all_findings():
            counts[finding.provenance.value] = counts.get(
                finding.provenance.value, 0) + 1
        return counts

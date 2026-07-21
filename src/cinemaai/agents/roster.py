"""The Milestone 2 agent roster.

Each agent is the shared runtime + a frozen payload contract + a versioned
prompt. Behavior lives in prompts; code owns validation and flow only.

Downstream agents (story, image_director, visual_qa) keep their prompts and
contracts in the repo but are NOT part of the M2 pipeline — they are wired in
Milestones 3 and 4.
"""
from __future__ import annotations

from ..contracts import payloads as P
from ..contracts.research import Provenance, ResearchDossier
from ..contracts.research_plan import ResearchAssessment, ResearchPlan
from .base import Agent, AgentExecutionError


class ResearchAgent(Agent):
    """Produces the Research Dossier consumed by Strategy.

    Beyond the base contract validation, this agent enforces the citation
    guarantee: a finding may only cite a URL that the SearchProvider actually
    returned. The contract blocks *missing* URLs; this blocks *invented* ones.
    """

    name = "research"
    payload_model = ResearchDossier

    @staticmethod
    def validate_citations(dossier: ResearchDossier,
                           allowed_urls: set[str]) -> list[str]:
        """Return a list of violations. Empty list = clean dossier."""
        violations: list[str] = []
        for finding in dossier.all_findings():
            if finding.provenance is not Provenance.SEARCH_PROVIDER:
                continue
            if finding.source_url not in allowed_urls:
                violations.append(
                    f"fabricated citation: '{finding.source_url}' was never "
                    f"returned by the search provider "
                    f"(claim: {finding.claim[:80]})")
        return violations


class ResearchFormatterAgent(Agent):
    """FORMAT call: transcribes research prose into the ResearchDossier contract.

    Deliberately dumb. It does no research, forms no judgement and drops no
    content — it converts already-written prose into JSON. Because it is not
    reasoning, it can run cold (temp 0.0) on a TINY model, and because it is not
    reasoning, its whole token budget goes to the object rather than being spent
    thinking on the way there. This is the single biggest reliability win in
    M3.1: the call that can fail validation no longer has to think.
    """
    name = "research_format"
    payload_model = ResearchDossier


class ResearchPlannerAgent(Agent):
    """PLAN call: the agent designs its own search strategy (Improvement 3)."""
    name = "research_plan"
    payload_model = ResearchPlan


class ResearchAssessorAgent(Agent):
    """ASSESS call: judges source credibility and evidence sufficiency."""
    name = "research_assess"
    payload_model = ResearchAssessment


class StrategyAgent(Agent):
    """Consumes the Research Dossier; produces positioning + creative brief."""
    name = "strategy"
    payload_model = P.StrategyOutput


class CreativeAgent(Agent):
    """Executive Creative Director: concept, script, storyboard, visual language."""
    name = "creative"
    payload_model = P.CreativeOutput


class CritiqueAgent(Agent):
    """Adversarial reviewer. Fresh context; judges only what was submitted."""
    name = "critique"
    payload_model = P.CritiqueOutput


ROSTER: dict[str, type[Agent]] = {
    "research_plan": ResearchPlannerAgent,
    "research_assess": ResearchAssessorAgent,
    "research": ResearchAgent,
    "research_format": ResearchFormatterAgent,
    "strategy": StrategyAgent,
    "creative": CreativeAgent,
    "critique": CritiqueAgent,
}

M2_ROSTER = ROSTER  # backwards-compatible alias

__all__ = ["Agent", "AgentExecutionError", "ResearchAgent",
           "ResearchFormatterAgent",
           "ResearchPlannerAgent", "ResearchAssessorAgent", "StrategyAgent",
           "CreativeAgent", "CritiqueAgent", "ROSTER", "M2_ROSTER"]

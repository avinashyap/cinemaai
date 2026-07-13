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


M2_ROSTER: dict[str, type[Agent]] = {
    "research": ResearchAgent,
    "strategy": StrategyAgent,
    "creative": CreativeAgent,
    "critique": CritiqueAgent,
}

__all__ = ["Agent", "AgentExecutionError", "ResearchAgent", "StrategyAgent",
           "CreativeAgent", "CritiqueAgent", "M2_ROSTER"]

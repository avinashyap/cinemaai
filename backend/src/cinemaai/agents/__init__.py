"""Agents: stateless, replaceable, prompt-driven."""
from .base import Agent, AgentExecutionError
from .research_service import EvidencePack, ResearchService, SearchBudget
from .roster import (M2_ROSTER, CreativeAgent, CritiqueAgent, ResearchAgent,
                     StrategyAgent)

__all__ = ["Agent", "AgentExecutionError", "ResearchAgent", "StrategyAgent",
           "CreativeAgent", "CritiqueAgent", "M2_ROSTER",
           "ResearchService", "EvidencePack", "SearchBudget"]

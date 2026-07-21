"""Frozen interface contracts.

envelope  — BRIEF / DELIVERABLE wire format
brief     — ClientBrief (pipeline input)
research  — ResearchDossier (M2; provenance-enforced)
payloads  — per-agent output payloads
concept   — ApprovedConcept (M2 terminal artifact)
"""
from .brief import ClientBrief, UploadedDocument, UserSource
from .concept import ApprovedConcept
from .envelope import (Assumption, Brief, Constraints, Cost, Deliverable,
                       Flag, FlagType, ProjectClass, ProjectRef, Weight)
from .research import (AudienceProfile, CompetitorProfile, Confidence,
                       EmotionalOpportunity, Provenance, ResearchDossier,
                       ResearchFinding)

__all__ = [
    "Brief", "Deliverable", "Constraints", "Cost", "Flag", "FlagType",
    "Assumption", "ProjectRef", "ProjectClass", "Weight",
    "ClientBrief", "UploadedDocument", "UserSource",
    "ResearchDossier", "ResearchFinding", "Provenance", "Confidence",
    "CompetitorProfile", "AudienceProfile", "EmotionalOpportunity",
    "ApprovedConcept",
]

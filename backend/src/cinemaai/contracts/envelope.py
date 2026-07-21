"""Frozen interface contracts — base BRIEF/DELIVERABLE envelope.

Field names may evolve at implementation level per the freeze agreement,
but the shape (brief in, deliverable out, rationale mandatory, flags,
cost) is the contract every agent honors.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field
import uuid


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class ProjectClass(str, Enum):
    client = "client"
    internal = "internal"


class Weight(str, Enum):
    L = "L"
    M = "M"
    H = "H"


class ProjectRef(BaseModel):
    slug: str
    project_class: ProjectClass = ProjectClass.internal
    weight: Weight = Weight.M


class Constraints(BaseModel):
    budget_gbp: Optional[float] = None
    budget_credits: Optional[float] = None
    deadline: Optional[str] = None
    brand_rules: list[str] = Field(default_factory=list)
    scope_refs: list[str] = Field(default_factory=list)


class Brief(BaseModel):
    """CEO/orchestrator -> agent envelope."""
    brief_id: str = Field(default_factory=lambda: new_id("brief"))
    to: str
    project: ProjectRef
    objective: str = Field(max_length=600)
    context: dict[str, Any] = Field(default_factory=dict)
    constraints: Constraints = Field(default_factory=Constraints)
    required_output: str
    gate: str


class AssumptionBasis(str, Enum):
    evidence = "evidence"
    inference = "inference"
    hypothesis = "hypothesis"


class Assumption(BaseModel):
    claim: str
    basis: AssumptionBasis


class FlagType(str, Enum):
    escalation = "escalation"
    spend_request = "spend_request"
    scope_touch = "scope_touch"
    reopen_trigger = "reopen_trigger"
    risk = "risk"


class Flag(BaseModel):
    type: FlagType
    detail: str


class Cost(BaseModel):
    tokens_in: int = 0
    tokens_out: int = 0
    credits: float = 0.0
    gbp: float = 0.0


class Deliverable(BaseModel):
    """Agent -> orchestrator envelope. `output` payload is agent-specific."""
    brief_ref: str
    from_agent: str
    output: dict[str, Any]
    rationale: str
    assumptions: list[Assumption] = Field(default_factory=list)
    flags: list[Flag] = Field(default_factory=list)
    cost: Cost = Field(default_factory=Cost)

"""The agency production workflow — a project that spans multiple turns.

Phase 6's core architectural change: a real production job is not resolved in
one turn. It has a lifecycle, and the user is a required participant in it:

    DISCOVERY → CONCEPT → (gate: user approves or requests changes) →
    PRODUCTION → REVIEW → DELIVERED

Everything before this module (`deliverable.py`, `_run_deliverable`) resolves
within a single `run_turn()` call. A `Project` outlives that — it is created on
one turn, waits (possibly indefinitely) across the approval gate, and is
resumed on a later, unrelated-looking turn ("approved", a button click, or
revision feedback). It therefore needs to be a persisted object with an
explicit stage, not a local variable.

Scope note: kept in-process, keyed by session, for now. This mirrors how
conversation state already partitions by session elsewhere in the codebase.
Durable persistence via `MemoryManager` is a natural later step if projects
need to survive a server restart — not required to ship this workflow.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class Stage(str, Enum):
    """Where a project is in the agency workflow."""

    DISCOVERY = "discovery"              # Mercer + Ines researching, in flight
    CONCEPT_REVIEW = "concept_review"     # concept presented — AWAITING the user
    REVISING_CONCEPT = "revising_concept"  # Atlas asked what to change — awaiting the answer
    PRODUCTION = "production"             # Koto producing, in flight
    REVIEW = "review"                     # Vale reviewing, in flight
    DELIVERED = "delivered"                # final package presented — the project is done


@dataclass
class StrategySection:
    """One contributor's part of the Stage 1 discovery brief."""

    owner: str
    role: str
    title: str
    body: str = ""
    fallback: bool = False

    def to_dict(self) -> dict:
        return {"owner": self.owner, "role": self.role, "title": self.title,
                "body": self.body, "fallback": self.fallback}


@dataclass
class CreativeConcept:
    """Nova's Stage 2 output — structured so it can be presented field by
    field, never as a markdown dump. `raw` retains the unparsed model output so
    a parsing miss never loses content — the summary field falls back to it.
    """

    title: str = ""
    summary: str = ""
    story: str = ""
    why_it_works: str = ""
    audience: str = ""
    key_message: str = ""
    emotional_direction: str = ""
    visual_direction: str = ""
    mood: str = ""
    palette: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    raw: str = ""
    fallback: bool = False
    revision: int = 0

    def to_dict(self) -> dict:
        return {
            "title": self.title, "summary": self.summary, "story": self.story,
            "whyItWorks": self.why_it_works, "audience": self.audience,
            "keyMessage": self.key_message,
            "emotionalDirection": self.emotional_direction,
            "visualDirection": self.visual_direction, "mood": self.mood,
            "palette": list(self.palette), "references": list(self.references),
            "fallback": self.fallback, "revision": self.revision,
        }


@dataclass
class Shot:
    """One scene of the production package — a shot list row plus its two
    generation prompts, produced together so they stay consistent with each
    other and with continuity from the previous shot.
    """

    number: int
    purpose: str = ""
    description: str = ""
    camera_angle: str = ""
    lens: str = ""
    movement: str = ""
    lighting: str = ""
    performance_notes: str = ""
    transition: str = ""
    image_prompt: str = ""
    video_prompt: str = ""

    def to_dict(self) -> dict:
        return {
            "number": self.number, "purpose": self.purpose,
            "description": self.description, "cameraAngle": self.camera_angle,
            "lens": self.lens, "movement": self.movement,
            "lighting": self.lighting,
            "performanceNotes": self.performance_notes,
            "transition": self.transition, "imagePrompt": self.image_prompt,
            "videoPrompt": self.video_prompt,
        }


@dataclass
class ProductionPackage:
    """Koto's Stage 3 output: the full shot list plus production notes."""

    shots: list[Shot] = field(default_factory=list)
    production_notes: str = ""
    fallback: bool = False

    def to_dict(self) -> dict:
        return {"shots": [s.to_dict() for s in self.shots],
                "productionNotes": self.production_notes,
                "fallback": self.fallback}


@dataclass
class Project:
    """One production job, tracked across every turn it takes."""

    id: str
    session_id: str | None
    brief: str
    stage: Stage = Stage.DISCOVERY
    strategy: list[StrategySection] = field(default_factory=list)
    concept: CreativeConcept | None = None
    production: ProductionPackage | None = None
    review_notes: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat())
    #: Turn-by-turn record of this project's own conversation — separate from
    #: the general cross-session memory store, so a revision request can
    #: reliably look back at exactly what was said about THIS concept,
    #: however many turns ago, rather than relying on fuzzy memory retrieval.
    history: list[dict] = field(default_factory=list)

    def remember_turn(self, utterance: str, reply: str) -> None:
        self.history.append({"utterance": utterance, "reply": reply})

    def title_and_subtitle(self) -> tuple[str, str]:
        """Prefer the concept's OWN title once Nova has actually named the
        thing — the templated brief-derived title is only a placeholder for
        the instant before any real work exists. Without this, a revision
        that changes the concept's direction (and its title) still left the
        page's own header frozen on the very first pass, forever.
        """
        from .deliverable import title_for
        if self.concept and self.concept.title and not self.concept.fallback:
            return self.concept.title, "A CinemaAI production, directed by Atlas"
        return title_for(self.brief)

    def to_dict(self) -> dict:
        title, subtitle = self.title_and_subtitle()
        return {
            "id": self.id,
            "brief": self.brief,
            "title": title,
            "subtitle": subtitle,
            "stage": self.stage.value,
            "strategy": [s.to_dict() for s in self.strategy],
            "concept": self.concept.to_dict() if self.concept else None,
            "production": self.production.to_dict() if self.production else None,
            "reviewNotes": self.review_notes,
            "createdAt": self.created_at,
            "director": "Atlas",
        }


class ProjectStore:
    """One active project per session.

    A session working on a project that has not yet reached DELIVERED owns the
    session's "current project" slot. Starting a genuinely new brief while one
    is still mid-flight replaces it — Atlas does not track a backlog of
    concurrent projects per user in this phase.
    """

    def __init__(self) -> None:
        self._by_session: dict[str, Project] = {}

    def get(self, session_id: str | None) -> Project | None:
        if not session_id:
            return None
        return self._by_session.get(session_id)

    def set(self, project: Project) -> None:
        if project.session_id:
            self._by_session[project.session_id] = project

    def clear(self, session_id: str | None) -> None:
        if session_id:
            self._by_session.pop(session_id, None)

    def awaiting_input(self, session_id: str | None) -> Project | None:
        """The project for this session IF it is paused, waiting on the user."""
        project = self.get(session_id)
        if project and project.stage in (Stage.CONCEPT_REVIEW,
                                         Stage.REVISING_CONCEPT):
            return project
        return None

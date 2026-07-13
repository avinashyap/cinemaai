"""Frozen per-agent output payloads for the MVP pipeline.

Brief -> Strategy -> Creative -> Critique -> Story -> Image Director
      -> Image Generation -> Visual QA -> Final Storyboard
"""
from __future__ import annotations

from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------- strategy
class Finding(BaseModel):
    claim: str
    basis: str  # evidence | inference | hypothesis
    source: Optional[str] = None


class Positioning(BaseModel):
    statement: str = Field(max_length=400)
    frame_of_reference: str = ""
    defensibility: str = ""


class AudienceShift(BaseModel):
    who: str
    believes_now: str
    must_believe_after: str


class CreativeBrief(BaseModel):
    business_objective: str
    audience: AudienceShift
    positioning_verbatim: str
    emotional_insight: str
    key_message: str
    format: str = "hero"
    success_deliverable: str


class StrategyOutput(BaseModel):
    """Consumes the Research Dossier (M2), not the raw client brief."""
    research_findings: list[Finding] = Field(default_factory=list)
    category_cliches: list[str] = Field(default_factory=list)
    positioning: Positioning
    campaign_objective_metric: str
    creative_brief: CreativeBrief
    dossier_dependencies: list[str] = Field(
        default_factory=list,
        description="Dossier findings/opportunities this strategy rests on")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


# ---------------------------------------------------------------- creative
class PredictionGap(BaseModel):
    familiar_pattern: str
    expectation: str
    break_: str = Field(alias="break")
    brand_reinforcement: str

    model_config = {"populate_by_name": True}


class Shot(BaseModel):
    shot: int
    visual: str
    camera: str = ""
    audio_intent: str = ""
    feeling: str = ""


class VisualLanguage(BaseModel):
    palette: list[dict] = Field(default_factory=list)   # {hex, meaning}
    light_logic: str = ""
    aesthetic_tier: str = "cinematic_realism"
    motif: str = ""
    forbidden: list[str] = Field(default_factory=list)


class CreativeOutput(BaseModel):
    concept_one_line: str
    concept_rationale: str
    prediction_gap: PredictionGap
    script: str
    storyboard: list[Shot]
    visual_language: VisualLanguage
    prompt_strategy: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


# ---------------------------------------------------------------- critique
class Recommendation(str, Enum):
    passed = "pass"
    pass_with_notes = "pass_with_notes"
    fail = "fail"


class CritiqueFinding(BaseModel):
    criterion: str          # generic|contradictory|unsupported|off_brand|below_price_point|
                            # strategically_inert|incomplete|prediction_gap_failure|beat_failure
    severity: str           # structural | significant | cosmetic
    specific: str
    why: str = ""
    required_fix: str


class CritiqueScores(BaseModel):
    """Nine-dimension scorecard (M3.0 Improvement 2). 0-10; 5 = competent.

    All fields default to 5 so a v1.0 critique payload remains valid — the
    scorecard is additive, not a breaking change.
    """
    originality: int = Field(default=5, ge=0, le=10)
    emotional_impact: int = Field(default=5, ge=0, le=10)
    brand_alignment: int = Field(default=5, ge=0, le=10)
    strategic_accuracy: int = Field(default=5, ge=0, le=10)
    clarity: int = Field(default=5, ge=0, le=10)
    memorability: int = Field(default=5, ge=0, le=10)
    differentiation: int = Field(default=5, ge=0, le=10)
    story_strength: int = Field(default=5, ge=0, le=10)
    execution_risk: int = Field(
        default=5, ge=0, le=10,
        description="Higher is SAFER to produce (10 = trivially generatable)")

    @property
    def mean(self) -> float:
        values = self.model_dump().values()
        return round(sum(values) / len(values), 2)

    @property
    def weakest(self) -> tuple[str, int]:
        items = self.model_dump()
        name = min(items, key=lambda k: items[k])
        return name, items[name]


class CritiqueOutput(BaseModel):
    recommendation: Recommendation
    findings: list[CritiqueFinding] = Field(default_factory=list)
    scores: CritiqueScores = Field(default_factory=CritiqueScores)
    cmo_test_survives: bool = True
    cmo_test_reasoning: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)

    @property
    def blocking_findings(self) -> list[CritiqueFinding]:
        """Structural + significant findings block the gate; cosmetic do not."""
        return [f for f in self.findings
                if f.severity in ("structural", "significant")]

    @property
    def has_structural(self) -> bool:
        return any(f.severity == "structural" for f in self.findings)

    def meets_bar(self, *, min_mean: float, min_any: int) -> bool:
        """Quality bar from config. A concept may pass critique's own verdict
        and still fail the bar — the orchestrator enforces both."""
        scores = self.scores.model_dump()
        return (self.scores.mean >= min_mean
                and min(scores.values()) >= min_any)


# ---------------------------------------------------------------- story
class Spine(BaseModel):
    hook: str
    want: str
    wall: str
    turn: str
    echo: str


class EKGPoint(BaseModel):
    pct_runtime: int
    valence: str            # positive | negative | mixed
    intensity: int = Field(ge=0, le=10)
    feeling: str = ""


class GapEntry(BaseModel):
    gap: str
    rating: str             # fillable | ambiguous_by_design | broken
    planted_clue: Optional[str] = None


class StoryOutput(BaseModel):
    one_feeling: str = Field(max_length=60)
    expect: str = ""
    get: str = ""
    feel: str = ""
    spine: Spine
    ekg: list[EKGPoint]
    gap_map: list[GapEntry] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _spine_beats_nonempty(self):
        for name, val in self.spine.model_dump().items():
            if not val.strip():
                raise ValueError(f"spine beat '{name}' is empty")
        return self


# ---------------------------------------------------------- image director
class ShotPrompt(BaseModel):
    shot: int
    purpose: str = "hero"           # reference | hero | environment | transition
    prompt: str
    negative: str = ""
    continuity_notes: str = ""


class ImageDirectorOutput(BaseModel):
    master_style_block: str
    character_block: str = ""
    shot_prompts: list[ShotPrompt]
    est_images: int = 0
    est_cost_gbp: float = 0.0
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


# ---------------------------------------------------------------- visual QA
class QACheck(BaseModel):
    item: str               # palette | subject_match | artifacts | composition | continuity
    result: str             # pass | fail | n_a
    evidence: str = ""


class ShotQA(BaseModel):
    shot: int
    image_path: str
    verdict: str            # pass | fail
    checks: list[QACheck]
    fix_note: str = ""


class VisualQAOutput(BaseModel):
    shots: list[ShotQA]
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)

    @property
    def failed_shots(self) -> list[int]:
        return [s.shot for s in self.shots if s.verdict == "fail"]


# ----------------------------------------------------------- final artifact
class StoryboardFrame(BaseModel):
    shot: int
    visual: str
    camera: str
    feeling: str
    beat: str = ""
    prompt: str = ""
    image_path: str = ""
    qa_verdict: str = ""


class FinalStoryboard(BaseModel):
    project: str
    concept_one_line: str
    one_feeling: str
    positioning: str
    spine: Spine
    frames: list[StoryboardFrame]
    total_cost_gbp: float = 0.0

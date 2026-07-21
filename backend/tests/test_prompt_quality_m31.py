"""M3.1 reasoning-quality changes: prompt versions, recalibrated bar, and the
`break_` serialisation defect found in live validation.

These do not test creative quality (a machine cannot). They test that the
mechanisms which ENFORCE creative quality actually work.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from cinemaai.contracts.payloads import CritiqueOutput, CritiqueScores
from cinemaai.core.config import Config
from cinemaai.observability.prompts import PromptRegistry
from cinemaai.orchestrator.pipeline_m2 import M2Pipeline, PipelineHalt
from cinemaai.providers.factory import build_providers
from cinemaai.contracts.brief import ClientBrief
from tests import fixtures_m2 as F

PROMPTS = "src/cinemaai/agents/prompts"


# ------------------------------------------------------- prompt versions live
def test_v2_prompts_are_the_active_versions():
    registry = PromptRegistry(PROMPTS)
    assert registry.resolve_version("research") == "v2.0"
    assert registry.resolve_version("strategy") == "v2.0"
    assert registry.resolve_version("creative") == "v2.0"
    assert registry.resolve_version("critique") == "v3.0"


def test_prior_versions_remain_pinnable_for_comparison():
    """A/B against the validated baseline must stay possible."""
    registry = PromptRegistry(PROMPTS)
    assert "v1.0" in registry.available_versions("creative")
    assert "v2.0" in registry.available_versions("critique")
    pinned = PromptRegistry(PROMPTS, pinned={"creative": "v1.0"})
    assert pinned.load("creative").version == "v1.0"


def test_creative_v2_addresses_the_observed_failures():
    text = Path(PROMPTS, "creative/v2.0.md").read_text(encoding="utf-8").lower()
    assert "boardroom" in text                  # the literal failure
    assert "voiceover" in text                  # VO-led narration
    for benchmark in ("wieden", "droga5", "apple", "nike", "stripe"):
        assert benchmark in text


def test_critique_v3_states_the_recalibrated_scale_and_verdict_rule():
    text = Path(PROMPTS, "critique/v3.0.md").read_text(encoding="utf-8").lower()
    assert "9–10" in text or "9-10" in text
    assert "significant" in text and "fail" in text
    assert "8.0" in text                        # the new bar


# --------------------------------------------- the recalibrated bar bites
def _critique(mean_scores: dict, recommendation="pass_with_notes") -> CritiqueOutput:
    return CritiqueOutput(recommendation=recommendation,
                          scores=CritiqueScores(**mean_scores))


def test_the_live_validation_concepts_would_now_all_fail():
    """Every M3.0 concept passed. Under the new bar, every one fails.

    These are the ACTUAL scorecards from live validation.
    """
    live_scores = {
        "ledgerline": dict(originality=6, emotional_impact=7, brand_alignment=5,
                           strategic_accuracy=8, clarity=5, memorability=6,
                           differentiation=5, story_strength=7, execution_risk=7),
        "kernel": dict(originality=6, emotional_impact=7, brand_alignment=9,
                       strategic_accuracy=9, clarity=6, memorability=7,
                       differentiation=7, story_strength=7, execution_risk=5),
        "halden": dict(originality=6, emotional_impact=5, brand_alignment=8,
                       strategic_accuracy=8, clarity=6, memorability=6,
                       differentiation=7, story_strength=6, execution_risk=8),
        "meridian": dict(originality=6, emotional_impact=7, brand_alignment=5,
                         strategic_accuracy=8, clarity=6, memorability=7,
                         differentiation=6, story_strength=7, execution_risk=4),
        "bolt": dict(originality=7, emotional_impact=6, brand_alignment=5,
                     strategic_accuracy=8, clarity=7, memorability=7,
                     differentiation=6, story_strength=6, execution_risk=4),
    }
    for name, scores in live_scores.items():
        critique = _critique(scores)
        assert not critique.meets_bar(min_mean=8.0, min_any=7), (
            f"{name} should FAIL the recalibrated bar (mean "
            f"{critique.scores.mean})")
        # ...and every one of them PASSED the old bar. That was the bug.
        assert critique.meets_bar(min_mean=6.0, min_any=4)


def test_an_exceptional_concept_still_passes():
    """The bar must be demanding, not impossible."""
    exceptional = _critique(dict(
        originality=9, emotional_impact=9, brand_alignment=8,
        strategic_accuracy=8, clarity=8, memorability=9,
        differentiation=9, story_strength=8, execution_risk=7))
    assert exceptional.meets_bar(min_mean=8.0, min_any=7)


def test_shipped_config_uses_the_recalibrated_bar():
    thresholds = Config.load("config").thresholds
    assert thresholds["critique_min_mean_score"] == 8.0
    assert thresholds["critique_min_any_score"] == 7


# ------------------------------------- the `break_` serialisation defect
def test_prediction_gap_break_is_persisted_under_its_alias(tmp_path):
    """LIVE BUG: all 10 M3.0 artifacts wrote `break_` instead of `break`,
    because model_dump_json omitted by_alias. `break` is a Python reserved
    word, so the contract aliases it -- persistence must honour the alias."""
    config = Config.load("config")
    providers = build_providers(config, run_dir=tmp_path / "run",
                                mock_fixtures=copy.deepcopy(F.M31_FIXTURES))
    pipeline = M2Pipeline(config=config, providers=providers, run_id="run-alias",
                          on_event=lambda *a: None)
    result = pipeline.run(ClientBrief.model_validate(F.CLIENT_BRIEF))

    saved = json.loads(
        Path(result.artifacts["creative"]).read_text(encoding="utf-8"))
    gap = saved["prediction_gap"]
    assert "break" in gap, "the alias must be used in the saved artifact"
    assert "break_" not in gap, "the raw field name must NOT leak to disk"
    assert gap["break"]                     # and it must be non-empty

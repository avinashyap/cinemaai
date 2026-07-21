"""End-to-end Milestone 2 pipeline: gates, loop guards, artifacts, traces."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cinemaai.contracts.concept import ApprovedConcept
from cinemaai.orchestrator.pipeline_m2 import PipelineHalt
from cinemaai.providers.search import StaticSearchProvider
from tests import fixtures_m2 as F


def test_full_pipeline_offline_with_one_critique_revision(make_pipeline, client_brief):
    """With a fail-then-pass fixture, the critique loop revises once."""
    pipeline = make_pipeline(
        {**F.M31_FIXTURES, "creative": [F.CREATIVE_FAIL, F.CREATIVE_PASS],
         "critique": [F.CRITIQUE_FAIL, F.CRITIQUE_EXCEPTIONAL]})
    result = pipeline.run(client_brief)

    approved = result.approved_concept
    assert isinstance(approved, ApprovedConcept)
    assert approved.revisions_required == 1              # failed once, then passed
    assert "empty soundstage" in approved.concept.concept_one_line
    assert approved.emotional_insight
    assert approved.dossier_confidence == pytest.approx(0.45)

    # every stage artifact persisted
    for stage in ("brief", "research", "strategy", "creative", "critique", "approved"):
        assert stage in result.artifacts
        assert Path(result.artifacts[stage]).exists()

    # prompt versions recorded per agent (M3.1 reasoning-quality prompts)
    assert approved.prompt_versions["strategy"] == "v2.0"
    assert approved.prompt_versions["research"] == "v2.0"


def test_execution_trace_is_complete_and_persisted(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)
    trace = result.trace

    assert trace.status == "completed"
    agents = [step.agent for step in trace.agent_steps]
    # adaptive research adds the plan call; offline runs skip assess (no search).
    # M3.1: research synthesis is two stages -- 'research_reason' (prose, does the
    # thinking) then 'research_format' (transcribes it into the contract). Both
    # appear in the trace because both are real model calls that cost real money;
    # collapsing them into one step would hide a call from the audit trail.
    # Under M3.1 fixtures the concept clears the bar first time: no revision.
    assert agents == ["research_plan", "research_reason", "research_format",
                      "strategy", "creative", "critique"]
    for step in trace.agent_steps:
        assert step.model and step.prompt_version and step.prompt_hash
        assert step.duration_ms > 0
        assert step.json_valid is True
        assert step.confidence is not None
        assert step.output_artifact          # every step links to its artifact
        # temperature is None for models that do not accept sampling params
        # (Opus 4.7+); recording a value there would be a lie in the trace.
        if step.model.startswith("claude-opus-4-8"):
            assert step.temperature is None
        else:
            assert step.temperature is not None

    creative_steps = trace.steps_for("creative")
    assert [s.status.value for s in creative_steps] == ["approved"]

    persisted = json.loads(Path(result.artifacts["trace"]).read_text(encoding="utf-8"))
    assert persisted["totals"]["agent_steps"] == 6   # research synthesis is two stages
    assert Path(result.artifacts["trace_md"]).read_text(encoding="utf-8").startswith("# Execution Trace")


def test_agent_metrics_and_cost_ledger_are_produced(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)

    metrics = json.loads(Path(result.artifacts["metrics"]).read_text(encoding="utf-8"))
    # M3.1: research is metered as two stages so the cost of reasoning and the
    # cost of formatting stay separately visible -- the formatter runs on TINY
    # and should be nearly free, which is only checkable if it is its own line.
    assert set(metrics) == {"research_plan", "research_reason", "research_format",
                            "strategy", "creative", "critique"}
    assert metrics["creative"]["executions"] == 1
    assert metrics["creative"]["rejections"] == 0
    assert metrics["creative"]["success_rate"] == 1.0
    # M3.1: the FORMAT stage is the only research call that emits JSON, so it is
    # the one whose validation rate is meaningful. The REASON stage emits prose
    # and cannot fail validation -- which is precisely the point of the split.
    assert metrics["research_format"]["json_validation_rate"] == 1.0

    costs = json.loads(Path(result.artifacts["costs"]).read_text(encoding="utf-8"))
    # plan + research_reason + research_format + strategy + creative + critique
    assert costs["calls"] == 6
    assert costs["total_gbp"] > 0
    # Research bills as two lines. Keeping them separate is deliberate: the
    # formatter runs on TINY and should be near-free, and that is only verifiable
    # if its cost is not folded into the reasoning call's.
    assert set(costs["by_agent"]) == {"research_plan", "research_reason",
                                      "research_format", "strategy",
                                      "creative", "critique"}
    # trace totals are a rounded projection; the ledger is the authority on cost
    assert result.trace.total_cost_gbp == pytest.approx(costs["total_gbp"], abs=1e-5)


def test_search_enabled_path_records_sources(make_pipeline, client_brief):
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline(
        {**F.M3_SEARCH_FIXTURES, **F.M31_CRIT},
        overrides={"search.provider": "static"}, search=search)
    result = pipeline.run(client_brief)

    assert result.trace.search_steps
    assert search.queries                                  # the provider was driven
    dossier = json.loads(Path(result.artifacts["research"]).read_text(encoding="utf-8"))
    cited = {f["source_url"] for f in dossier["findings"] if f["source_url"]}
    assert cited <= F.ALLOWED_URLS                         # only real URLs cited


def test_fabricated_citation_halts_the_pipeline(make_pipeline, client_brief):
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline(
        {**F.M3_SEARCH_FIXTURES, "research": F.DOSSIER_FABRICATED},
        overrides={"search.provider": "static"}, search=search)
    with pytest.raises(PipelineHalt, match="fabricated citation"):
        pipeline.run(client_brief)
    # trace preserved despite the halt
    assert pipeline._artifacts["trace"]


def test_research_gate_rejects_a_thin_dossier(make_pipeline, client_brief):
    pipeline = make_pipeline({**F.M2_FIXTURES, "research": F.DOSSIER_THIN})
    with pytest.raises(PipelineHalt, match="Research gate failed"):
        pipeline.run(client_brief)


def test_strategy_gate_rejects_too_few_cliches(make_pipeline, client_brief):
    pipeline = make_pipeline({**F.M2_FIXTURES, "strategy": F.STRATEGY_WEAK})
    with pytest.raises(PipelineHalt, match="Strategy gate failed"):
        pipeline.run(client_brief)


def test_critique_loop_guard_halts_after_configured_revisions(make_pipeline,
                                                              client_brief):
    pipeline = make_pipeline(
        {**F.M2_FIXTURES, "creative": [F.CREATIVE_FAIL],
         "critique": [F.CRITIQUE_FAIL]},
        overrides={"iteration_limits.critique_revisions": 1})
    with pytest.raises(PipelineHalt, match="after 2 attempts"):
        pipeline.run(client_brief)
    assert Path(pipeline._artifacts["trace"]).exists()     # nothing lost


def test_precheck_rejects_short_storyboard_before_paying_for_critique(
        make_pipeline, client_brief):
    pipeline = make_pipeline(
        {**F.M31_FIXTURES, "creative": [F.CREATIVE_SHORT, F.CREATIVE_PASS],
         "critique": [F.CRITIQUE_EXCEPTIONAL]},
        overrides={"thresholds.min_storyboard_shots": 8})
    result = pipeline.run(client_brief)
    assert result.approved_concept.revisions_required == 1
    # the short attempt never reached critique: only one critique call
    assert len(result.trace.steps_for("critique")) == 1


def test_strict_critique_threshold_rejects_pass_with_notes(make_pipeline,
                                                           client_brief):
    pipeline = make_pipeline(
        {**F.M2_FIXTURES, "creative": [F.CREATIVE_PASS],
         "critique": [F.CRITIQUE_PASS]},
        overrides={"thresholds.critique_pass": "pass",
                   "iteration_limits.critique_revisions": 0})
    with pytest.raises(PipelineHalt):
        pipeline.run(client_brief)


def test_config_snapshot_is_recorded_in_the_trace(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)
    snapshot = result.trace.config_snapshot
    assert snapshot["providers"]["reasoning"] == "mock"
    assert snapshot["search"]["provider"] == "none"
    assert snapshot["thresholds"]["critique_pass"] == "pass_with_notes"


# ------------------------------------------------------- M3.0 improvements
def test_adaptive_research_plans_its_own_queries(make_pipeline, client_brief):
    """The agent composes the search strategy; no template is used."""
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline({**F.M3_SEARCH_FIXTURES, **F.M31_CRIT},
                             overrides={"search.provider": "static"},
                             search=search)
    result = pipeline.run(client_brief)

    # the queries actually run are the ones the PLANNER wrote
    planned = {q["query"] for q in F.RESEARCH_PLAN["queries"]}
    assert set(search.queries) == planned
    assert Path(result.artifacts["research_plan"]).exists()

    plan = json.loads(Path(result.artifacts["research_plan"]).read_text(encoding="utf-8"))
    assert plan["gaps"] and plan["stop_condition"]
    assert plan["queries"][0]["priority"] == "critical"     # critical first


def test_adaptive_research_stops_when_agent_judges_evidence_sufficient(
        make_pipeline, client_brief):
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline({**F.M3_SEARCH_FIXTURES, **F.M31_CRIT},
                             overrides={"search.provider": "static"},
                             search=search)
    result = pipeline.run(client_brief)
    assessment = json.loads(Path(result.artifacts["research_assessment"]).read_text(encoding="utf-8"))
    assert assessment["sufficient"] is True
    # one round only: it did not keep searching after declaring sufficiency
    assert len(result.trace.steps_for("research_assess")) == 1


def test_adaptive_research_runs_a_second_round_when_insufficient(
        make_pipeline, client_brief):
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline(
        {**F.M3_SEARCH_FIXTURES, **F.M31_CRIT,
         "research_assess": [F.ASSESS_INSUFFICIENT, F.ASSESS_SUFFICIENT]},
        overrides={"search.provider": "static"}, search=search)
    result = pipeline.run(client_brief)

    assert len(result.trace.steps_for("research_assess")) == 2
    # the follow-up query the ASSESSOR wrote was actually executed
    assert "cinematic AI production studio pricing enterprise" in search.queries


def test_adaptive_research_round_limit_is_enforced(make_pipeline, client_brief):
    """An agent that never declares sufficiency must still be stopped."""
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline(
        {**F.M3_SEARCH_FIXTURES, **F.M31_CRIT,
         "research_assess": F.ASSESS_INSUFFICIENT},
        overrides={"search.provider": "static", "research.max_rounds": 2},
        search=search)
    result = pipeline.run(client_brief)          # completes, does not spin
    assert len(result.trace.steps_for("research_assess")) == 2


def test_offline_research_still_plans_and_declares_gaps(make_pipeline,
                                                        client_brief):
    pipeline = make_pipeline()                   # search disabled by default
    result = pipeline.run(client_brief)
    plan = json.loads(Path(result.artifacts["research_plan"]).read_text(encoding="utf-8"))
    assert plan["gaps"]                          # gaps named even with no search
    assert result.trace.steps_for("research_assess") == []   # nothing to assess


def test_quality_bar_rejects_a_mediocre_concept_the_critic_passed(
        make_pipeline, client_brief):
    """Config bar is enforced independently of the critic's own verdict."""
    pipeline = make_pipeline(
        {**F.M2_FIXTURES, "creative": [F.CREATIVE_PASS],
         "critique": [F.CRITIQUE_PASS_BUT_MEDIOCRE]},
        overrides={"iteration_limits.critique_revisions": 0,
                   "thresholds.critique_min_mean_score": 6.0})
    with pytest.raises(PipelineHalt):
        pipeline.run(client_brief)
    step = pipeline._trace_ref.steps_for("creative")[-1] \
        if hasattr(pipeline, "_trace_ref") else None
    assert step is None or "quality bar" in step.notes


def test_quality_bar_can_be_disabled(make_pipeline, client_brief):
    pipeline = make_pipeline(
        {**F.M2_FIXTURES, "creative": [F.CREATIVE_PASS],
         "critique": [F.CRITIQUE_PASS_BUT_MEDIOCRE]},
        overrides={"thresholds.critique_min_mean_score": 0.0,
                   "thresholds.critique_min_any_score": 0})
    result = pipeline.run(client_brief)          # mediocre now passes
    assert result.approved_concept.revisions_required == 0


def test_critique_scorecard_is_persisted(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)
    critique = json.loads(Path(result.artifacts["critique"]).read_text(encoding="utf-8"))
    assert set(critique["scores"]) == {
        "originality", "emotional_impact", "brand_alignment",
        "strategic_accuracy", "clarity", "memorability", "differentiation",
        "story_strength", "execution_risk"}
    assert critique["scores"]["originality"] == 9


def test_knowledge_versions_recorded_in_trace(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)
    knowledge = result.trace.config_snapshot["knowledge"]
    assert knowledge["creative_standards"]["version"] == "v1.0"
    assert knowledge["production_standards"]["version"] == "v1.0"
    assert knowledge["creative_standards"]["lines"] == 1448   # ingested verbatim

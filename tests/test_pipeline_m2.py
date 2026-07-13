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
    pipeline = make_pipeline()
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

    # prompt versions recorded per agent
    assert approved.prompt_versions["strategy"] == "v1.1"
    assert approved.prompt_versions["research"] == "v1.0"


def test_execution_trace_is_complete_and_persisted(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)
    trace = result.trace

    assert trace.status == "completed"
    agents = [step.agent for step in trace.agent_steps]
    assert agents == ["research", "strategy", "creative", "critique",
                      "creative", "critique"]
    for step in trace.agent_steps:
        assert step.model and step.prompt_version and step.prompt_hash
        assert step.duration_ms > 0
        assert step.json_valid is True
        assert step.confidence is not None
        assert step.output_artifact
        assert step.temperature is not None

    # rejected then approved creative
    creative_steps = trace.steps_for("creative")
    assert [s.status.value for s in creative_steps] == ["rejected", "approved"]

    persisted = json.loads(Path(result.artifacts["trace"]).read_text())
    assert persisted["totals"]["agent_steps"] == 6
    assert Path(result.artifacts["trace_md"]).read_text().startswith("# Execution Trace")


def test_agent_metrics_and_cost_ledger_are_produced(make_pipeline, client_brief):
    pipeline = make_pipeline()
    result = pipeline.run(client_brief)

    metrics = json.loads(Path(result.artifacts["metrics"]).read_text())
    assert set(metrics) == {"research", "strategy", "creative", "critique"}
    assert metrics["creative"]["executions"] == 2
    assert metrics["creative"]["rejections"] == 1
    assert metrics["creative"]["success_rate"] == 0.5
    assert metrics["research"]["json_validation_rate"] == 1.0

    costs = json.loads(Path(result.artifacts["costs"]).read_text())
    assert costs["calls"] == 6
    assert costs["total_gbp"] > 0
    assert set(costs["by_agent"]) == {"research", "strategy", "creative", "critique"}
    assert result.trace.total_cost_gbp == pytest.approx(costs["total_gbp"], rel=1e-6)


def test_search_enabled_path_records_sources(make_pipeline, client_brief):
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline(
        {**F.M2_FIXTURES, "research": F.DOSSIER_WITH_SEARCH},
        overrides={"search.provider": "static"}, search=search)
    result = pipeline.run(client_brief)

    assert result.trace.search_steps
    assert search.queries                                  # the provider was driven
    dossier = json.loads(Path(result.artifacts["research"]).read_text())
    cited = {f["source_url"] for f in dossier["findings"] if f["source_url"]}
    assert cited <= F.ALLOWED_URLS                         # only real URLs cited


def test_fabricated_citation_halts_the_pipeline(make_pipeline, client_brief):
    search = StaticSearchProvider(F.CANNED_SEARCH)
    pipeline = make_pipeline(
        {**F.M2_FIXTURES, "research": F.DOSSIER_FABRICATED},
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
        {**F.M2_FIXTURES, "creative": [F.CREATIVE_SHORT, F.CREATIVE_PASS],
         "critique": [F.CRITIQUE_PASS]})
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

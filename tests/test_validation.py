"""Validation harness: isolation, telemetry capture, report generation."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cinemaai.contracts.brief import ClientBrief
from cinemaai.core.config import Config
from cinemaai.validation.report import BriefResult, ValidationReport
from cinemaai.validation.runner import ValidationRunner
from tests import fixtures_m2 as F

LIVE_BRIEFS = Path("examples/live")


@pytest.fixture
def runner(tmp_path):
    def _make(overrides: dict | None = None, fixtures: dict | None = None):
        config = Config.load("config")
        for key, value in (overrides or {}).items():
            config = config.override(key, value)
        return ValidationRunner(config=config, output_dir=tmp_path / "val",
                                mock_fixtures=fixtures or F.M31_FIXTURES,
                                emit=lambda _: None)
    return _make


def test_live_briefs_are_valid_contracts():
    """The shipped briefs must parse — a broken brief wastes a live API run."""
    import yaml
    briefs = sorted(LIVE_BRIEFS.glob("*.yaml"))
    assert len(briefs) >= 5
    for path in briefs:
        brief = ClientBrief.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        assert brief.objective and brief.client_name
        assert brief.slug and "/" not in brief.slug and "&" not in brief.slug


def test_runner_executes_every_brief_and_reports(runner):
    report = runner().run(sorted(LIVE_BRIEFS.glob("*.yaml")))
    assert report.total == 5
    assert report.passed == 5
    assert report.overall_pass is True
    assert report.total_cost_gbp > 0


def test_a_failing_brief_does_not_stop_the_others(runner, tmp_path):
    """Isolation: one halt must not abort the validation pass."""
    bad = tmp_path / "bad.yaml"
    bad.write_text("project: Bad\n", encoding="utf-8")            # missing required fields
    briefs = [bad] + sorted(LIVE_BRIEFS.glob("*.yaml"))[:2]
    report = runner().run(briefs)
    assert report.total == 3
    assert report.passed == 2                    # the other two still ran
    assert report.overall_pass is False
    assert "invalid brief" in report.results[0].failure_reason


def test_halted_brief_still_captures_telemetry(runner):
    """A failure's trace is the most useful artifact in the report."""
    report = runner(
        overrides={"iteration_limits.critique_revisions": 0},
        fixtures={**F.M2_FIXTURES, "creative": [F.CREATIVE_FAIL],
                  "critique": [F.CRITIQUE_FAIL]},
    ).run(sorted(LIVE_BRIEFS.glob("*.yaml"))[:1])

    result = report.results[0]
    assert result.status == "halted"
    assert result.failure_reason
    assert result.cost_gbp > 0                   # spend recorded despite the halt
    assert result.agents                         # per-agent metrics captured
    assert Path(result.run_dir, "observability/execution_trace.json").exists()


def test_report_captures_every_required_field(runner):
    report = runner().run(sorted(LIVE_BRIEFS.glob("*.yaml"))[:2])
    result = report.results[0]

    assert result.run_id and result.duration_s >= 0
    assert result.tokens_in > 0 and result.tokens_out > 0
    assert result.cost_gbp > 0
    assert result.prompt_versions["creative"] == "v2.0"
    assert result.knowledge_versions["creative_standards"] == "v1.0"
    assert result.critique_recommendation
    assert len(result.critique_scores) == 9
    assert result.critique_mean is not None
    assert result.dossier_confidence is not None
    assert result.revisions_required == 0
    assert result.agents["creative"]["executions"] == 1


def test_artifacts_are_saved_for_every_brief(runner):
    report = runner().run(sorted(LIVE_BRIEFS.glob("*.yaml"))[:2])
    for result in report.results:
        artifacts = Path(result.run_dir) / "artifacts"
        for name in ("00_client_brief.json", "01a_research_plan.json",
                     "01_research_dossier.json", "02_marketing_strategy.json",
                     "03_creative_concept.json", "04_creative_critique.json",
                     "05_approved_concept.json"):
            assert (artifacts / name).exists(), name
        observability = Path(result.run_dir) / "observability"
        assert (observability / "execution_trace.json").exists()
        assert (observability / "execution_trace.md").exists()
        assert (observability / "agent_metrics.json").exists()
        assert (observability / "cost_ledger.json").exists()


def test_both_report_formats_are_written(runner, tmp_path):
    runner().run(sorted(LIVE_BRIEFS.glob("*.yaml"))[:1])
    output = tmp_path / "val"
    assert (output / "validation_report.json").exists()
    markdown = (output / "validation_report.md").read_text(encoding="utf-8")
    assert markdown.startswith("# CinemaAI — Live Validation Report")
    for heading in ("## Briefs", "## Critique behaviour", "## Agent performance",
                    "## Recommendations", "## Concepts produced"):
        assert heading in markdown
    parsed = json.loads((output / "validation_report.json").read_text(encoding="utf-8"))
    assert set(parsed) >= {"summary", "config", "cost", "critique",
                           "agent_performance", "recommendations", "results"}


def test_recommendations_detect_rubber_stamping():
    """The report must call out a critic that approves everything."""
    report = ValidationReport()
    for i in range(4):
        report.results.append(BriefResult(
            brief_file=f"{i}.yaml", project=f"p{i}", run_id=f"r{i}",
            status="completed", revisions_required=0,
            critique_recommendation="pass", critique_mean=9.2,
            critique_scores={"originality": 9, "clarity": 9}))
    notes = " ".join(report.recommendations())
    assert "RUBBER-STAMPING" in notes
    assert "implausibly high" in notes


def test_recommendations_detect_a_weak_creative_dimension():
    report = ValidationReport()
    for i in range(3):
        report.results.append(BriefResult(
            brief_file=f"{i}.yaml", project=f"p{i}", run_id=f"r{i}",
            status="completed", revisions_required=1,
            critique_recommendation="pass_with_notes", critique_mean=6.0,
            critique_scores={"originality": 3, "clarity": 8,
                             "memorability": 7}))
    notes = " ".join(report.recommendations())
    assert "originality" in notes
    assert "CREATIVE prompt problem" in notes


def test_recommendations_flag_invalid_json_and_failures():
    report = ValidationReport()
    report.results.append(BriefResult(
        brief_file="a.yaml", project="p", run_id="r", status="completed",
        agents={"creative": {"executions": 2, "failures": 1, "rejections": 0,
                             "total_retries": 3, "json_validation_rate": 0.5,
                             "total_cost_gbp": 0.1, "mean_duration_ms": 900,
                             "mean_confidence": 0.5}}))
    notes = " ".join(report.recommendations())
    assert "invalid JSON" in notes
    assert "FAILED" in notes

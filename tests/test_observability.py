"""Execution trace, prompt versioning, agent metrics."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from cinemaai.observability.metrics import MetricsCollector
from cinemaai.observability.prompts import PromptNotFoundError, PromptRegistry
from cinemaai.observability.trace import ExecutionTrace, StepStatus

PROMPT_ROOT = Path("src/cinemaai/agents/prompts")
REQUIRED_STEP_FIELDS = {
    "agent", "started_at", "ended_at", "duration_ms", "retry_count",
    "confidence", "tokens_in", "tokens_out", "cost_usd", "cost_gbp", "model",
    "prompt_version", "output_artifact", "status",
}


def test_trace_step_carries_every_mandated_field():
    trace = ExecutionTrace(run_id="r", project="p")
    started = time.perf_counter()
    step = trace.start_agent("strategy")
    step.model, step.prompt_version, step.confidence = "m", "v1.1", 0.8
    step.tokens_in, step.tokens_out, step.cost_gbp = 10, 20, 0.01
    step.output_artifact = "artifacts/02.json"
    ExecutionTrace.finish_agent(step, started_perf=started,
                                status=StepStatus.APPROVED)
    recorded = trace.to_dict()["agent_steps"][0]
    assert REQUIRED_STEP_FIELDS.issubset(recorded.keys())
    assert recorded["status"] == "approved"
    assert recorded["duration_ms"] > 0


def test_trace_serialises_to_json_and_markdown():
    trace = ExecutionTrace(run_id="r", project="p")
    step = trace.start_agent("research")
    step.model, step.prompt_version = "model-x", "v1.0"
    ExecutionTrace.finish_agent(step, started_perf=time.perf_counter(),
                                status=StepStatus.APPROVED)
    trace.record_search(agent="research", provider="static", query="q",
                        result_count=2, latency_ms=5.0, cache_hit=False,
                        source_urls=["https://example.com/a"], cost_usd=0.01)
    trace.close("completed")
    parsed = json.loads(trace.to_json())
    assert parsed["totals"]["search_steps"] == 1
    markdown = trace.to_markdown()
    assert "## Agent Steps" in markdown and "## Search Steps" in markdown
    assert "https://example.com/a" in markdown


def test_prompt_registry_resolves_highest_version_by_default():
    registry = PromptRegistry(PROMPT_ROOT)
    assert registry.available_versions("strategy") == ["v1.0", "v1.1", "v2.0"]
    assert registry.resolve_version("strategy") == "v2.0"


def test_prompt_registry_honours_a_pin():
    registry = PromptRegistry(PROMPT_ROOT, pinned={"strategy": "v1.0"})
    loaded = registry.load("strategy")
    assert loaded.version == "v1.0"
    assert loaded.content_hash


def test_pinning_a_missing_version_fails_loudly():
    registry = PromptRegistry(PROMPT_ROOT, pinned={"strategy": "v9.9"})
    with pytest.raises(PromptNotFoundError, match="v9.9"):
        registry.resolve_version("strategy")


def test_prompt_hash_changes_when_content_changes(tmp_path):
    directory = tmp_path / "agentx"
    directory.mkdir()
    (directory / "v1.0.md").write_text("original", encoding="utf-8")
    registry = PromptRegistry(tmp_path)
    first = registry.load("agentx").content_hash
    (directory / "v1.0.md").write_text("edited", encoding="utf-8")
    assert registry.load("agentx").content_hash != first


def test_metrics_projected_from_trace():
    trace = ExecutionTrace(run_id="r", project="p")
    for status, confidence in ((StepStatus.REJECTED, 0.4),
                               (StepStatus.APPROVED, 0.9)):
        step = trace.start_agent("creative")
        step.retry_count, step.confidence, step.json_valid = 1, confidence, True
        step.tokens_in, step.tokens_out, step.cost_gbp = 100, 200, 0.05
        ExecutionTrace.finish_agent(step, started_perf=time.perf_counter(),
                                    status=status)
    metrics = MetricsCollector.collect(trace)["creative"]
    assert metrics.executions == 2
    assert metrics.successes == 1 and metrics.rejections == 1
    assert metrics.total_retries == 2
    assert metrics.mean_confidence == pytest.approx(0.65)
    assert metrics.json_validation_rate == 1.0
    assert metrics.success_rate == 0.5
    assert metrics.total_cost_gbp == pytest.approx(0.10)

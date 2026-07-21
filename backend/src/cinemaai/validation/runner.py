"""Validation runner — executes N real briefs through the full pipeline.

Every brief runs in isolation: one brief failing must not prevent the rest from
running, because a validation pass that stops at the first halt tells you far
less than one that completes and shows you the pattern.

All artifacts, traces, prompt versions, token counts, latencies, retries,
confidences, costs and critique decisions are preserved on disk under the
validation run directory, and summarised in the report.
"""
from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Callable

import yaml

from ..agents.base import AgentExecutionError
from ..contracts.brief import ClientBrief
from ..core.config import Config
from ..core.console import configure_stdio
from ..core.costs import BudgetExceeded
from ..observability.metrics import MetricsCollector
from ..orchestrator.pipeline_m2 import M2Pipeline, PipelineHalt
from ..providers.factory import build_providers
from ..providers.search import CachingSearchProvider
from .report import BriefResult, ValidationReport


class ValidationRunner:
    """Runs a set of client briefs and produces the validation report."""

    def __init__(self, *, config: Config, output_dir: Path,
                 mock_fixtures: dict | None = None,
                 emit: Callable[[str], None] = print) -> None:
        # Safe even when driven as a library rather than through the CLI: the
        # default emitter prints characters a legacy console cannot encode.
        if emit is print:
            configure_stdio()
        self._config = config
        self._output_dir = Path(output_dir)
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._fixtures = mock_fixtures
        self._emit = emit

    def run(self, brief_paths: list[Path]) -> ValidationReport:
        report = ValidationReport(config={
            "reasoning_provider": self._config.get("providers.reasoning"),
            "search_provider": self._config.get("search.provider"),
            "models": self._config.get("models.agent_tiers"),
            "temperatures": self._config.get("models.temperature"),
            "thresholds": self._config.thresholds,
            "iteration_limits": self._config.iteration_limits,
            "research_max_rounds": self._config.get("research.max_rounds"),
        })

        for index, path in enumerate(brief_paths, 1):
            self._emit(f"\n[{index}/{len(brief_paths)}] {path.name}")
            report.results.append(self._run_one(path))

        report.ended_at = time.strftime("%Y-%m-%dT%H:%M:%S")
        # newline="" writes exactly the bytes given. Python's text mode
        # otherwise rewrites every LF as CRLF on Windows, so the same run
        # produced byte-different reports on Windows and Linux, breaking
        # checksums, diffs, and a round-trip assertion in test_encoding.
        (self._output_dir / "validation_report.json").write_text(report.to_json(), encoding="utf-8", newline="")
        (self._output_dir / "validation_report.md").write_text(report.to_markdown(), encoding="utf-8", newline="")
        return report

    # ------------------------------------------------------------------ one
    def _run_one(self, path: Path) -> BriefResult:
        try:
            brief = ClientBrief.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except Exception as exc:                              # noqa: BLE001
            return BriefResult(brief_file=path.name, project=path.stem,
                               run_id="—", status="error",
                               failure_reason=f"invalid brief: {exc}")

        run_id = f"{brief.slug}-{int(time.time())}"
        run_dir = self._output_dir / "runs" / run_id
        result = BriefResult(brief_file=path.name, project=brief.project,
                             run_id=run_id, status="error",
                             run_dir=str(run_dir))

        providers = build_providers(self._config, run_dir=run_dir,
                                    mock_fixtures=self._fixtures)
        pipeline = M2Pipeline(config=self._config, providers=providers,
                              run_id=run_id,
                              on_event=lambda stage, event, detail="":
                                  self._emit(f"    {stage}: {event}"
                                             + (f" — {detail}" if detail else "")))
        started = time.perf_counter()
        try:
            outcome = pipeline.run(brief)
            result.status = "completed"
            self._record_success(result, outcome)
        except (PipelineHalt, AgentExecutionError, BudgetExceeded) as halt:
            result.status = "halted"
            result.failure_reason = str(halt)
            self._emit(f"    HALTED: {str(halt).splitlines()[0][:110]}")
        except Exception as exc:                              # noqa: BLE001
            result.status = "error"
            result.failure_reason = f"{type(exc).__name__}: {exc}"
            (run_dir).mkdir(parents=True, exist_ok=True)
            (run_dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8",
                                         newline="")
            self._emit(f"    ERROR: {exc}")

        result.duration_s = round(time.perf_counter() - started, 1)
        self._record_telemetry(result, pipeline, providers, run_dir)
        self._emit(f"    {result.status} · £{result.cost_gbp:.4f} · "
                   f"{result.duration_s}s")
        return result

    # ------------------------------------------------------------ recording
    @staticmethod
    def _record_success(result: BriefResult, outcome) -> None:
        approved = outcome.approved_concept
        critique = approved.critique
        result.positioning = approved.positioning
        result.concept = approved.concept.concept_one_line
        result.revisions_required = approved.revisions_required
        result.dossier_confidence = approved.dossier_confidence
        result.prompt_versions = dict(approved.prompt_versions)
        result.critique_recommendation = critique.recommendation.value
        result.critique_scores = critique.scores.model_dump()
        result.critique_mean = critique.scores.mean
        result.critique_findings = [f.model_dump() for f in critique.findings]

    def _record_telemetry(self, result: BriefResult, pipeline: M2Pipeline,
                          providers, run_dir: Path) -> None:
        """Telemetry is recorded even for halted runs — a failure's trace is the
        most useful artifact in the whole report."""
        trace_path = run_dir / "observability" / "execution_trace.json"
        if not trace_path.exists():
            return
        trace = json.loads(trace_path.read_text(encoding="utf-8"))
        totals = trace.get("totals", {})
        result.cost_gbp = totals.get("cost_gbp", 0.0)
        result.tokens_in = sum(s["tokens_in"] for s in trace["agent_steps"])
        result.tokens_out = sum(s["tokens_out"] for s in trace["agent_steps"])
        result.search_queries = len(trace.get("search_steps", []))
        result.search_cache_hits = totals.get("cache_hits", 0)
        result.search_enabled = result.search_queries > 0
        result.knowledge_versions = {
            doc: meta["version"] for doc, meta
            in trace.get("config_snapshot", {}).get("knowledge", {}).items()}

        metrics_path = run_dir / "observability" / "agent_metrics.json"
        if metrics_path.exists():
            result.agents = json.loads(metrics_path.read_text(encoding="utf-8"))

        dossier_path = run_dir / "artifacts" / "01_research_dossier.json"
        if dossier_path.exists():
            dossier = json.loads(dossier_path.read_text(encoding="utf-8"))
            result.open_questions = len(dossier.get("open_questions", []))
            if result.dossier_confidence is None:
                result.dossier_confidence = dossier.get("confidence")

        assess_path = run_dir / "artifacts" / "01b_research_assessment.json"
        if assess_path.exists():
            assessment = json.loads(assess_path.read_text(encoding="utf-8"))
            result.credible_sources = sum(
                1 for s in assessment.get("sources", [])
                if s.get("useful") and s.get("credibility") in
                ("primary", "reputable"))

        search = getattr(providers, "search", None)
        if isinstance(search, CachingSearchProvider):
            (run_dir / "observability").mkdir(parents=True, exist_ok=True)
            (run_dir / "observability" / "cache_stats.json").write_text(
                json.dumps(search.stats.to_dict(), indent=2),
                encoding="utf-8", newline="")

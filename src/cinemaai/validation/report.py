"""Validation report — JSON + human-readable Markdown.

Produced by `cinemaai validate`. Everything the operator needs to judge whether
the reasoning pipeline works, and everything the engineer needs to tune prompts
against evidence rather than intuition.
"""
from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class BriefResult:
    """Outcome of one brief through the full pipeline."""
    brief_file: str
    project: str
    run_id: str
    status: str                       # completed | halted | error
    run_dir: str = ""
    duration_s: float = 0.0
    cost_gbp: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    failure_reason: str = ""

    # pipeline outcomes
    dossier_confidence: float | None = None
    search_enabled: bool = False
    search_queries: int = 0
    search_cache_hits: int = 0
    credible_sources: int = 0
    open_questions: int = 0
    positioning: str = ""
    concept: str = ""
    revisions_required: int = 0
    critique_recommendation: str = ""
    critique_scores: dict[str, int] = field(default_factory=dict)
    critique_mean: float | None = None
    critique_findings: list[dict] = field(default_factory=list)
    prompt_versions: dict[str, str] = field(default_factory=dict)
    knowledge_versions: dict[str, str] = field(default_factory=dict)

    # per-agent telemetry
    agents: dict[str, dict] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.status == "completed"


@dataclass
class ValidationReport:
    """Aggregate across all briefs."""
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(
            timespec="seconds"))
    ended_at: str = ""
    config: dict[str, Any] = field(default_factory=dict)
    results: list[BriefResult] = field(default_factory=list)

    # ------------------------------------------------------------- aggregates
    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.passed)

    @property
    def overall_pass(self) -> bool:
        return self.total > 0 and self.passed == self.total

    @property
    def total_cost_gbp(self) -> float:
        return round(sum(r.cost_gbp for r in self.results), 4)

    def _completed(self) -> list[BriefResult]:
        return [r for r in self.results if r.passed]

    def agent_performance(self) -> dict[str, dict]:
        """Per-agent aggregates across every brief."""
        agents: dict[str, dict] = {}
        for result in self.results:
            for name, metrics in result.agents.items():
                bucket = agents.setdefault(name, {
                    "executions": 0, "rejections": 0, "failures": 0,
                    "retries": 0, "json_invalid": 0,
                    "cost_gbp": 0.0, "durations_ms": [], "confidences": []})
                bucket["executions"] += metrics.get("executions", 0)
                bucket["rejections"] += metrics.get("rejections", 0)
                bucket["failures"] += metrics.get("failures", 0)
                bucket["retries"] += metrics.get("total_retries", 0)
                executions = metrics.get("executions", 0)
                valid = metrics.get("json_validation_rate", 1.0) * executions
                bucket["json_invalid"] += round(executions - valid)
                bucket["cost_gbp"] = round(
                    bucket["cost_gbp"] + metrics.get("total_cost_gbp", 0.0), 6)
                if metrics.get("mean_duration_ms"):
                    bucket["durations_ms"].append(metrics["mean_duration_ms"])
                if metrics.get("mean_confidence") is not None:
                    bucket["confidences"].append(metrics["mean_confidence"])

        for bucket in agents.values():
            durations = bucket.pop("durations_ms")
            confidences = bucket.pop("confidences")
            bucket["mean_latency_ms"] = (round(statistics.mean(durations), 1)
                                         if durations else 0.0)
            bucket["mean_confidence"] = (round(statistics.mean(confidences), 3)
                                         if confidences else None)
            bucket["retry_rate"] = (round(bucket["retries"] / bucket["executions"], 3)
                                    if bucket["executions"] else 0.0)
        return agents

    def critique_summary(self) -> dict:
        """Is the critic actually adversarial, or is it rubber-stamping?"""
        completed = self._completed()
        if not completed:
            return {}
        means = [r.critique_mean for r in completed if r.critique_mean is not None]
        revisions = [r.revisions_required for r in completed]
        first_pass = sum(1 for r in revisions if r == 0)
        dimensions: dict[str, list[int]] = {}
        for result in completed:
            for dimension, score in result.critique_scores.items():
                dimensions.setdefault(dimension, []).append(score)
        return {
            "mean_score": round(statistics.mean(means), 2) if means else None,
            "first_pass_approval_rate": round(first_pass / len(revisions), 3),
            "mean_revisions": round(statistics.mean(revisions), 2),
            "recommendations": {
                verdict: sum(1 for r in completed
                             if r.critique_recommendation == verdict)
                for verdict in ("pass", "pass_with_notes", "fail")},
            "dimension_means": {
                name: round(statistics.mean(scores), 2)
                for name, scores in sorted(dimensions.items())},
        }

    def research_summary(self) -> dict:
        completed = self._completed()
        if not completed:
            return {}
        confidences = [r.dossier_confidence for r in completed
                       if r.dossier_confidence is not None]
        return {
            "mean_dossier_confidence": (round(statistics.mean(confidences), 3)
                                        if confidences else None),
            "search_enabled_runs": sum(1 for r in completed if r.search_enabled),
            "total_search_queries": sum(r.search_queries for r in completed),
            "total_cache_hits": sum(r.search_cache_hits for r in completed),
            "mean_credible_sources": round(
                statistics.mean([r.credible_sources for r in completed]), 2),
            "mean_open_questions": round(
                statistics.mean([r.open_questions for r in completed]), 2),
        }

    def cost_breakdown(self) -> dict:
        agents = self.agent_performance()
        by_agent = {name: bucket["cost_gbp"] for name, bucket in agents.items()}
        completed = self._completed()
        return {
            "total_gbp": self.total_cost_gbp,
            "mean_per_brief_gbp": (round(self.total_cost_gbp / self.total, 4)
                                   if self.total else 0.0),
            "by_agent_gbp": dict(sorted(by_agent.items(),
                                        key=lambda kv: -kv[1])),
            "mean_latency_s": (round(statistics.mean(
                [r.duration_s for r in completed]), 1) if completed else 0.0),
            "total_tokens": sum(r.tokens_in + r.tokens_out
                                for r in self.results),
        }

    def recommendations(self) -> list[str]:
        """Concrete, evidence-derived prompt-tuning guidance.

        Thresholds here are heuristics for drawing attention, not verdicts.
        A human reads the artifacts; this just says where to look first.
        """
        notes: list[str] = []
        critique = self.critique_summary()
        research = self.research_summary()
        agents = self.agent_performance()

        if critique:
            approval = critique["first_pass_approval_rate"]
            if approval >= 0.9:
                notes.append(
                    f"CRITIQUE MAY BE RUBBER-STAMPING: {approval:.0%} of concepts "
                    "passed on the first attempt. Read the findings — if they are "
                    "thin or cosmetic-only, sharpen critique/vX.Y.md, raise "
                    "thresholds.critique_min_mean_score, or lower its temperature.")
            elif approval <= 0.1:
                notes.append(
                    f"CRITIQUE MAY BE OVER-REJECTING: only {approval:.0%} passed "
                    "first time. Check whether findings are substantive or the "
                    "critic is performing rigour. Consider whether the creative "
                    "prompt lacks the context the critic demands.")
            mean = critique.get("mean_score")
            if mean is not None and mean >= 8.5:
                notes.append(
                    f"Critique mean score is {mean}/10 — implausibly high. The "
                    "scorecard rubric says 5 = competent and 9-10 should be rare. "
                    "The critic is likely inflating; restate the anchors.")
            weakest = sorted(critique.get("dimension_means", {}).items(),
                             key=lambda kv: kv[1])[:2]
            for dimension, score in weakest:
                if score < 6.0:
                    notes.append(
                        f"Weakest creative dimension: '{dimension}' at {score}/10 "
                        f"across briefs. This is a CREATIVE prompt problem, not a "
                        f"critique one — address it in creative/vX.Y.md.")

        if research:
            confidence = research.get("mean_dossier_confidence")
            if confidence is not None and confidence < 0.5 and \
                    research["search_enabled_runs"] < self.total:
                notes.append(
                    f"Mean dossier confidence is {confidence:.2f} with search "
                    "disabled on some runs. Enable a SearchProvider before "
                    "judging research quality — you are currently measuring "
                    "model recall, not research.")
            if research["search_enabled_runs"] and \
                    research["mean_credible_sources"] < 2:
                notes.append(
                    f"Only {research['mean_credible_sources']} credible sources "
                    "per brief on average. Either the search provider is weak for "
                    "this domain or the planner's queries are poorly targeted — "
                    "inspect 01a_research_plan.json.")

        for name, bucket in agents.items():
            if bucket["json_invalid"]:
                notes.append(
                    f"'{name}' returned invalid JSON {bucket['json_invalid']} "
                    f"time(s) (retry rate {bucket['retry_rate']}). Tighten the "
                    f"output instruction in {name}/vX.Y.md or lower its temperature.")
            if bucket["failures"]:
                notes.append(
                    f"'{name}' FAILED {bucket['failures']} time(s) — it could not "
                    "produce a valid output within its retry budget. This is the "
                    "highest-priority prompt fix.")

        failures = [r for r in self.results if not r.passed]
        for result in failures:
            notes.append(
                f"HALT — {result.project}: {result.failure_reason[:160]}")

        if not notes:
            notes.append(
                "No automated concerns. Read the concepts themselves: the metrics "
                "cannot tell you whether the advertising is any good.")
        return notes

    # ---------------------------------------------------------------- output
    def to_dict(self) -> dict:
        return {
            "summary": {
                "overall_pass": self.overall_pass,
                "briefs_run": self.total,
                "briefs_passed": self.passed,
                "briefs_failed": self.total - self.passed,
                "started_at": self.started_at,
                "ended_at": self.ended_at,
            },
            "config": self.config,
            "cost": self.cost_breakdown(),
            "research": self.research_summary(),
            "critique": self.critique_summary(),
            "agent_performance": self.agent_performance(),
            "recommendations": self.recommendations(),
            "results": [asdict(r) for r in self.results],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_markdown(self) -> str:
        data = self.to_dict()
        verdict = "PASS" if self.overall_pass else "FAIL"
        lines = [
            "# CinemaAI — Live Validation Report", "",
            f"**Overall: {verdict}** — {self.passed}/{self.total} briefs completed",
            "", f"- Started: {self.started_at}",
            f"- Ended: {self.ended_at}",
            f"- Reasoning provider: `{self.config.get('reasoning_provider')}`",
            f"- Search provider: `{self.config.get('search_provider')}`",
            f"- Total cost: **£{self.total_cost_gbp:.4f}** "
            f"(mean £{data['cost']['mean_per_brief_gbp']:.4f}/brief)",
            f"- Mean latency: {data['cost']['mean_latency_s']}s/brief",
            f"- Total tokens: {data['cost']['total_tokens']:,}", "",
            "## Briefs", "",
            "| Brief | Status | Revisions | Critique | Mean score | "
            "Dossier conf. | Cost £ | Time |",
            "|-------|--------|-----------|----------|------------|"
            "---------------|--------|------|",
        ]
        for result in self.results:
            mark = "PASS" if result.passed else "HALT"
            mean = (f"{result.critique_mean:.1f}"
                    if result.critique_mean is not None else "—")
            confidence = (f"{result.dossier_confidence:.2f}"
                          if result.dossier_confidence is not None else "—")
            lines.append(
                f"| {result.project} | {mark} | {result.revisions_required} | "
                f"{result.critique_recommendation or '—'} | {mean} | "
                f"{confidence} | {result.cost_gbp:.4f} | {result.duration_s:.0f}s |")

        critique = data["critique"]
        if critique:
            lines += ["", "## Critique behaviour", "",
                      f"- First-pass approval rate: "
                      f"**{critique['first_pass_approval_rate']:.0%}**",
                      f"- Mean revisions per brief: {critique['mean_revisions']}",
                      f"- Mean score: {critique['mean_score']}/10",
                      f"- Verdicts: {critique['recommendations']}", "",
                      "### Score by dimension", "",
                      "| Dimension | Mean |", "|-----------|------|"]
            for dimension, score in sorted(critique["dimension_means"].items(),
                                           key=lambda kv: kv[1]):
                lines.append(f"| {dimension} | {score} |")

        research = data["research"]
        if research:
            lines += ["", "## Research", "",
                      f"- Mean dossier confidence: "
                      f"{research['mean_dossier_confidence']}",
                      f"- Runs with search enabled: "
                      f"{research['search_enabled_runs']}/{self.total}",
                      f"- Search queries: {research['total_search_queries']} "
                      f"(cache hits: {research['total_cache_hits']})",
                      f"- Mean credible sources/brief: "
                      f"{research['mean_credible_sources']}",
                      f"- Mean open questions/brief: "
                      f"{research['mean_open_questions']}"]

        lines += ["", "## Agent performance", "",
                  "| Agent | Runs | Rejected | Failed | Retries | Invalid JSON | "
                  "Mean conf. | Mean latency | Cost £ |",
                  "|-------|------|----------|--------|---------|--------------|"
                  "------------|--------------|--------|"]
        for name, bucket in data["agent_performance"].items():
            confidence = (f"{bucket['mean_confidence']:.2f}"
                          if bucket["mean_confidence"] is not None else "—")
            lines.append(
                f"| {name} | {bucket['executions']} | {bucket['rejections']} | "
                f"{bucket['failures']} | {bucket['retries']} | "
                f"{bucket['json_invalid']} | {confidence} | "
                f"{bucket['mean_latency_ms']:.0f}ms | {bucket['cost_gbp']:.4f} |")

        lines += ["", "## Prompt versions in use", ""]
        versions: dict[str, str] = {}
        for result in self.results:
            versions.update(result.prompt_versions)
        for agent, version in sorted(versions.items()):
            lines.append(f"- `{agent}` → **{version}**")
        knowledge: dict[str, str] = {}
        for result in self.results:
            knowledge.update(result.knowledge_versions)
        if knowledge:
            lines += ["", "## Knowledge versions in use", ""]
            for doc, version in sorted(knowledge.items()):
                lines.append(f"- `{doc}` → **{version}**")

        lines += ["", "## Recommendations", ""]
        for note in data["recommendations"]:
            lines.append(f"- {note}")

        failures = [r for r in self.results if not r.passed]
        if failures:
            lines += ["", "## Failure detail", ""]
            for result in failures:
                lines += [f"### {result.project}", "",
                          f"```\n{result.failure_reason}\n```",
                          f"Artifacts: `{result.run_dir}`", ""]

        lines += ["", "## Concepts produced", ""]
        for result in self._completed():
            lines += [f"### {result.project}", "",
                      f"**Positioning:** {result.positioning}", "",
                      f"**Concept:** {result.concept}", "",
                      f"*Critique: {result.critique_recommendation} · "
                      f"mean {result.critique_mean}/10*", ""]
            if result.critique_findings:
                lines.append("**Findings:**")
                for finding in result.critique_findings[:5]:
                    lines.append(
                        f"- *{finding.get('severity')}* — "
                        f"{finding.get('criterion')}: {finding.get('specific')}")
                lines.append("")

        lines += ["---", "",
                  "**Read the concepts.** These metrics tell you whether the "
                  "machine ran; only you can tell whether the advertising is "
                  "any good. Send this report back for prompt tuning."]
        return "\n".join(lines)

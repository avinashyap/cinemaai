"""Execution trace — the audit record of a workflow run.

Every step records the full field set mandated by the engineering brief:
agent, start, end, duration, retries, confidence, tokens, cost, model,
prompt version, output artifact, approval status. Search operations record
their own step type with provider/query/results/latency/cost/urls/cache.

The trace is persisted through the StorageProvider (JSON) and rendered to
Markdown for human viewing.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class StepStatus(str, Enum):
    APPROVED = "approved"       # passed its gate
    REJECTED = "rejected"       # failed its gate (revision follows)
    FAILED = "failed"           # errored / unrecoverable
    PENDING = "pending"         # in flight


@dataclass
class SearchStep:
    """Requirement 8 — every search operation recorded."""
    step_id: str
    agent: str
    provider: str
    query: str
    result_count: int
    latency_ms: float
    cache_hit: bool
    source_urls: list[str] = field(default_factory=list)
    cost_usd: float | None = None
    started_at: str = field(default_factory=_now_iso)


@dataclass
class AgentStep:
    """One agent execution (including all internal retries)."""
    step_id: str
    agent: str
    started_at: str
    ended_at: str = ""
    duration_ms: float = 0.0
    retry_count: int = 0
    confidence: float | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    cost_gbp: float = 0.0
    model: str = ""
    temperature: float | None = None
    prompt_id: str = ""            # e.g. "strategy"
    prompt_version: str = ""       # e.g. "v1.0"
    prompt_hash: str = ""          # content hash — detects edited prompt files
    output_artifact: str = ""      # storage locator
    status: StepStatus = StepStatus.PENDING
    json_valid: bool = False
    truncated: bool = False   # output hit the token ceiling and was salvaged
    human_approved: bool | None = None
    error: str = ""
    notes: str = ""


@dataclass
class ExecutionTrace:
    """Complete trace of one pipeline run."""
    run_id: str
    project: str
    started_at: str = field(default_factory=_now_iso)
    ended_at: str = ""
    status: str = "running"        # running | completed | halted | failed
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    agent_steps: list[AgentStep] = field(default_factory=list)
    search_steps: list[SearchStep] = field(default_factory=list)

    # ------------------------------------------------------------ mutation
    def start_agent(self, agent: str) -> AgentStep:
        step = AgentStep(step_id=f"step-{uuid.uuid4().hex[:8]}", agent=agent,
                         started_at=_now_iso())
        self.agent_steps.append(step)
        return step

    @staticmethod
    def finish_agent(step: AgentStep, *, started_perf: float,
                     status: StepStatus) -> AgentStep:
        step.ended_at = _now_iso()
        step.duration_ms = (time.perf_counter() - started_perf) * 1000
        step.status = status
        return step

    def record_search(self, *, agent: str, provider: str, query: str,
                      result_count: int, latency_ms: float, cache_hit: bool,
                      source_urls: list[str], cost_usd: float | None) -> SearchStep:
        step = SearchStep(step_id=f"search-{uuid.uuid4().hex[:8]}", agent=agent,
                          provider=provider, query=query,
                          result_count=result_count, latency_ms=latency_ms,
                          cache_hit=cache_hit, source_urls=source_urls,
                          cost_usd=cost_usd)
        self.search_steps.append(step)
        return step

    def close(self, status: str) -> None:
        self.ended_at = _now_iso()
        self.status = status

    # ------------------------------------------------------------- queries
    @property
    def total_cost_gbp(self) -> float:
        return round(sum(s.cost_gbp for s in self.agent_steps), 6)

    @property
    def total_tokens(self) -> int:
        return sum(s.tokens_in + s.tokens_out for s in self.agent_steps)

    def steps_for(self, agent: str) -> list[AgentStep]:
        return [s for s in self.agent_steps if s.agent == agent]

    # -------------------------------------------------------------- output
    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "project": self.project,
            "started_at": self.started_at, "ended_at": self.ended_at,
            "status": self.status,
            "totals": {"cost_gbp": self.total_cost_gbp,
                       "tokens": self.total_tokens,
                       "agent_steps": len(self.agent_steps),
                       "search_steps": len(self.search_steps),
                       "cache_hits": sum(1 for s in self.search_steps if s.cache_hit)},
            "config_snapshot": self.config_snapshot,
            "agent_steps": [asdict(s) | {"status": s.status.value}
                            for s in self.agent_steps],
            "search_steps": [asdict(s) for s in self.search_steps],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_markdown(self) -> str:
        """Human-viewable trace (Requirement 2: 'persisted and viewable')."""
        lines = [f"# Execution Trace — {self.project}", "",
                 f"- **Run ID:** `{self.run_id}`",
                 f"- **Status:** {self.status}",
                 f"- **Started:** {self.started_at}",
                 f"- **Ended:** {self.ended_at or '—'}",
                 f"- **Total cost:** £{self.total_cost_gbp:.4f}",
                 f"- **Total tokens:** {self.total_tokens:,}", "",
                 "## Agent Steps", "",
                 "| # | Agent | Status | Model | Prompt | Retries | Conf | "
                 "Tokens (in/out) | Cost £ | Duration | Artifact |",
                 "|---|-------|--------|-------|--------|---------|------|"
                 "-----------------|--------|----------|----------|"]
        for i, s in enumerate(self.agent_steps, 1):
            conf = f"{s.confidence:.2f}" if s.confidence is not None else "—"
            lines.append(
                f"| {i} | {s.agent} | {s.status.value} | {s.model} | "
                f"{s.prompt_id}@{s.prompt_version} | {s.retry_count} | {conf} | "
                f"{s.tokens_in}/{s.tokens_out} | {s.cost_gbp:.4f} | "
                f"{s.duration_ms:.0f}ms | {s.output_artifact or '—'} |")
        if self.search_steps:
            lines += ["", "## Search Steps", "",
                      "| Agent | Provider | Query | Results | Cache | Latency | Cost |",
                      "|-------|----------|-------|---------|-------|---------|------|"]
            for s in self.search_steps:
                cost = f"${s.cost_usd:.4f}" if s.cost_usd is not None else "—"
                lines.append(
                    f"| {s.agent} | {s.provider} | {s.query[:48]} | "
                    f"{s.result_count} | {'HIT' if s.cache_hit else 'miss'} | "
                    f"{s.latency_ms:.0f}ms | {cost} |")
            lines += ["", "### Source URLs", ""]
            for s in self.search_steps:
                for url in s.source_urls:
                    lines.append(f"- {url}")
        return "\n".join(lines)

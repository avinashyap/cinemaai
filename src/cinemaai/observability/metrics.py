"""Agent metrics (Requirement 4) — derived from the execution trace.

Kept as a projection over the trace rather than a parallel store: one source
of truth, no drift. Powers later analytics/optimisation.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from .trace import ExecutionTrace, StepStatus


@dataclass
class AgentMetrics:
    agent: str
    executions: int = 0
    successes: int = 0
    failures: int = 0
    rejections: int = 0
    total_retries: int = 0
    json_valid_count: int = 0
    human_approved_count: int = 0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_cost_gbp: float = 0.0
    total_duration_ms: float = 0.0
    confidences: list[float] = field(default_factory=list)

    @property
    def mean_confidence(self) -> float | None:
        return (round(sum(self.confidences) / len(self.confidences), 3)
                if self.confidences else None)

    @property
    def mean_duration_ms(self) -> float:
        return round(self.total_duration_ms / self.executions, 1) if self.executions else 0.0

    @property
    def success_rate(self) -> float:
        return round(self.successes / self.executions, 3) if self.executions else 0.0

    @property
    def json_validation_rate(self) -> float:
        return round(self.json_valid_count / self.executions, 3) if self.executions else 0.0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("confidences")
        data |= {"mean_confidence": self.mean_confidence,
                 "mean_duration_ms": self.mean_duration_ms,
                 "success_rate": self.success_rate,
                 "json_validation_rate": self.json_validation_rate}
        return data


class MetricsCollector:
    """Projects an ExecutionTrace into per-agent metrics."""

    @staticmethod
    def collect(trace: ExecutionTrace) -> dict[str, AgentMetrics]:
        metrics: dict[str, AgentMetrics] = {}
        for step in trace.agent_steps:
            m = metrics.setdefault(step.agent, AgentMetrics(agent=step.agent))
            m.executions += 1
            m.total_retries += step.retry_count
            m.total_tokens_in += step.tokens_in
            m.total_tokens_out += step.tokens_out
            m.total_cost_gbp = round(m.total_cost_gbp + step.cost_gbp, 6)
            m.total_duration_ms += step.duration_ms
            if step.json_valid:
                m.json_valid_count += 1
            if step.confidence is not None:
                m.confidences.append(step.confidence)
            if step.human_approved:
                m.human_approved_count += 1
            if step.status is StepStatus.APPROVED:
                m.successes += 1
            elif step.status is StepStatus.REJECTED:
                m.rejections += 1
            elif step.status is StepStatus.FAILED:
                m.failures += 1
        return metrics

    @staticmethod
    def to_json(metrics: dict[str, AgentMetrics]) -> str:
        return json.dumps({name: m.to_dict() for name, m in metrics.items()},
                          indent=2)

"""AdaptiveResearch — the plan → search → assess → (re-search) → synthesise loop.

Replaces the M2 template search plan (Improvement 3). The Research Agent now
composes its own strategy, judges source credibility, and decides when it has
gathered enough evidence.

Bounded by `research.max_rounds` so adaptivity cannot spin: an agent that keeps
declaring itself unsatisfied is stopped and must write the dossier with what it
has, carrying its remaining gaps forward as open questions.

Single responsibility: orchestrating the research loop. Search policy lives in
ResearchService; synthesis lives in the ResearchAgent.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..contracts.brief import ClientBrief
from ..contracts.envelope import Brief, Constraints, ProjectRef
from ..contracts.research_plan import (PlannedQuery, ResearchAssessment,
                                       ResearchPlan)
from ..core.config import Config
from ..observability.trace import AgentStep, StepStatus
from .research_service import EvidencePack, ResearchService
from .roster import ResearchAssessorAgent, ResearchPlannerAgent


@dataclass
class ResearchOutcome:
    """Everything the synthesis call needs, plus the audit trail of getting it."""
    plan: ResearchPlan
    evidence: EvidencePack
    assessments: list[ResearchAssessment] = field(default_factory=list)
    rounds: int = 0
    stopped_because: str = ""
    steps: list[AgentStep] = field(default_factory=list)

    @property
    def credible_urls(self) -> set[str]:
        """Sources the agent itself judged primary or reputable."""
        urls: set[str] = set()
        for assessment in self.assessments:
            urls |= assessment.credible_urls
        return urls

    @property
    def open_gaps(self) -> list[str]:
        if not self.assessments:
            return [gap.gap for gap in self.plan.gaps]
        return [gap.gap for gap in self.assessments[-1].remaining_gaps]


class AdaptiveResearch:
    """Runs the adaptive research loop for one project."""

    def __init__(self, *, config: Config, planner: ResearchPlannerAgent,
                 assessor: ResearchAssessorAgent,
                 service: ResearchService) -> None:
        self._config = config
        self._planner = planner
        self._assessor = assessor
        self._service = service
        self._max_rounds = int(config.get("research.max_rounds", 2))
        self._max_queries = int(
            config.get("search.limits.max_queries", 6))

    def run(self, client_brief: ClientBrief,
            project: ProjectRef) -> ResearchOutcome:
        plan, plan_step = self._plan(client_brief, project)
        outcome = ResearchOutcome(plan=plan,
                                  evidence=EvidencePack(
                                      enabled=self._service.enabled,
                                      provider="none"),
                                  steps=[plan_step])

        if not self._service.enabled:
            outcome.stopped_because = (
                "external search disabled — reasoning from brief, documents, "
                "user sources and internal knowledge only")
            return outcome

        queries = [q.query for q in _prioritised(plan.queries)][:self._max_queries]
        all_results = []
        seen_queries: set[str] = set()

        for round_index in range(self._max_rounds):
            fresh = [q for q in queries if q not in seen_queries]
            if not fresh:
                outcome.stopped_because = "no new queries to run"
                break

            pack = self._service.gather(fresh)
            seen_queries |= set(fresh)
            all_results.extend(pack.results)
            outcome.rounds = round_index + 1
            outcome.evidence = EvidencePack(
                enabled=True, provider=pack.provider, results=all_results,
                budget_note=pack.budget_note)

            assessment, assess_step = self._assess(
                client_brief, project, plan, outcome.evidence)
            outcome.assessments.append(assessment)
            outcome.steps.append(assess_step)

            if assessment.sufficient:
                outcome.stopped_because = "agent judged evidence sufficient"
                break
            if not self._service.budget.can_query():
                outcome.stopped_because = (
                    f"search budget exhausted: {self._service.budget.exhausted_reason}")
                break
            if round_index == self._max_rounds - 1:
                outcome.stopped_because = (
                    f"max_rounds ({self._max_rounds}) reached with gaps remaining")
                break

            queries = [q.query for q in _prioritised(assessment.follow_up_queries)]

        return outcome

    # ------------------------------------------------------------- internals
    def _plan(self, client_brief: ClientBrief,
              project: ProjectRef) -> tuple[ResearchPlan, AgentStep]:
        brief = Brief(
            to="research_plan", project=project,
            objective=("Decide what you do not know and design the searches "
                       "that would close those gaps"),
            context={"client_brief": client_brief.model_dump(),
                     "search_enabled": self._service.enabled},
            gate="research_gate", required_output="ResearchPlan JSON",
            constraints=Constraints(scope_refs=[
                f"max_queries:{self._max_queries}"]))
        plan, step = self._planner.run(brief)
        step.status = StepStatus.APPROVED
        assert isinstance(plan, ResearchPlan)
        return plan, step

    def _assess(self, client_brief: ClientBrief, project: ProjectRef,
                plan: ResearchPlan,
                evidence: EvidencePack) -> tuple[ResearchAssessment, AgentStep]:
        brief = Brief(
            to="research_assess", project=project,
            objective=("Assess source credibility and decide whether the "
                       "evidence is sufficient"),
            context={"stop_condition": plan.stop_condition,
                     "gaps": [g.model_dump() for g in plan.gaps],
                     "search_results": evidence.as_context(),
                     "queries_already_run": [r.query for r in evidence.results],
                     "client_brief": client_brief.model_dump()},
            gate="research_gate", required_output="ResearchAssessment JSON")
        assessment, step = self._assessor.run(brief)
        step.status = StepStatus.APPROVED
        assert isinstance(assessment, ResearchAssessment)
        return assessment, step


_PRIORITY_ORDER = {"critical": 0, "important": 1, "nice_to_have": 2}


def _prioritised(queries: list[PlannedQuery]) -> list[PlannedQuery]:
    return sorted(queries, key=lambda q: _PRIORITY_ORDER.get(q.priority.value, 3))

"""Milestone 2 reasoning pipeline.

    Client Brief -> Research -> Strategy -> Creative <-> Critique
                 -> Approved Concept

The orchestrator communicates ONLY with abstract providers (injected as a
`Providers` bundle). It contains no vendor names, no hard-coded limits, and no
direct search calls — search policy is owned by ResearchService.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel

from ..agents.base import AgentExecutionError
from ..agents.research_service import EvidencePack, ResearchService
from ..agents.roster import (CreativeAgent, CritiqueAgent, ResearchAgent,
                             StrategyAgent)
from ..contracts import payloads as P
from ..contracts.brief import ClientBrief
from ..contracts.concept import ApprovedConcept
from ..contracts.envelope import Brief, Constraints, ProjectRef
from ..contracts.research import ResearchDossier
from ..core.config import Config
from ..core.costs import CostLedger
from ..observability.metrics import MetricsCollector
from ..observability.prompts import PromptRegistry
from ..observability.trace import AgentStep, ExecutionTrace, StepStatus
from ..providers.factory import Providers


class PipelineHalt(RuntimeError):
    """A gate could not be satisfied within its configured limits.

    Artifacts and trace are always persisted before this is raised — a halt is
    a decision point for a human, not a data loss event.
    """


@dataclass(frozen=True)
class PipelineResult:
    approved_concept: ApprovedConcept
    trace: ExecutionTrace
    ledger: CostLedger
    artifacts: dict[str, str]


class M2Pipeline:
    """Orchestrates the reasoning pipeline. Single responsibility: flow + gates."""

    STAGE_ARTIFACTS = {
        "brief": "artifacts/00_client_brief.json",
        "research": "artifacts/01_research_dossier.json",
        "strategy": "artifacts/02_marketing_strategy.json",
        "creative": "artifacts/03_creative_concept.json",
        "critique": "artifacts/04_creative_critique.json",
        "approved": "artifacts/05_approved_concept.json",
    }

    def __init__(self, *, config: Config, providers: Providers,
                 run_id: str | None = None,
                 on_event: Callable[[str, str, str], None] | None = None) -> None:
        self._config = config
        self._providers = providers
        self._run_id = run_id or f"run-{uuid.uuid4().hex[:10]}"
        self._emit = on_event or _default_emitter
        self._artifacts: dict[str, str] = {}
        self._prompt_versions: dict[str, str] = {}

    # ------------------------------------------------------------------- run
    def run(self, client_brief: ClientBrief) -> PipelineResult:
        config = self._config
        trace = ExecutionTrace(run_id=self._run_id, project=client_brief.project,
                               config_snapshot=config.snapshot())
        ledger = CostLedger(config)
        prompts = PromptRegistry(
            root=config.get("prompts.root", "src/cinemaai/agents/prompts"),
            pinned=config.prompt_versions(),
            default_version=config.get("prompts.default_version"))

        deps = dict(config=config, provider=self._providers.reasoning,
                    prompts=prompts, ledger=ledger, trace=trace)
        research_agent = ResearchAgent(**deps)
        strategy_agent = StrategyAgent(**deps)
        creative_agent = CreativeAgent(**deps)
        critique_agent = CritiqueAgent(**deps)

        project = ProjectRef(slug=client_brief.slug)
        self._persist("brief", client_brief)

        try:
            dossier = self._stage_research(
                research_agent, project, client_brief,
                ResearchService(config=config, provider=self._providers.search,
                                ledger=ledger, trace=trace))
            strategy = self._stage_strategy(
                strategy_agent, project, client_brief, dossier)
            concept, critique, revisions = self._stage_creative_critique(
                creative_agent, critique_agent, project, dossier, strategy)
        except (PipelineHalt, AgentExecutionError):
            trace.close("halted")
            self._persist_observability(trace, ledger)
            raise

        approved = ApprovedConcept(
            project=client_brief.project, run_id=self._run_id,
            concept=concept, critique=critique,
            positioning=strategy.positioning.statement,
            emotional_insight=strategy.creative_brief.emotional_insight,
            dossier_confidence=dossier.confidence,
            revisions_required=revisions,
            prompt_versions=dict(self._prompt_versions))
        self._persist("approved", approved)

        trace.close("completed")
        self._persist_observability(trace, ledger)
        self._emit("pipeline", "complete",
                   f"£{ledger.total_gbp:.4f} · {revisions} revision(s) · "
                   f"{len(trace.agent_steps)} steps")
        return PipelineResult(approved_concept=approved, trace=trace,
                              ledger=ledger, artifacts=dict(self._artifacts))

    # ---------------------------------------------------------------- stages
    def _stage_research(self, agent: ResearchAgent, project: ProjectRef,
                        client_brief: ClientBrief,
                        service: ResearchService) -> ResearchDossier:
        self._emit("research", "start",
                   f"search {'enabled: ' + service._provider.name if service.enabled else 'disabled'}")
        evidence = service.gather(self._search_plan(client_brief))
        if evidence.enabled:
            self._emit("research", "evidence",
                       f"{len(evidence.allowed_urls)} sources from "
                       f"{len(evidence.results)} queries"
                       + (f" ({evidence.budget_note})" if evidence.budget_note else ""))

        brief = self._brief(
            "research", project,
            objective=("Produce the Research Dossier: company, product, market, "
                       "competitors, positioning, audience, existing advertising, "
                       "emotional opportunities"),
            context={"client_brief": client_brief.model_dump(),
                     "search_enabled": evidence.enabled,
                     "search_provider": evidence.provider,
                     "search_results": evidence.as_context(),
                     "allowed_source_urls": sorted(evidence.allowed_urls),
                     "budget_note": evidence.budget_note},
            gate="research_gate",
            required="ResearchDossier JSON")

        dossier, step = agent.run(brief)
        assert isinstance(dossier, ResearchDossier)
        self._record_prompt(step)

        violations = agent.validate_citations(dossier, evidence.allowed_urls)
        if violations:
            step.status = StepStatus.REJECTED
            step.notes = "; ".join(violations[:3])
            self._persist_step_artifact("research", dossier, step)
            raise PipelineHalt(
                "Research Agent fabricated citations — halting rather than "
                "passing invented sources downstream:\n  - "
                + "\n  - ".join(violations))

        self._gate_research(dossier, step)
        self._persist_step_artifact("research", dossier, step)
        self._emit("research", "approved",
                   f"confidence {dossier.confidence:.2f} · "
                   f"provenance {dossier.provenance_counts()}")
        return dossier

    def _stage_strategy(self, agent: StrategyAgent, project: ProjectRef,
                        client_brief: ClientBrief,
                        dossier: ResearchDossier) -> P.StrategyOutput:
        self._emit("strategy", "start")
        brief = self._brief(
            "strategy", project,
            objective="Lock positioning and author the creative brief",
            context={"research_dossier": dossier.model_dump(),
                     "business_goal": client_brief.business_goal,
                     "objective": client_brief.objective},
            gate="strategy_gate",
            required="StrategyOutput JSON")
        strategy, step = agent.run(brief)
        assert isinstance(strategy, P.StrategyOutput)
        self._record_prompt(step)
        self._gate_strategy(strategy, step)
        self._persist_step_artifact("strategy", strategy, step)
        self._emit("strategy", "approved",
                   strategy.positioning.statement[:88])
        return strategy

    def _stage_creative_critique(
        self, creative_agent: CreativeAgent, critique_agent: CritiqueAgent,
        project: ProjectRef, dossier: ResearchDossier,
        strategy: P.StrategyOutput,
    ) -> tuple[P.CreativeOutput, P.CritiqueOutput, int]:
        limits = self._config.iteration_limits
        max_revisions = limits.get("critique_revisions", 2)
        floor = self._config.thresholds.get("critique_pass", "pass_with_notes")
        acceptable = ({"pass"} if floor == "pass"
                      else {"pass", "pass_with_notes"})

        findings_context: list[dict] = []
        for attempt in range(max_revisions + 1):
            self._emit("creative", "start",
                       f"attempt {attempt + 1}/{max_revisions + 1}")
            creative_brief = self._brief(
                "creative", project,
                objective=("Develop the campaign concept, script, storyboard "
                           "and visual language"),
                context={"creative_brief": strategy.creative_brief.model_dump(),
                         "positioning": strategy.positioning.statement,
                         "category_cliches": strategy.category_cliches,
                         "emotional_opportunities": [
                             o.model_dump() for o in dossier.emotional_opportunities],
                         "revision_findings": findings_context},
                gate="critique_gate",
                required="CreativeOutput JSON",
                constraints=Constraints(scope_refs=[
                    f"min_shots:{self._config.thresholds.get('min_storyboard_shots', 8)}"]))
            concept, creative_step = creative_agent.run(creative_brief)
            assert isinstance(concept, P.CreativeOutput)
            self._record_prompt(creative_step)

            precheck = self._precheck_creative(concept)
            if precheck:
                creative_step.status = StepStatus.REJECTED
                creative_step.notes = precheck[0]["specific"]
                findings_context = precheck
                self._persist_step_artifact("creative", concept, creative_step,
                                            suffix=f"_a{attempt}")
                self._emit("creative", "rejected", precheck[0]["specific"])
                continue

            self._emit("critique", "start")
            critique_brief = self._brief(
                "critique", project,
                objective="Adversarially review the concept before the critique gate",
                context={"deliverable": concept.model_dump(by_alias=True),
                         "creative_brief": strategy.creative_brief.model_dump(),
                         "positioning": strategy.positioning.statement},
                gate="critique_gate",
                required="CritiqueOutput JSON")
            critique, critique_step = critique_agent.run(critique_brief)
            assert isinstance(critique, P.CritiqueOutput)
            self._record_prompt(critique_step)
            critique_step.status = StepStatus.APPROVED  # critique itself succeeded
            self._persist_step_artifact("critique", critique, critique_step,
                                        suffix=f"_a{attempt}")

            if critique.recommendation.value in acceptable:
                creative_step.status = StepStatus.APPROVED
                creative_step.human_approved = None
                self._persist_step_artifact("creative", concept, creative_step,
                                            suffix=f"_a{attempt}")
                self._persist("creative", concept)
                self._persist("critique", critique)
                self._emit("critique", "verdict",
                           f"{critique.recommendation.value} "
                           f"(confidence {critique.confidence:.2f})")
                return concept, critique, attempt

            creative_step.status = StepStatus.REJECTED
            blocking = critique.blocking_findings
            creative_step.notes = f"{len(blocking)} blocking findings"
            self._persist_step_artifact("creative", concept, creative_step,
                                        suffix=f"_a{attempt}")
            findings_context = [f.model_dump() for f in blocking]
            self._emit("critique", "verdict",
                       f"fail — {len(blocking)} blocking finding(s)")

        raise PipelineHalt(
            f"Creative failed the critique gate after {max_revisions + 1} "
            f"attempts. Artifacts and trace preserved for human review.")

    # ----------------------------------------------------------------- gates
    def _gate_research(self, dossier: ResearchDossier, step: AgentStep) -> None:
        thresholds = self._config.thresholds
        failures: list[str] = []
        if len(dossier.competitors) < thresholds.get("min_competitors", 2):
            failures.append(
                f"only {len(dossier.competitors)} competitors analysed "
                f"(minimum {thresholds.get('min_competitors', 2)})")
        if len(dossier.emotional_opportunities) < thresholds.get(
                "min_emotional_opportunities", 1):
            failures.append("no emotional opportunities identified")
        minimum_confidence = thresholds.get("min_dossier_confidence", 0.0)
        if minimum_confidence and dossier.confidence < minimum_confidence:
            failures.append(
                f"dossier confidence {dossier.confidence:.2f} below "
                f"threshold {minimum_confidence:.2f}")
        if failures:
            step.status = StepStatus.REJECTED
            step.notes = "; ".join(failures)
            raise PipelineHalt("Research gate failed: " + "; ".join(failures))
        step.status = StepStatus.APPROVED

    def _gate_strategy(self, strategy: P.StrategyOutput, step: AgentStep) -> None:
        failures: list[str] = []
        if not strategy.positioning.statement.strip():
            failures.append("empty positioning statement")
        if not strategy.creative_brief.emotional_insight.strip():
            failures.append("empty emotional insight")
        if not strategy.campaign_objective_metric.strip():
            failures.append("no named campaign objective metric")
        if len(strategy.category_cliches) < 5:
            failures.append(
                f"only {len(strategy.category_cliches)} category clichés listed "
                "(minimum 5)")
        if failures:
            step.status = StepStatus.REJECTED
            step.notes = "; ".join(failures)
            raise PipelineHalt("Strategy gate failed: " + "; ".join(failures))
        step.status = StepStatus.APPROVED

    def _precheck_creative(self, concept: P.CreativeOutput) -> list[dict]:
        """Deterministic checks run before spending a critique call."""
        minimum = self._config.thresholds.get("min_storyboard_shots", 8)
        if len(concept.storyboard) < minimum:
            return [{"criterion": "incomplete", "severity": "structural",
                     "specific": f"storyboard has {len(concept.storyboard)} "
                                 f"shots, minimum is {minimum}",
                     "why": "insufficient coverage for a full narrative",
                     "required_fix": f"expand the storyboard to at least "
                                     f"{minimum} shots"}]
        return []

    # ------------------------------------------------------------ persistence
    def _search_plan(self, client_brief: ClientBrief) -> list[str]:
        """Queries the Research Agent needs answered. Bounded by config limits
        inside ResearchService."""
        client = client_brief.client_name
        plan = [f"{client} company overview",
                f"{client} {client_brief.product_or_service} product",
                f"{client} competitors {client_brief.industry}",
                f"{client} advertising campaign"]
        plan += [f"{name} positioning" for name in client_brief.known_competitors[:2]]
        plan.append(f"{client_brief.industry} market trends 2026")
        return plan

    def _brief(self, to: str, project: ProjectRef, *, objective: str,
               context: dict, gate: str, required: str,
               constraints: Constraints | None = None) -> Brief:
        return Brief(to=to, project=project, objective=objective,
                     context=context, gate=gate, required_output=required,
                     constraints=constraints or Constraints())

    def _record_prompt(self, step: AgentStep) -> None:
        self._prompt_versions[step.agent] = step.prompt_version

    def _persist(self, stage: str, payload: BaseModel) -> None:
        key = self.STAGE_ARTIFACTS[stage]
        locator = self._providers.storage.write_text(
            key, payload.model_dump_json(indent=2))
        self._artifacts[stage] = locator

    def _persist_step_artifact(self, stage: str, payload: BaseModel,
                               step: AgentStep, suffix: str = "") -> None:
        """Persist the per-attempt artifact and link it into the trace step."""
        base = self.STAGE_ARTIFACTS[stage].replace(".json", f"{suffix}.json")
        key = base if suffix else self.STAGE_ARTIFACTS[stage]
        locator = self._providers.storage.write_text(
            key, payload.model_dump_json(indent=2))
        step.output_artifact = key
        if not suffix:
            self._artifacts[stage] = locator

    def _persist_observability(self, trace: ExecutionTrace,
                               ledger: CostLedger) -> None:
        storage = self._providers.storage
        self._artifacts["trace"] = storage.write_text(
            "observability/execution_trace.json", trace.to_json())
        self._artifacts["trace_md"] = storage.write_text(
            "observability/execution_trace.md", trace.to_markdown())
        self._artifacts["metrics"] = storage.write_text(
            "observability/agent_metrics.json",
            MetricsCollector.to_json(MetricsCollector.collect(trace)))
        self._artifacts["costs"] = storage.write_text(
            "observability/cost_ledger.json", ledger.to_json())


def _default_emitter(stage: str, event: str, detail: str = "") -> None:
    print(f"[{stage}] {event}" + (f" — {detail}" if detail else ""))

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

from ..agents.adaptive_research import AdaptiveResearch, ResearchOutcome
from ..agents.base import AgentExecutionError
from ..agents.research_service import ResearchService
from ..agents.research_synthesis import ResearchSynthesis
from ..agents.roster import (CreativeAgent, CritiqueAgent, ResearchAgent,
                             ResearchAssessorAgent, ResearchFormatterAgent,
                             ResearchPlannerAgent, StrategyAgent)
from ..contracts import payloads as P
from ..contracts.brief import ClientBrief
from ..contracts.concept import ApprovedConcept
from ..contracts.envelope import Brief, Constraints, ProjectRef
from ..contracts.research import ResearchDossier
from ..core.config import Config
from ..core.console import configure_stdio
from ..core.costs import CostLedger
from ..observability.knowledge import KnowledgeRegistry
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
        "research_plan": "artifacts/01a_research_plan.json",
        "research_assessment": "artifacts/01b_research_assessment.json",
        "research_notes": "artifacts/01c_research_notes.md",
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

        knowledge = KnowledgeRegistry(
            root=config.get("knowledge.root", "knowledge"),
            pinned=config.get("knowledge.versions", {}) or {})
        self._knowledge = knowledge
        trace.config_snapshot["knowledge"] = self._knowledge_snapshot(knowledge)

        deps = dict(config=config, provider=self._providers.reasoning,
                    prompts=prompts, ledger=ledger, trace=trace)
        planner_agent = ResearchPlannerAgent(**deps)
        assessor_agent = ResearchAssessorAgent(**deps)
        research_agent = ResearchAgent(**deps)
        formatter_agent = ResearchFormatterAgent(**deps)
        self._synthesis = ResearchSynthesis(
            config=config, researcher=research_agent,
            formatter=formatter_agent)
        strategy_agent = StrategyAgent(**deps)
        creative_agent = CreativeAgent(**deps)
        critique_agent = CritiqueAgent(**deps)

        project = ProjectRef(slug=client_brief.slug)
        self._persist("brief", client_brief)

        try:
            service = ResearchService(config=config,
                                      provider=self._providers.search,
                                      ledger=ledger, trace=trace)
            adaptive = AdaptiveResearch(
                config=config, planner=planner_agent, assessor=assessor_agent,
                service=service)
            dossier = self._stage_research(
                research_agent, project, client_brief, adaptive)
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
                        adaptive: AdaptiveResearch) -> ResearchDossier:
        """Adaptive research: the agent plans its own searches, assesses source
        credibility, and decides when the evidence is sufficient."""
        self._emit("research", "planning")
        outcome = adaptive.run(client_brief, project)
        self._persist("research_plan", outcome.plan)
        self._record_prompt(outcome.steps[0])
        self._emit("research", "plan",
                   f"{len(outcome.plan.gaps)} gap(s), "
                   f"{len(outcome.plan.queries)} planned query(ies)")

        # every trace step must point at the artifact it produced
        for step in outcome.steps:
            if step.agent == "research_plan":
                step.output_artifact = self.STAGE_ARTIFACTS["research_plan"]
            elif step.agent == "research_assess":
                step.output_artifact = self.STAGE_ARTIFACTS["research_assessment"]
                self._record_prompt(step)

        if outcome.assessments:
            self._persist("research_assessment", outcome.assessments[-1])
        if outcome.evidence.enabled:
            self._emit("research", "evidence",
                       f"{outcome.rounds} round(s), "
                       f"{len(outcome.evidence.allowed_urls)} source(s), "
                       f"{len(outcome.credible_urls)} judged credible — "
                       f"{outcome.stopped_because}")
        else:
            self._emit("research", "evidence", outcome.stopped_because)

        brief = self._brief(
            "research", project,
            objective=("Synthesise the gathered evidence into the Research "
                       "Dossier: company, product, market, competitors, "
                       "positioning, audience, existing advertising, "
                       "emotional opportunities"),
            context={"client_brief": client_brief.model_dump(),
                     "research_plan": outcome.plan.model_dump(),
                     "search_enabled": outcome.evidence.enabled,
                     "search_provider": outcome.evidence.provider,
                     "search_results": outcome.evidence.as_context(),
                     "allowed_source_urls": sorted(outcome.evidence.allowed_urls),
                     "credible_source_urls": sorted(outcome.credible_urls),
                     "source_assessments": [
                         s.model_dump()
                         for a in outcome.assessments for s in a.sources],
                     "open_gaps": outcome.open_gaps,
                     "research_stopped_because": outcome.stopped_because,
                     # The formatter needs this to enforce the citation rule
                     # without re-deriving it from the evidence pack.
                     "allowed_urls": sorted(outcome.evidence.allowed_urls)},
            gate="research_gate",
            required="ResearchDossier JSON")

        # Two-stage synthesis: reason in prose (stage 1), transcribe to the
        # contract (stage 2). Falls back to a single call when
        # research.two_stage_synthesis is false.
        self._emit("research", "synthesis", "reasoning")
        synthesis = self._synthesis.run(brief, project)
        dossier = synthesis.dossier
        for s in synthesis.steps:
            self._record_prompt(s)
        step = synthesis.steps[-1]

        if len(synthesis.steps) > 1:
            # The reasoning stage is a real, billed model call and must be as
            # auditable as any other step. It emits prose rather than a payload,
            # so it has no parsed `confidence` of its own and nothing that
            # `_persist_step_artifact` (which expects a BaseModel) can write.
            # Persist the notes as text and link them, and carry the dossier's
            # confidence back onto the step that actually determined it -- the
            # formatter only transcribed that number, it did not decide it.
            reason_step = synthesis.steps[0]
            notes_key = self.STAGE_ARTIFACTS["research_notes"]
            locator = self._providers.storage.write_text(
                notes_key, synthesis.notes)
            reason_step.output_artifact = notes_key
            self._artifacts["research_notes"] = locator
            reason_step.confidence = dossier.confidence
            self._emit("research", "synthesis",
                       f"prose {len(synthesis.notes)} chars -> contract "
                       f"({'salvaged' if step.truncated else 'clean'})")

        violations = agent.validate_citations(
            dossier, outcome.evidence.allowed_urls)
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

    @staticmethod
    def _knowledge_snapshot(knowledge: KnowledgeRegistry) -> dict:
        """Record which standards version governed this run."""
        snapshot: dict[str, dict] = {}
        for doc_id in knowledge.available():
            try:
                document = knowledge.load(doc_id)
            except Exception:                      # noqa: BLE001 - optional docs
                continue
            snapshot[doc_id] = {"version": document.version,
                                "content_hash": document.content_hash,
                                "lines": document.line_count}
        return snapshot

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

            bar_failure = self._quality_bar_failure(critique)
            if critique.recommendation.value in acceptable and not bar_failure:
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
            if bar_failure:
                self._emit("critique", "quality_bar", bar_failure)
                creative_step.notes = bar_failure
            else:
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

    def _quality_bar_failure(self, critique: P.CritiqueOutput) -> str:
        """Config-driven scorecard bar, enforced independently of the agent's
        own verdict. A critique that says 'pass' while scoring 3/10 on
        originality does not get to pass."""
        thresholds = self._config.thresholds
        min_mean = float(thresholds.get("critique_min_mean_score", 0.0))
        min_any = int(thresholds.get("critique_min_any_score", 0))
        if not (min_mean or min_any):
            return ""
        if critique.meets_bar(min_mean=min_mean, min_any=min_any):
            return ""
        weakest, score = critique.scores.weakest
        return (f"quality bar not met: mean {critique.scores.mean:.1f} "
                f"(min {min_mean}), weakest '{weakest}' at {score} "
                f"(min {min_any})")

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
    def _brief(self, to: str, project: ProjectRef, *, objective: str,
               context: dict, gate: str, required: str,
               constraints: Constraints | None = None) -> Brief:
        return Brief(to=to, project=project, objective=objective,
                     context=context, gate=gate, required_output=required,
                     constraints=constraints or Constraints())

    def _record_prompt(self, step: AgentStep) -> None:
        # The two-stage research synthesis splits one agent across two trace
        # steps ('research_reason' + 'research_format'). The dossier's prompt
        # lineage is the REASONING prompt -- that is the one that decides what
        # the dossier says; the formatter only transcribes it. So the reasoning
        # step is recorded under the canonical 'research' key, keeping the
        # dossier's provenance auditable and stable across this refactor.
        agent = "research" if step.agent == "research_reason" else step.agent
        self._prompt_versions[agent] = step.prompt_version

    def _persist(self, stage: str, payload: BaseModel) -> None:
        key = self.STAGE_ARTIFACTS[stage]
        # by_alias=True is REQUIRED: `break` is a Python reserved word, so the
        # contract declares `break_` with alias="break". Without by_alias the
        # saved artifact writes the field name, not the alias -- the M3.0
        # validation artifacts all showed `break_`, which misleads human
        # reviewers and would corrupt the Story Architect handoff in M3.2.
        locator = self._providers.storage.write_text(
            key, payload.model_dump_json(indent=2, by_alias=True))
        self._artifacts[stage] = locator

    def _persist_step_artifact(self, stage: str, payload: BaseModel,
                               step: AgentStep, suffix: str = "") -> None:
        """Persist the per-attempt artifact and link it into the trace step."""
        base = self.STAGE_ARTIFACTS[stage].replace(".json", f"{suffix}.json")
        key = base if suffix else self.STAGE_ARTIFACTS[stage]
        locator = self._providers.storage.write_text(
            key, payload.model_dump_json(indent=2, by_alias=True))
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
    configure_stdio()          # legacy consoles cannot encode the em-dash below
    print(f"[{stage}] {event}" + (f" — {detail}" if detail else ""))

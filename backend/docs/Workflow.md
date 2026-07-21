# Workflow — Milestone 2

## Stages and artifacts

| # | Stage | Agent | Artifact | Contract |
|---|-------|-------|----------|----------|
| 0 | Intake | — | `artifacts/00_client_brief.json` | `ClientBrief` |
| 1a | Research plan | research_plan | `artifacts/01a_research_plan.json` | `ResearchPlan` |
| 1b | Research assess | research_assess | `artifacts/01b_research_assessment.json` | `ResearchAssessment` |
| 1 | Research | research | `artifacts/01_research_dossier.json` | `ResearchDossier` |
| 2 | Strategy | strategy | `artifacts/02_marketing_strategy.json` | `StrategyOutput` |
| 3 | Creative | creative | `artifacts/03_creative_concept.json` | `CreativeOutput` |
| 4 | Critique | critique | `artifacts/04_creative_critique.json` | `CritiqueOutput` |
| 5 | Approval | orchestrator | `artifacts/05_approved_concept.json` | `ApprovedConcept` |

Per-attempt artifacts are also written (`..._a0.json`, `..._a1.json`) and linked
from their trace step, so a rejected concept is inspectable, never discarded.

## Observability outputs (every run)

```
observability/execution_trace.json   full trace
observability/execution_trace.md     human-viewable
observability/agent_metrics.json     per-agent metrics
observability/cost_ledger.json       every call, £ and $
```

## The Creative ⇄ Critique loop

1. Creative produces a concept.
2. Deterministic precheck (shot count) — a failure here costs no critique call.
3. Critique reviews adversarially with fresh context.
4. `pass` / `pass_with_notes` (per `thresholds.critique_pass`) → approved.
5. Otherwise the blocking findings (structural + significant; cosmetic never
   block) are fed back as `revision_findings` and Creative runs again.
6. After `iteration_limits.critique_revisions` failures the pipeline **halts**
   for human review with all artifacts preserved.

## Research and search (adaptive, M3.0)

```
PLAN     agent names its gaps and writes its own queries
  |
SEARCH   ResearchService executes them under budget
  |
ASSESS   agent judges source credibility and sufficiency
  |      sufficient? -> synthesise
  |      insufficient? -> reformulated follow-up queries, loop
  |      (bounded by research.max_rounds)
  v
DOSSIER  synthesis, provenance-enforced
```

`ResearchService` owns all search policy — budgets, retries, cache, trace. The
Research Agent receives an `EvidencePack`, never an API client. The pack's
`allowed_urls` set is the complete list of URLs the agent may cite;
`ResearchAgent.validate_citations` rejects anything else, and the orchestrator
halts rather than pass an invented source downstream.

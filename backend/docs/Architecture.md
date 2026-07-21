# CinemaAI OS — Architecture

Status: **frozen**. Changes require explicit approval (see `Decisions.md`).

## Layers

```
┌──────────────────────────────────────────────────────────┐
│ CLI / API surface            cli.py                      │
├──────────────────────────────────────────────────────────┤
│ ORCHESTRATION                orchestrator/pipeline_m2.py │
│   flow · gates · loop guards · artifact persistence      │
│   speaks ONLY to abstract providers                      │
├──────────────────────────────────────────────────────────┤
│ AGENTS                       agents/                     │
│   stateless · prompt-driven · contract-validated         │
│   research · strategy · creative · critique              │
├──────────────────────────────────────────────────────────┤
│ SERVICES                     agents/research_service.py  │
│   search policy: budget · retries · cache · trace        │
├──────────────────────────────────────────────────────────┤
│ CONTRACTS (frozen)           contracts/                  │
│   envelope · brief · research · payloads · concept       │
├──────────────────────────────────────────────────────────┤
│ OBSERVABILITY                observability/              │
│   execution trace · agent metrics · prompt registry      │
├──────────────────────────────────────────────────────────┤
│ PROVIDER ABSTRACTION (frozen) providers/                 │
│   ReasoningProvider · ImageProvider · EmbeddingProvider  │
│   SearchProvider   · StorageProvider                     │
│   factory.py is the ONLY vendor-aware module             │
└──────────────────────────────────────────────────────────┘
```

## The vendor-isolation rule

No module above the provider layer may name a vendor. `test_providers.py::
test_orchestrator_module_names_no_vendor` asserts this against the orchestrator
and the agent runtime — the rule is enforced by CI, not by convention.

Adding a vendor = one implementation class + one registry entry in
`providers/factory.py`. No business logic changes.

## Milestone 2 pipeline

```
ClientBrief
   │
   ▼
Research Agent ──── ResearchService ──── SearchProvider (default: none)
   │                                          │
   │  ResearchDossier (provenance-enforced)   └── CachingSearchProvider
   ▼
Strategy Agent  (consumes the dossier, not the raw brief)
   │  StrategyOutput: positioning + creative brief
   ▼
Creative Agent ⇄ Critique Agent      (loop, bounded by config)
   │  CreativeOutput          CritiqueOutput
   ▼
ApprovedConcept  ──> Milestone 3 (Story Architect)
```

## Gates

| Gate | Enforced by | Failure |
|---|---|---|
| Research | `_gate_research` | min competitors, min emotional opportunities, min dossier confidence |
| Citation | `ResearchAgent.validate_citations` | any URL not returned by the SearchProvider → **halt** |
| Strategy | `_gate_strategy` | empty positioning / insight / metric; <5 clichés |
| Creative precheck | `_precheck_creative` | storyboard below `min_storyboard_shots` (no critique call spent) |
| Critique | recommendation vs `thresholds.critique_pass` | revise, bounded by `iteration_limits.critique_revisions` |

A halt always persists artifacts, trace, metrics and costs first. Halting is a
human decision point, never data loss.

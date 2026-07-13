# Changelog

## 0.3.0 — Milestone 3.0 (2026-07-13)

### Added
- **Validation harness** (`cinemaai validate`): runs N real briefs, isolates
  failures, captures every artifact/trace/metric, emits JSON + Markdown reports
  with evidence-derived prompt-tuning recommendations. Five real client briefs
  in `examples/live/`, including one deliberately hookless brief that tests
  whether the pipeline invents false emotion.
- **Adaptive research** (Improvement 3): the Research Agent now composes its own
  search strategy (PLAN), judges source credibility and evidence sufficiency
  (ASSESS), and re-searches with reformulated queries when gaps remain. Bounded
  by `research.max_rounds`. The template search plan is deleted.
- **Critique scorecard** (Improvement 2): nine dimensions (originality,
  emotional impact, brand alignment, strategic accuracy, clarity, memorability,
  differentiation, story strength, execution risk), plus a config-driven quality
  bar enforced independently of the critic's own verdict.
- **Cache TTL, refresh and statistics** (Improvement 4): `ttl_seconds`,
  `force_refresh`, `invalidate()`, `clear()`, `purge_expired()`, hit-rate stats.
  Stale entries are refetched, never silently served.
- **Knowledge system**: `CinemaAI_Creative_Standards.md` (1,448 lines) and
  `CinemaAI_Production_Pipeline.md` (290 lines) ingested verbatim as versioned
  reference documents. Section extraction lets agents load slices. Versions and
  content hashes are recorded in every execution trace.
- CLI: `validate`, `knowledge`, `cache`.

### Changed
- Critique prompt to **v2.0** — independent-reviewer stance, nine-dimension
  rubric with explicit anchors (5 = competent; 9–10 rare), and an explicit
  instruction that a high approval rate is not a success signal.
- `ClientBrief.slug` hardened against filesystem-unsafe characters.
- Every research trace step now links to its persisted artifact.

### Removed
- The template search plan in the orchestrator (replaced by adaptive research).

## 0.2.0 — Milestone 2 (2026-07-13)

### Added
- **Provider abstraction layer (frozen):** `ReasoningProvider`, `ImageProvider`,
  `EmbeddingProvider`, `SearchProvider`, `StorageProvider` + `factory.py`, the
  only vendor-aware module. Implementations: Anthropic, OpenAI, Mock (reasoning);
  Tavily, Brave, Static, Null, Caching decorator (search); Local, InMemory
  (storage); GptImage, Mock (image); Mock (embedding).
- **Research Agent** and `ResearchService` (search policy: query/page/cost
  budgets, timeout, retries, per-project cache, full trace recording).
- **ResearchDossier contract** with mandatory provenance and a three-layer
  anti-fabrication guarantee.
- **Execution trace** — every mandated field per step, JSON + Markdown, persisted.
- **Agent metrics** — projected from the trace.
- **Prompt versioning** — `prompts/<agent>/vX.Y.md`, pinnable, content-hashed.
- **Per-agent temperature**, config-driven.
- `ApprovedConcept` terminal artifact; `ClientBrief` intake contract.
- CLI: `run` (with `--set` overrides) and `prompts`.

### Changed
- Strategy prompt to **v1.1** — consumes the Research Dossier, not the raw brief;
  records `dossier_dependencies`; caps its confidence by the dossier's.
- Cost ledger records search costs and distinguishes actual vs estimated.
- Config gained `providers`, `search`, `models.temperature`, `prompts`, and a
  `snapshot()` recorded into every trace.
- Prompts moved from `prompts/<agent>.md` to `prompts/<agent>/v1.0.md`.

### Removed
- Direct vendor imports from the orchestrator and CLI (the M1 violation).
- `core/llm.py` and `core/images.py` (superseded by `providers/`).

## 0.1.0 — Milestone 1 (2026-07-13)
- Frozen contracts, config system, cost ledger, mock providers, orchestrator
  with loop guards, offline end-to-end run.

# Changelog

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

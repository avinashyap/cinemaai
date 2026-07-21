# Changelog

## 0.4.0 — M3.1 Reasoning quality (2026-07-14)

Driven entirely by analysis of the M3.0 live validation (5 briefs, real API).

### Diagnosis
All five concepts were the same film: one person, alone, in an interior, while a
voiceover explained the strategy. Nine shots each (floor was 8). Research and
Strategy were **strong** (strategic accuracy 8.2/10); the failure was Creative
narrating the strategy instead of dramatising it, and Critique approving it.

### Prompts
- **Research v2.0** — stop hitting minimums (every dossier had exactly 3
  competitors and 3 opportunities); anchor every emotional opportunity to a
  physical artefact/ritual/verbatim/moment so Creative has something to film;
  describe category advertising concretely, not abstractly.
- **Strategy v2.0** — the emotional insight must be a *tension*, not a finished
  thesis. If it can be narrated as the film's message, it is a tagline and will
  be narrated. Cliché lists must ban default *settings and structures*, not just
  imagery (Creative avoided every banned image and walked into a boardroom).
- **Creative v2.0** — the silent test ("remove all words: is there still a
  film?"); voiceover is the tool of last resort; the prediction-gap break must be
  an EVENT, not a realisation; banned default settings; shot count follows the
  idea; benchmarked explicitly against W+K, Droga5, Apple, Nike, Stripe.
- **Critique v3.0** — mechanical verdict rule (ANY significant finding => fail;
  it recorded 2-4 significant findings on all five and passed all five anyway);
  recalibrated scale (9-10 exceptional / 8-8.9 client-ready / 7-7.9 revise /
  <7 fail).

### Config
- `critique_min_mean_score` 6.0 -> **8.0**; `critique_min_any_score` 4 -> **7**.
  All five live concepts would now fail (regression-tested against their real
  scorecards).
- `critique_revisions` 2 -> 3 (harder bar needs more attempts).
- `min_storyboard_shots` 8 -> 6 (a floor, not a target).

### Fixed
- **`prediction_gap.break` was persisted as `break_`** in all 10 M3.0 artifacts.
  `break` is a Python reserved word, so the contract aliases it; persistence
  omitted `by_alias=True`. The Critique agent saw the correct key (its context
  used the alias), but every saved artifact was misleading, and it would have
  corrupted the Story Architect handoff. Two-line fix; no contract change.

## 0.3.1 — Production fixes from live validation (2026-07-13)

### Fixed
- **[CRITICAL] 400 Bad Request on all Opus-tier agents.** The Anthropic provider
  unconditionally sent `temperature`, but Opus 4.7/4.8 removed sampling
  parameters — every Strategy/Creative/Critique call 400'd. Providers are now
  model-capability aware (`models.capabilities` in config): unsupported
  parameters are omitted and `max_tokens` is clamped to the model's real ceiling.
- **[CRITICAL] Provider errors were undiagnosable.** A 4xx surfaced as "no
  contract-valid output after N attempts", hiding the API's own message.
  `ProviderRequestError` now carries the upstream status and detail, and a 4xx
  (except 429) fails fast instead of retrying a request that cannot succeed.
- **[CRITICAL] UnicodeEncodeError on Windows.** Every file read/write now
  specifies `encoding="utf-8"` (enforced by an AST audit test). Additionally —
  and this was a *second, distinct bug* the file fix did not cover — console
  output is now safe on legacy code pages via `configure_stdio()`. Artifacts
  remain full UTF-8 even when the console degrades to ASCII.
- Model IDs corrected: `claude-haiku-4-5` (alias) replaces the dated string;
  pricing added for Opus 4.6/4.7 and Fable 5.

### Added
- `ModelCapabilities` and `ProviderRequestError` in the provider interface.
- `core/console.py` — cross-platform console encoding safety.
- `tests/test_provider_requests.py` — asserts the exact request body, without a
  network call. The 400 shipped because the payload was never asserted.
- `tests/test_encoding.py` — cp1252/ASCII regression tests plus a source-tree
  AST audit that fails if any file I/O omits an encoding.
- The full suite now passes under a non-UTF-8 locale (`PYTHONUTF8=0 LC_ALL=C`),
  reproducing the Windows environment.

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

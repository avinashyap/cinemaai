# Decision Record

Format: Decision · Reason · Alternatives · Trade-offs · Date · Version

---

## D-001 — SearchProvider becomes a first-class frozen interface
- **Decision:** add `SearchProvider` alongside Reasoning/Image/Embedding/Storage.
- **Reason:** the Research Agent's remit (competitors, market, existing
  advertising) requires external retrieval; without it, "analysis" would be
  model recall presented as research.
- **Alternatives:** (a) reason from context only — thin and stale for a Series-B
  competitor set; (b) operator supplies all sources — no new interface, but the
  human does the gathering.
- **Trade-offs:** a fifth interface to maintain; mitigated by defaulting to
  `none`, so the cost is zero until enabled.
- **Date:** 2026-07-13 · **Version:** 0.2.0 · **Approved by:** Avinashya

## D-002 — Search is disabled by default
- **Decision:** `search.provider: none`; the Research Agent degrades gracefully.
- **Reason:** no surprise API spend; the pipeline must be runnable offline.
- **Alternatives:** default to a provider (spend by default); hard-fail when
  unset (brittle).
- **Trade-offs:** offline dossiers are materially weaker (0.45 vs 0.78 confidence
  in the reference run) — visible in the artifact rather than hidden.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-003 — Citation integrity enforced in three layers
- **Decision:** prompt instruction + contract validators + a post-hoc guard that
  cross-checks every cited URL against what the provider actually returned.
- **Reason:** a fabricated citation is the worst failure this system can commit;
  prompt instruction alone is not a guarantee, and a hallucinated URL is
  well-formed enough to pass a schema check.
- **Alternatives:** trust the prompt (unacceptable); validate URLs by fetching
  them (slow, and a live URL still may not be the one the model saw).
- **Trade-offs:** a legitimate finding whose URL was truncated by the model gets
  rejected. Correct bias: halt rather than launder.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-004 — `confidence` added to every agent payload
- **Decision:** additive field on Strategy/Creative/Critique/Story/ImageDirector/
  VisualQA outputs, plus `ResearchDossier.confidence`.
- **Reason:** Requirement 4 mandates a confidence score per agent; there was
  nowhere to put one.
- **Alternatives:** infer confidence from retry count (a proxy, not a signal);
  a separate scoring call (extra cost, extra latency).
- **Trade-offs:** self-reported confidence is poorly calibrated — treated as a
  flag for review, never as a gate on its own. Defaults keep M1 fixtures valid.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-005 — Prompt versions are directories, resolved at runtime
- **Decision:** `prompts/<agent>/vX.Y.md`; highest version wins unless pinned.
  Every run records id, version **and content hash**.
- **Reason:** the version alone is a lie if someone edits `v1.0.md` in place; the
  hash makes that detectable.
- **Alternatives:** git SHA (couples the runtime to a VCS); prompts in the DB
  (premature).
- **Trade-offs:** highest-wins can silently promote a new prompt — pinning exists
  for production runs.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-006 — EmbeddingProvider ships as interface + mock only
- **Decision:** declare the interface; implement only a deterministic mock.
- **Reason:** no M2 stage consumes embeddings. Semantic caching and library
  retrieval arrive later; shipping an unused vendor client would be dead code.
- **Trade-offs:** the interface is unproven against a real embedding API until
  first use.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-007 — Metrics are a projection of the trace, not a second store
- **Decision:** `MetricsCollector` derives per-agent metrics from
  `ExecutionTrace` rather than agents writing metrics separately.
- **Reason:** one source of truth; two stores drift.
- **Trade-offs:** metrics can only contain what the trace records — acceptable,
  and it forces the trace to stay complete.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-008 — A halt persists everything before raising
- **Decision:** gate failures and loop-guard exhaustion write artifacts, trace,
  metrics and costs, then raise `PipelineHalt`.
- **Reason:** a halt is a human decision point, not a crash. The rejected work is
  exactly what a human needs to see.
- **Trade-offs:** partial artifacts on disk from failed runs; the trace status
  (`halted`) disambiguates.
- **Date:** 2026-07-13 · **Version:** 0.2.0

## D-009 — Adaptive research replaces the template search plan
- **Decision:** three model calls per research stage (PLAN → ASSESS → SYNTHESISE),
  with the agent designing its own queries and deciding when evidence suffices.
- **Reason:** a template plan asks the same six questions regardless of what the
  brief already answers, wasting queries on the known and missing the unknown.
- **Alternatives:** keep the template (cheap, dumb); a single call that plans and
  synthesises together (cheaper, but the agent cannot react to what came back).
- **Trade-offs:** +1 to +2 LLM calls per run (~15–25% research cost). The assess
  loop could spin, so it is bounded by `research.max_rounds`; on exhaustion the
  agent must write the dossier with what it has and carry gaps forward.
- **Date:** 2026-07-13 · **Version:** 0.3.0 · **Approved by:** Avinashya

## D-010 — Quality bar is enforced independently of the critic's verdict
- **Decision:** `thresholds.critique_min_mean_score` / `critique_min_any_score`
  are checked by the orchestrator. A critique that returns `pass` while scoring
  3/10 on originality is overruled.
- **Reason:** the instruction "do not optimise for approval rate" cannot be
  enforced by prompt alone. An agreeable model will still agree. The bar makes
  agreeableness structurally insufficient.
- **Alternatives:** trust the prompt (the M2 approach — unproven); a second
  critic to critique the critic (expensive, and turtles all the way down).
- **Trade-offs:** a genuinely strong concept that scores modestly on one
  dimension gets sent back. Both thresholds are configurable and can be zeroed.
- **Date:** 2026-07-13 · **Version:** 0.3.0

## D-011 — Knowledge documents ingested verbatim; extraction by section
- **Decision:** standards are stored byte-identical as `knowledge/<doc>/vX.Y.md`.
  Agents load slices via `extract(keywords)`, matching headings AND body text.
- **Reason:** the documents are the single source of truth and must not be
  paraphrased by code. But Creative Standards alone is 1,448 lines (~65K chars);
  loading it whole into every agent call would dominate the context budget.
- **Alternatives:** summarise into agent prompts (violates single-source-of-truth
  and rots on every update); load whole (wasteful, dilutes attention).
- **Trade-offs:** keyword extraction can select too much (it degrades to the full
  document when nothing matches — deliberately, so a bad keyword never leaves an
  agent with *no* standards).
- **Date:** 2026-07-13 · **Version:** 0.3.0

## D-012 — Validation isolates each brief
- **Decision:** a brief that halts or errors is recorded and the run continues.
- **Reason:** a validation pass that stops at the first halt tells you about one
  brief. One that completes tells you whether the failure is a pattern.
- **Trade-offs:** a systematically broken config burns API spend across all five
  briefs before you see the problem. Mitigated by `budget.enforce` and by the
  advice to trial one brief first.
- **Date:** 2026-07-13 · **Version:** 0.3.0

## D-013 — Providers are model-capability aware
- **Decision:** a `ModelCapabilities` record (config-driven, per model) tells the
  provider which parameters a model accepts and its real output ceiling. The
  provider omits unsupported parameters and clamps `max_tokens`.
- **Reason:** LIVE BUG. The provider unconditionally sent `temperature`. Opus 4.7
  and 4.8 **removed sampling parameters**; sending `temperature` to them returns
  400 Bad Request. Strategy/Creative/Critique (all Opus-tier) failed on every
  attempt; Research (Sonnet 4.6, which still accepts sampling) passed — exactly
  the observed failure pattern. Verified against Anthropic's model catalog.
- **Alternatives:** hardcode a temperature exemption for Opus (breaks on the next
  model); drop temperature everywhere (loses per-agent tuning on models that do
  support it — research 0.3 vs creative 0.9 is deliberate).
- **Trade-offs:** a new model needs a capabilities entry; unlisted models fall
  back to `default` (sampling on, 8192 out) rather than crashing.
- **Date:** 2026-07-13 · **Version:** 0.3.1

## D-014 — A 4xx fails fast; only 5xx/429 retry
- **Decision:** `ProviderRequestError` carries the upstream status and message.
  A 4xx (except 429) is not retried.
- **Reason:** a 400 is a malformed request, not a flaky one. Retrying an
  identical bad request burns budget and buries the diagnosis — the live failure
  surfaced as "no contract-valid output after 2 attempts", which hid the real
  cause. The API's own error message now reaches the operator.
- **Date:** 2026-07-13 · **Version:** 0.3.1

## D-015 — Explicit UTF-8 for files; graceful degradation for consoles
- **Decision:** every `Path.write_text`/`read_text` specifies `encoding="utf-8"`
  (enforced by an AST audit test). Separately, `configure_stdio()` makes console
  output safe, degrading to ASCII equivalents where a legacy console cannot
  encode a character.
- **Reason:** LIVE BUG. On Windows, `write_text()` uses cp1252, which cannot
  encode `→` (U+2192) — reports crashed. Fixing file I/O alone was **not
  sufficient**: re-running under a legacy locale then died in `print()`, because
  the filesystem and the console are different encoders.
- **Key property:** artifacts remain full UTF-8 even when the console degrades.
  A terminal's limitations must never make the saved reports lossy.
- **Alternatives:** strip non-ASCII from all output (lossy, and £ matters in a
  cost report); set `PYTHONUTF8=1` in docs (relies on the operator).
- **Date:** 2026-07-13 · **Version:** 0.3.1

## D-016 — The quality bar, not the critic, is the real gate
- **Decision:** raise `critique_min_mean_score` to 8.0 and `critique_min_any_score`
  to 7, and make the critique prompt's verdict rule mechanical (any significant
  finding => fail).
- **Reason:** LIVE EVIDENCE. The critic returned `pass_with_notes` on 5/5 concepts
  while recording 2-4 `significant` findings on each — violating its own stated
  rule every time. It never once said `pass` or `fail`. The only revision that
  occurred in the entire validation was triggered by the config bar (5.9 < 6.0),
  not by the critic. Prompt instruction alone does not make a model adversarial;
  a threshold does.
- **Alternatives:** trust a sharper prompt (already tried in v2.0 — it failed);
  a second critic to critique the critic (expensive, unbounded).
- **Trade-offs:** an 8.0 bar with a 3-revision limit will halt runs. That is
  intended — a halt returns a human decision, which is far cheaper than shipping
  a forgettable concept. Expect first-pass approval to fall to near zero initially.
- **Date:** 2026-07-14 · **Version:** 0.4.0

## D-017 — Insight must be a tension, not a thesis
- **Decision:** Strategy v2.0 forbids emotional insights that can function as the
  film's spoken message.
- **Reason:** Strategy's insights were excellent AND completely finished — "you
  carry the heaviest meaning in medicine in the most meaning-free language."
  Handed a finished thesis, Creative had nothing to discover, so it staged the
  sentence and read it aloud. Five times. The eloquence of the brief was itself
  the cause of the creative failure.
- **Trade-offs:** briefs become less quotable and more provocative; a weak
  Creative agent may flounder without a thesis to lean on.
- **Date:** 2026-07-14 · **Version:** 0.4.0

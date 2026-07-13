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

# CinemaAI — project instructions for Claude

## Atlas behavior is frozen

**Atlas's current behavior is locked as of 2026-07-22 (Phase 6 — the agency
production workflow) and must not change.**

This covers, without limitation:
- Intent classification (conversation / knowledge / reasoning / execution routing)
- Voice pipeline: wake behavior, speech recognition handling, barge-in, self-echo rejection, TTS
- Memory-first decision policy and replay thresholds
- Agent orchestration: lead selection, collaboration sequencing, specialist handoffs
- The Phase 6 agency production workflow: Discovery → Creative Concept →
  approval gate → Production → Quality Review → Delivery (`project.py`,
  `agency.py`, and the staged methods in `orchestrator.py`) — this is now the
  default path for a production request, replacing the single-turn Phase 5
  deliverable (`_run_deliverable`, kept intact but no longer called by default)
- `VITE_ORCHESTRATOR=backend` as the default orchestrator (see `docs/Atlas.md`)
- The Local Identity Layer (`identity.py`) and its resolution patterns
- Prompt composition and Atlas's persona/voice rules
- Response streaming and routing logic

**Do not modify any of the above as a side effect of unrelated work.** If a
task seems to require changing Atlas's behavior, stop and confirm with the
user first — do not proceed on the assumption that it's in scope.

Bug fixes that restore documented/intended behavior (e.g., a regression) are
allowed, but must be flagged explicitly as a fix, verified against the
baseline, and confirmed before committing if there's any ambiguity about
whether the "current" behavior was itself already the fix or the bug.

Non-behavioral changes are fine without special caution: infrastructure,
tooling, dev servers, documentation, build config, and UI-only work that
doesn't touch how Atlas decides, responds, or speaks.

See `docs/Baseline_Regression_2026-07-22.md` for the pre-Phase-6 baseline and
`docs/Phase6_Agency_Workflow_2026-07-22.md` for Phase 6's own verification.

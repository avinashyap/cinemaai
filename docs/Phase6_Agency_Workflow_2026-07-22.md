# Phase 6 — CinemaAI Creative Agency Workflow

Verification record for the staged production workflow that replaces the
single-turn Phase 5 deliverable as CinemaAI's default. See `CLAUDE.md` for the
frozen-behavior policy this baseline now falls under.

## What changed

A production request ("create a launch film for...") no longer resolves in
one turn. It now runs as a `Project` (`backend/src/cinemaai/atlas/project.py`)
with an explicit stage:

```
DISCOVERY → CONCEPT_REVIEW ⇄ REVISING_CONCEPT → PRODUCTION → REVIEW → DELIVERED
```

- **Discovery** — Mercer (Strategy) and Ines (Marketing) each contribute a
  section: company/industry/competitor analysis, ICP, positioning, messaging,
  USP, brand personality, audience psychology.
- **Creative Concept** — Nova writes a structured concept (title, summary,
  story, why it works, audience, key message, emotional/visual direction,
  mood, palette, references), parsed from a labeled-block model response
  (`agency.parse_concept`) with a graceful non-crashing fallback if parsing
  finds nothing.
- **The gate** — Atlas presents the concept and stops. Nothing proceeds
  without the user. The signal is deterministic: an explicit `projectAction`
  ("approve" / "request_changes") from a UI button always wins; free text
  falls back to keyword detection (`_APPROVE_RE` / `_REVISE_RE` in
  `orchestrator.py`); anything that resolves to neither asks a clarifying
  question rather than guessing.
- **Revision loop** — "Request changes" with no specifics asks what to
  change; a reply with real content (5+ words) is used as feedback directly,
  skipping the redundant round trip. Nova revises, the gate re-presents.
- **Production** — Koto generates the complete package in one combined model
  call per turn: a shot list (4–10 shots, Koto's own judgment) where each shot
  carries its ChatGPT image prompt and Kling animation prompt together, so
  they stay consistent with each other and with continuity from the previous
  shot. Kling prompts are explicitly instructed to exclude music (ambience/
  Foley/dialogue only).
- **Quality Review** — Vale reviews continuity, production-readiness,
  creative/brand consistency, scene flow, and prompt quality. Internal —
  not a second user-facing gate.
- **Delivery** — Atlas returns and presents the full package: strategy,
  concept, storyboard/shot list, image prompts, Kling prompts, production
  notes, review notes.

`ProjectStore` keeps one project per session (in-memory). `run_turn()` checks
for a project awaiting input *before* intent classification — once a concept
is on the table, every reply is about it until resolved, regardless of how
the words would otherwise classify.

The legacy single-turn engine (`deliverable.py`, `_run_deliverable`) is
untouched and still tested directly (`test_deliverable.py`, with
`atlas.use_agency_workflow = False`); it's simply no longer the default call
site — `Atlas.use_agency_workflow` defaults to `True`.

`VITE_ORCHESTRATOR` default changed from `local` to `backend` in `.env` /
`.env.example` — without this, the browser's local `engine.js` plans every
turn and the Python Atlas (this whole workflow) is never reached. This was a
deliberate, user-confirmed decision (the alternative — ship Phase 6 backend-
only, reachable via manual API calls — was explicitly declined).

`AtlasOS.jsx` had a real plumbing gap fixed as part of this: `request.sessionId`
was read by `AtlasProvider` but never populated by `composePrompt()`, so
multi-turn state (memory continuity, and now project state) could never
resume correctly in the live app. Fixed via a new shared `frontend/src/session.js`
(`getSessionId()`), used by both `AtlasOS.jsx` and the new presentation
component. This is a bug fix restoring intended plumbing, not a behavior
change to Atlas's decisions or voice.

## New files

- `backend/src/cinemaai/atlas/project.py` — `Stage`, `StrategySection`,
  `CreativeConcept`, `Shot`, `ProductionPackage`, `Project`, `ProjectStore`.
- `backend/src/cinemaai/atlas/agency.py` — prompt composers and tolerant
  parsers for every stage, each with a real-prose fallback (never crashes,
  never leaves a blank section).
- `backend/tests/test_agency.py` — 11 tests: data model shapes, parser
  correctness and fallback behavior, the full multi-turn lifecycle (gate →
  ambiguous clarification → revise-then-feedback loop → approve → production
  → review → delivery), and the deterministic button-vs-text-guessing
  precedence.
- `frontend/src/AgencyProjectPresentation.jsx` — the concept gate (Approve /
  Request Changes buttons, feedback input) and the final delivery view
  (strategy, concept fields, shot cards with both prompts, production notes,
  Vale's review). Mirrors `DeliverablePresentation.jsx`'s visual language and
  reuses its `Body`/`inline` renderers and color constants.
- `frontend/src/session.js` — the shared per-tab session id.

## Verification

**Automated**: 357/357 backend tests pass (346 pre-Phase-6 + 11 new), `npm run
build` (eslint + vite build) clean, no new warnings.

**Live, end-to-end, against the real OpenAI provider** (not a mock):
1. Brief → discovery (Mercer + Ines, real analysis) → concept (Nova, all 11
   fields populated, `fallback: false`) → gate. Verified via direct API call.
2. Single-message revision ("I like the direction but change the tone to be
   more energetic") → concept regenerated with the new tone in one turn,
   `revision: 1`, no redundant clarifying question. This is the one bug found
   and fixed during verification (see below).
3. Approve → production (7 shots, each with a distinct image + Kling prompt,
   Kling prompts correctly music-free) → Vale's review → delivered.
4. Same flow repeated end-to-end **in the browser** (not just curl): a real
   brief through the running frontend/backend, clicking the actual "Approve
   Concept" button, confirmed the presentation transitioned from "Awaiting
   Approval" to "Delivered" with rendered shot cards.

**Bug found and fixed during verification**: a user stating their revision
feedback in the same message as the "change it" cue (very much the expected
real usage — "looks good but make it more energetic") was being treated as a
bare revise signal, asking a redundant "what would you like changed?" instead
of using the feedback already given. Fixed by checking for substantive
content (5+ words) alongside the revise cue in `orchestrator.py`'s
`_continue_agency_project`; re-verified live after the fix.

**Known limitation**: `ProjectStore` is in-memory — a server restart loses any
project mid-flight (same limitation the rest of Atlas's session state already
has). Not addressed here; a future durable-persistence pass would extend
`MemoryManager` rather than `ProjectStore` growing its own storage.

# Agent Specifications — Milestone 2

All agents share one runtime (`agents/base.py`): prompt render → provider call →
contract validation → retry-or-fail → trace + ledger. Behavior lives in the
versioned prompt; code owns validation and flow only.

## research (`v1.0`, MEDIUM, temp 0.3)

- **Mission:** produce the Research Dossier that everything downstream depends on.
- **Input:** `ClientBrief` + `EvidencePack` (from `ResearchService`).
- **Output:** `ResearchDossier` — company, product, market, positioning, existing
  advertising, competitors, audiences, emotional opportunities, findings,
  open questions, confidence.
- **Guarantee:** never fabricates a citation. Enforced at prompt, contract and
  guard level (see `Knowledge_Architecture.md`).
- **Gate:** min competitors, min emotional opportunities, min dossier confidence.

## strategy (`v1.1`, LARGE, temp 0.6)

- **Mission:** lock positioning; author the creative brief.
- **Input:** `ResearchDossier` (not the raw brief — the v1.1 change).
- **Output:** `StrategyOutput` — positioning, messaging, campaign metric,
  creative brief, `dossier_dependencies`, confidence.
- **Gate:** non-empty positioning / emotional insight / named metric; ≥5 clichés.

## creative (`v1.0`, LARGE, temp 0.9)

- **Mission:** one strong concept rooted in one human truth.
- **Input:** creative brief, positioning, clichés, emotional opportunities,
  and (on revision) the blocking critique findings.
- **Output:** `CreativeOutput` — concept, rationale, prediction gap, script,
  storyboard, visual language, confidence.
- **Discipline:** the prediction gap must be structural — a twist that could be
  removed without weakening the message fails critique.

## critique (`v1.0`, LARGE, temp 0.2)

- **Mission:** adversarial review with fresh context. Judges; never rewrites.
- **Input:** the submitted concept + the brief it was written against.
- **Output:** `CritiqueOutput` — recommendation, findings (criterion, severity,
  quoted specific, required fix), CMO test, confidence.
- **Rule:** structural and significant findings block the gate; cosmetic do not.

## Replaceability

Swapping an agent = a new subclass with a `name` + `payload_model`, plus
`prompts/<name>/vX.Y.md`. Swapping an agent's *model* is a config edit. Swapping
the *vendor* behind every agent is a one-line config edit.

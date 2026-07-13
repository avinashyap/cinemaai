# Agent Specifications — Milestone 2

All agents share one runtime (`agents/base.py`): prompt render → provider call →
contract validation → retry-or-fail → trace + ledger. Behavior lives in the
versioned prompt; code owns validation and flow only.

## research_plan (`v1.0`, MEDIUM, temp 0.4) — M3.0

- **Mission:** decide what the agent does not know, and design the searches that
  would close those gaps. No template.
- **Output:** `ResearchPlan` — known-from-brief, prioritised gaps
  (critical/important/nice_to_have), targeted queries, and a stop condition.
- **Runs even when search is disabled:** the gaps become open questions, and the
  operator learns exactly what enabling search would buy them.

## research_assess (`v1.0`, MEDIUM, temp 0.2) — M3.0

- **Mission:** judge source credibility and decide whether the evidence suffices.
- **Output:** `ResearchAssessment` — per-source credibility
  (primary/reputable/secondary/unreliable), a sufficiency verdict, remaining
  gaps, and reformulated follow-up queries.
- **Loop:** re-searches while `sufficient: false`, bounded by
  `research.max_rounds`. Follow-ups must differ from queries that already failed.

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

## critique (`v2.0`, LARGE, temp 0.2)

- **Mission:** independent adversarial review with fresh context. Challenges
  ideas; never rewrites them.
- **Input:** the submitted concept + the brief it was written against.
- **Output:** `CritiqueOutput` — recommendation, findings (criterion, severity,
  quoted specific, required fix), **nine-dimension scorecard**, CMO test,
  confidence.
- **Scorecard (0–10; 5 = competent, 9–10 rare):** originality, emotional impact,
  brand alignment, strategic accuracy, clarity, memorability, differentiation,
  story strength, execution risk.
- **Stance (v2.0):** the prompt states explicitly that a high approval rate is
  not evidence of good work, and that rejecting a strong concept to appear
  rigorous is an equal and opposite failure.
- **Rules:** structural and significant findings block the gate; cosmetic do not.
  Independently, the orchestrator enforces
  `thresholds.critique_min_mean_score` / `critique_min_any_score` — so a critic
  that says "pass" while scoring 3/10 on originality is overruled (D-010).

## Replaceability

Swapping an agent = a new subclass with a `name` + `payload_model`, plus
`prompts/<name>/vX.Y.md`. Swapping an agent's *model* is a config edit. Swapping
the *vendor* behind every agent is a one-line config edit.

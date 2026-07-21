# CinemaAI — Live Validation Report

**Overall: PASS** — 5/5 briefs completed

- Started: 2026-07-14T10:44:52+00:00
- Ended: 2026-07-14T12:24:12
- Reasoning provider: `anthropic`
- Search provider: `none`
- Total cost: **£2.4995** (mean £0.4999/brief)
- Mean latency: 472.0s/brief
- Total tokens: 398,257

## Briefs

| Brief | Status | Revisions | Critique | Mean score | Dossier conf. | Cost £ | Time |
|-------|--------|-----------|----------|------------|---------------|--------|------|
| Ledgerline Series B Launch | PASS | 0 | pass_with_notes | 8.0 | 0.44 | 0.4655 | 450s |
| Kernel Runtime Launch | PASS | 1 | pass_with_notes | 8.1 | 0.42 | 0.6642 | 544s |
| Halden Security Rebrand | PASS | 0 | pass_with_notes | 8.2 | 0.44 | 0.4724 | 470s |
| Meridian Hero Film | PASS | 0 | pass_with_notes | 8.2 | 0.44 | 0.4711 | 490s |
| Bolt & Rivet Industrial | PASS | 0 | pass_with_notes | 8.2 | 0.38 | 0.4264 | 405s |

## Critique behaviour

- First-pass approval rate: **80%**
- Mean revisions per brief: 0.2
- Mean score: 8.15/10
- Verdicts: {'pass': 0, 'pass_with_notes': 5, 'fail': 0}

### Score by dimension

| Dimension | Mean |
|-----------|------|
| clarity | 7.4 |
| emotional_impact | 7.8 |
| execution_risk | 7.8 |
| originality | 7.8 |
| story_strength | 8 |
| memorability | 8.2 |
| differentiation | 8.4 |
| brand_alignment | 9 |
| strategic_accuracy | 9 |

## Research

- Mean dossier confidence: 0.424
- Runs with search enabled: 0/5
- Search queries: 0 (cache hits: 0)
- Mean credible sources/brief: 0
- Mean open questions/brief: 8

## Agent performance

| Agent | Runs | Rejected | Failed | Retries | Invalid JSON | Mean conf. | Mean latency | Cost £ |
|-------|------|----------|--------|---------|--------------|------------|--------------|--------|
| research_plan | 5 | 0 | 0 | 0 | 0 | 0.44 | 34932ms | 0.1185 |
| research_reason | 5 | 0 | 0 | 0 | 0 | 0.42 | 180593ms | 0.4932 |
| research_format | 5 | 0 | 0 | 0 | 0 | 0.42 | 92292ms | 0.1871 |
| strategy | 5 | 0 | 0 | 0 | 0 | 0.40 | 42528ms | 0.5681 |
| creative | 6 | 1 | 0 | 0 | 0 | 0.64 | 75515ms | 0.7387 |
| critique | 6 | 0 | 0 | 0 | 0 | 0.70 | 23338ms | 0.3938 |

## Prompt versions in use

- `creative` → **v2.0**
- `critique` → **v3.0**
- `research` → **v2.0**
- `research_format` → **v1.0**
- `research_plan` → **v1.0**
- `strategy` → **v2.0**

## Knowledge versions in use

- `creative_standards` → **v1.0**
- `production_standards` → **v1.0**

## Recommendations

- Mean dossier confidence is 0.42 with search disabled on some runs. Enable a SearchProvider before judging research quality — you are currently measuring model recall, not research.

## Concepts produced

### Ledgerline Series B Launch

**Positioning:** Ledgerline is the treasury platform that keeps working for you even if it stops working — because it never holds your money, it only shows you where it is. The one system whose failure cannot become your failure.

**Concept:** A vast bank vault door swings open on demand — and the treasury software's own logo, screen, servers rust and vanish behind it, while the vault stands untouched. The vendor decays; the vault does not.

*Critique: pass_with_notes · mean 8.0/10*

**Findings:**
- *cosmetic* — clarity: Shot 2 reveals inside the vault 'not gold or cash but cold clean light and floating rows of luminous, live account balances'. A first-time viewer may read the floating numbers inside the vault as another software UI element, blurring the very vendor/vault distinction the film depends on.
- *cosmetic* — originality: The bank-vault-as-safety metaphor is deeply worn in financial advertising (every bank, custody and insurance brand has used vaults). The freshness here is the inversion — the brand killing its own product — not the vault itself.

### Kernel Runtime Launch

**Positioning:** Kernel is inference infrastructure built by the people who had the bill, not by the people selling the cure — it makes the model-tier decision you would have made yourself, and lets you inspect and override every one of them.

**Concept:** A git-blame gutter where every single line is authored by the same greyed-out name — a person who no longer works here — scrolling down forever beside a file nobody dares touch.

*Critique: pass_with_notes · mean 8.11/10*

**Findings:**
- *cosmetic* — story_strength: Shots 1-5 hold the haunted-file image for a genuinely long time ('Silence holds a beat too long', 'slightly longer than comfortable'), then shots 8-9 compress the entire payoff — rewrite AND override — into two shots. The turn risks feeling rushed relative to the setup.
- *cosmetic* — clarity: The distinction the concept leans on — the gutter does NOT fill with 'Kernel', it fills with jo's logic 'now legible and annotated' — is subtle. A viewer may read shot 8 as 'the vendor rewrote my file for me' (exactly the auto-magic the concept swears off) rather than 'this is inspectable, human-authored-quality code'.

### Halden Security Rebrand

**Positioning:** Halden is the identity threat detection company that treats the CISO as the most intelligent person in the transaction — catching the attacker who is already logged in, without ever making the buyer the villain of the story.

**Concept:** A single line of an access log — normal in every visible way — is reconstructed in physical space as a man calmly sitting down at your desk, in your chair, while the log keeps insisting nothing happened.

*Critique: pass_with_notes · mean 8.22/10*

**Findings:**
- *cosmetic* — clarity: In Shot 6 the two anomalies are 'he lowers into the chair leading with the wrong hand; his hand travels to a shortcut position that isn't on this desk.' The 'shortcut position that isn't on this desk' is nearly impossible for a first-time viewer to read as an anomaly — there is no established 'correct' shortcut position for the audience to notice its absence.
- *cosmetic* — execution_risk: Shot 7: 'The projected word VALID inverts letter by letter across his skin into NOT YOU. On the last letter, he looks up — directly into the lens for the first time. Hold on the stare.' This is the single expressive human performance frame in an otherwise controllable set.

### Meridian Hero Film

**Positioning:** Meridian is the trial operations partner that treats the week saved as a person reached — not a line on a Gantt chart. We run the machinery of the trial as if we understand what the machinery is for.

**Concept:** A single query count on a dashboard — 847 — ticks down number by number, and each digit that falls closes a physical distance across a vast dark space between a sealed glass vial and an empty chair, until the last query resolves and the gap is gone.

*Critique: pass_with_notes · mean 8.22/10*

**Findings:**
- *cosmetic* — Emotional impact / break test: The final beat 'a coat is draped over the back... Someone is about to sit. The distance is zero.'
- *cosmetic* — Clarity: '847 OPEN' and 'CLOSED' presume the viewer maps 'open queries' to trial operations vocabulary. A C-suite re-tender sponsor in the room (per audience) may not read the term as fluently as the VP.

### Bolt & Rivet Industrial

**Positioning:** The fastener supplier that treats a delayed delivery as a career event for the person ordering it — not a line item. We do not sell reliability; we absorb the risk that lands on one named person when reliability fails.

**Concept:** A blank incident report form fills itself in, line by line, in real ink — until the field marked 'RESPONSIBLE PARTY' waits, cursor blinking, for a name — and a hand crosses it out and writes '07:50 — on order' instead.

*Critique: pass_with_notes · mean 8.22/10*

**Findings:**
- *cosmetic* — clarity: Shot 5 writes COST PER HOUR as '£' and a long dash 'deliberately no figure', while the brand's own forbidden list bans 'a specific downtime cost figure on screen'. The empty '£ —' is defensible, but a first-time viewer may read it as a form error or unfinished thought rather than an intentional withholding.
- *cosmetic* — clarity: The end super 'Keep our number on the pad' relies on the viewer having correctly parsed the notepad reveal as the payoff. Without the VO-free grammar being airtight, 'Keep our number on the pad' could read as a generic tagline rather than the literal instruction the film has just dramatised.

---

**Read the concepts.** These metrics tell you whether the machine ran; only you can tell whether the advertising is any good. Send this report back for prompt tuning.
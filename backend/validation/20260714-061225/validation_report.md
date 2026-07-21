# CinemaAI — Live Validation Report

**Overall: PASS** — 5/5 briefs completed

- Started: 2026-07-14T05:12:25+00:00
- Ended: 2026-07-14T06:39:30
- Reasoning provider: `anthropic`
- Search provider: `none`
- Total cost: **£2.0569** (mean £0.4114/brief)
- Mean latency: 325.0s/brief
- Total tokens: 258,653

## Briefs

| Brief | Status | Revisions | Critique | Mean score | Dossier conf. | Cost £ | Time |
|-------|--------|-----------|----------|------------|---------------|--------|------|
| Ledgerline Series B Launch | PASS | 0 | pass_with_notes | 6.2 | 0.42 | 0.3811 | 302s |
| Kernel Runtime Launch | PASS | 0 | pass_with_notes | 7.0 | 0.42 | 0.3675 | 297s |
| Halden Security Rebrand | PASS | 1 | pass_with_notes | 6.7 | 0.42 | 0.5838 | 436s |
| Meridian Hero Film | PASS | 0 | pass_with_notes | 6.2 | 0.42 | 0.3843 | 318s |
| Bolt & Rivet Industrial | PASS | 0 | pass_with_notes | 6.2 | 0.42 | 0.3402 | 271s |

## Critique behaviour

- First-pass approval rate: **80%**
- Mean revisions per brief: 0.2
- Mean score: 6.47/10
- Verdicts: {'pass': 0, 'pass_with_notes': 5, 'fail': 0}

### Score by dimension

| Dimension | Mean |
|-----------|------|
| execution_risk | 5.6 |
| clarity | 6 |
| differentiation | 6.2 |
| originality | 6.2 |
| brand_alignment | 6.4 |
| emotional_impact | 6.4 |
| memorability | 6.6 |
| story_strength | 6.6 |
| strategic_accuracy | 8.2 |

## Research

- Mean dossier confidence: 0.42
- Runs with search enabled: 0/5
- Search queries: 0 (cache hits: 0)
- Mean credible sources/brief: 0
- Mean open questions/brief: 8.2

## Agent performance

| Agent | Runs | Rejected | Failed | Retries | Invalid JSON | Mean conf. | Mean latency | Cost £ |
|-------|------|----------|--------|---------|--------------|------------|--------------|--------|
| research_plan | 5 | 0 | 0 | 0 | 0 | 0.44 | 35150ms | 0.1188 |
| research | 5 | 0 | 0 | 0 | 0 | 0.42 | 135055ms | 0.4251 |
| strategy | 5 | 0 | 0 | 0 | 0 | 0.41 | 39488ms | 0.5107 |
| creative | 6 | 1 | 0 | 0 | 0 | 0.80 | 61962ms | 0.5891 |
| critique | 6 | 0 | 0 | 1 | 0 | 0.65 | 32661ms | 0.4131 |

## Prompt versions in use

- `creative` → **v1.0**
- `critique` → **v2.0**
- `research` → **v1.0**
- `research_plan` → **v1.0**
- `strategy` → **v1.1**

## Knowledge versions in use

- `creative_standards` → **v1.0**
- `production_standards` → **v1.0**

## Recommendations

- Weakest creative dimension: 'execution_risk' at 5.6/10 across briefs. This is a CREATIVE prompt problem, not a critique one — address it in creative/vX.Y.md.
- Mean dossier confidence is 0.42 with search disabled on some runs. Enable a SearchProvider before judging research quality — you are currently measuring model recall, not research.

## Concepts produced

### Ledgerline Series B Launch

**Positioning:** For the mid-market CFO who is personally accountable for cash, Ledgerline is the treasury platform whose numbers arrive board-ready — so the CFO walks into the room as the authority, not the translator.

**Concept:** The room goes quiet — and this time, they're waiting for you to speak.

*Critique: pass_with_notes · mean 6.22/10*

**Findings:**
- *significant* — clarity: Shot 4: 'The CFO alone earlier — a quiet office, spreadsheet on paper beside a laptop, chosen deliberately.' plus Shot 6/8 which reframe the boardroom scene.
- *significant* — brand_alignment: The entire film 'never shows the product' and the closing card reads 'Ledgerline. Board-ready. And here to stay.' The trust proxy is '[Lead Investor] just backed Ledgerline.'
- *cosmetic* — originality: 'A boardroom, late light. A CFO stands at the head of the table' with a measured low VO and cello.
- *cosmetic* — strategic_accuracy: Shot 6 uses 'A second, older figure at the table — the trust anchor standing in for the institutional investor's judgement.' Shot 7 shows 'the named lead investor's name appears as a restrained lower-third.'

### Kernel Runtime Launch

**Positioning:** Kernel is the inference runtime that treats your bill — not your throughput — as the number worth optimising, built by engineers who watched their own bill go insane.

**Concept:** The film that refuses to sell you anything — it just shows you the bill you already have, admits it was ours too, and points at the code.

*Critique: pass_with_notes · mean 7.0/10*

**Findings:**
- *significant* — execution_risk: Shots 6,7,8 are placeholders pending client-supplied real assets (install string, routing logic, cost figure) and must NOT be fabricated in generation — composite real captures. Cannot be finalled until client supplies the three real assets named in the brief.
- *significant* — clarity: [0:30] The same trace from before, now with Kernel routing live: requests being sorted to the tier they actually need — and ONE request visibly escalating back up to top-tier because the signal logic said it needed it. The failure/edge case stays on screen.
- *cosmetic* — originality: The refusal-to-sell IS the positioning ... A film that treats the viewer's scepticism as correct — and hands them the means to verify.

### Halden Security Rebrand

**Positioning:** For the CISO who is done being scared into buying, Halden is the identity threat detection vendor that treats you as the expert you are — showing you exactly what your authenticated identities are doing, without drama, condescension, or noise.

**Concept:** The one it caught looked exactly like the ones it let through — and Halden knew the difference.

*Critique: pass_with_notes · mean 6.67/10*

**Findings:**
- *significant* — emotional_impact: The CISO reaches out, closes the laptop lid — the office lights hold. One breath out. / 'Relief — the burden set down, carried by the exhale the viewer mirrors.'
- *significant* — clarity: [SCREEN] 02:15 — REVIEW. Token replayed from a session issued 40 min earlier in a different city. Behaviour does not match Reyes. Not her.
- *cosmetic* — differentiation: 'Halden is the only security vendor that has never once made me feel stupid.'
- *cosmetic* — execution_risk: the resolution is that the room light never spikes or reddens ... The absence of alarm-lighting is the emotional payload

### Meridian Hero Film

**Positioning:** Meridian is the clinical trial operations platform built on the belief that operational precision is a form of care — because every week saved in coordination is a week sooner a patient reaches treatment.

**Concept:** The Sentence You Stopped Saying — a clinical ops leader recites her work in the flat, safe language of the audit, until Meridian finishes the sentence her industry taught her to leave unfinished: the weeks you save are someone's weeks.

*Critique: pass_with_notes · mean 6.22/10*

**Findings:**
- *significant* — originality: 'The weeks you save are someone's weeks.' — the 'restore the unfinished sentence' device and the 'operational language reveals hidden care' move are elegant but not unprecedented; the 'small unglamorous work is secretly meaningful' angle is a recognisable emotional B2B register (Google, IBM 'the people behind', numerous healthcare-adjacent films that reframe metrics as lives).
- *significant* — clarity: 'The weeks you save are someone's weeks.' delivered with no patient on screen, no swell, and the film's deliberate refusal to explain. The entire product claim rests on the viewer completing the logic 'weeks saved in coordination = weeks sooner to treatment' unaided.
- *significant* — brand_alignment: 'Meridian was built by people who say the whole sentence.' and 'Meridian. Operational precision is a form of care.' — the brand does not appear until the final two lines; the entire preceding 70 seconds is a category-agnostic meditation that a competitor (Veeva, Medidata, IQVIA) could run unchanged by swapping the end card.
- *significant* — execution_risk: AI-generation continuity across 9 shots of ONE consistent 45-55 woman (face, glasses, wardrobe, meeting room, window office) plus 'lip-read close-up of the practitioner saying it' (Shot 4) and 'looks directly toward camera' (Shot 8) — sustained facial identity and believable under-performed micro-expression are exactly where current AI video pipelines break.
- *cosmetic* — emotional_impact: 'grief surfacing' (Shot 6 feeling) and 'The break in the practised voice' — the film asks a deliberately under-performed VO to nonetheless carry 'grief' on a single restored line.

### Bolt & Rivet Industrial

**Positioning:** For the procurement manager whose job is to make sure the line never stops, Bolt & Rivet is the fastener supplier that understands the whole thing is held together by the smallest part — and treats it that way.

**Concept:** The Name That Never Comes Up — a film about the day nothing went wrong, told from inside the one man who made sure of it.

*Critique: pass_with_notes · mean 6.22/10*

**Findings:**
- *significant* — brand_alignment: "There's one supplier who knows the smallest part is the one nobody sees — until it's gone. So they treat it that way."
- *cosmetic* — originality: "the day nothing went wrong, told from inside the one man who made sure of it."
- *significant* — emotional_impact: "That nod means we didn't stop today. That's the whole prize."
- *significant* — execution_risk: "Anchor character consistency on one mid-40s procurement manager (worn practical clothing, no suit) across shots 1-8."
- *cosmetic* — clarity: "SUPER: BOLT & RIVET. The name you want on the other end of the line." ... "Because your name never comes up."

---

**Read the concepts.** These metrics tell you whether the machine ran; only you can tell whether the advertising is any good. Send this report back for prompt tuning.
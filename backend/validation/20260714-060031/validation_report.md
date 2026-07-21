# CinemaAI — Live Validation Report

**Overall: PASS** — 1/1 briefs completed

- Started: 2026-07-14T05:00:31+00:00
- Ended: 2026-07-14T06:06:00
- Reasoning provider: `anthropic`
- Search provider: `none`
- Total cost: **£0.4044** (mean £0.4044/brief)
- Mean latency: 329.2s/brief
- Total tokens: 50,655

## Briefs

| Brief | Status | Revisions | Critique | Mean score | Dossier conf. | Cost £ | Time |
|-------|--------|-----------|----------|------------|---------------|--------|------|
| Ledgerline Series B Launch | PASS | 0 | pass_with_notes | 6.9 | 0.42 | 0.4044 | 329s |

## Critique behaviour

- First-pass approval rate: **100%**
- Mean revisions per brief: 0
- Mean score: 6.89/10
- Verdicts: {'pass': 0, 'pass_with_notes': 1, 'fail': 0}

### Score by dimension

| Dimension | Mean |
|-----------|------|
| clarity | 6 |
| execution_risk | 6 |
| memorability | 6 |
| differentiation | 7 |
| emotional_impact | 7 |
| originality | 7 |
| story_strength | 7 |
| brand_alignment | 8 |
| strategic_accuracy | 8 |

## Research

- Mean dossier confidence: 0.42
- Runs with search enabled: 0/1
- Search queries: 0 (cache hits: 0)
- Mean credible sources/brief: 0
- Mean open questions/brief: 7

## Agent performance

| Agent | Runs | Rejected | Failed | Retries | Invalid JSON | Mean conf. | Mean latency | Cost £ |
|-------|------|----------|--------|---------|--------------|------------|--------------|--------|
| research_plan | 1 | 0 | 0 | 0 | 0 | 0.62 | 36142ms | 0.0250 |
| research | 1 | 0 | 0 | 0 | 0 | 0.42 | 142283ms | 0.0929 |
| strategy | 1 | 0 | 0 | 0 | 0 | 0.40 | 44235ms | 0.1094 |
| creative | 1 | 0 | 0 | 0 | 0 | 0.79 | 74327ms | 0.1067 |
| critique | 1 | 0 | 0 | 0 | 0 | 0.72 | 32098ms | 0.0705 |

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

- CRITIQUE MAY BE RUBBER-STAMPING: 100% of concepts passed on the first attempt. Read the findings — if they are thin or cosmetic-only, sharpen critique/vX.Y.md, raise thresholds.critique_min_mean_score, or lower its temperature.
- Mean dossier confidence is 0.42 with search disabled on some runs. Enable a SearchProvider before judging research quality — you are currently measuring model recall, not research.

## Concepts produced

### Ledgerline Series B Launch

**Positioning:** Ledgerline is the treasury platform built to be handed to your board without explanation — institutional by design, not by size — so the CFO who chooses it looks prudent, not adventurous.

**Concept:** The Underwriting — a CFO scrutinises Ledgerline the way she scrutinises a bank, and the Series B is the receipt that lets her stop performing certainty and finally have it.

*Critique: pass_with_notes · mean 6.89/10*

**Findings:**
- *significant* — clarity: The Series B enters her file not as celebration but as evidence: a dated, stamped term entered onto the assessment page beside 'financial standing'. She checks it against a written standard in the margin.
- *significant* — memorability: Clean end frame on paper-white ... reads like a memo, not an ad. Silence, then a single soft resolve. No swell.
- *cosmetic* — differentiation: Institutional by design, not by size. LEDGERLINE. The treasury platform you can hand to your board without explanation.
- *cosmetic* — execution_risk: Casting: a credible 45-55 CFO whose stillness reads as controlled, not calm ... her reflection no longer watching itself.

---

**Read the concepts.** These metrics tell you whether the machine ran; only you can tell whether the advertising is any good. Send this report back for prompt tuning.
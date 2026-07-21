# CinemaAI — Live Validation Report

**Overall: FAIL** — 3/5 briefs completed

- Started: 2026-07-14T06:12:16+00:00
- Ended: 2026-07-14T07:47:26
- Reasoning provider: `anthropic`
- Search provider: `none`
- Total cost: **£1.8595** (mean £0.3719/brief)
- Mean latency: 439.9s/brief
- Total tokens: 248,633

## Briefs

| Brief | Status | Revisions | Critique | Mean score | Dossier conf. | Cost £ | Time |
|-------|--------|-----------|----------|------------|---------------|--------|------|
| Ledgerline Series B Launch | HALT | 0 | — | — | — | 0.1375 | 397s |
| Kernel Runtime Launch | PASS | 0 | pass_with_notes | 8.1 | 0.38 | 0.4373 | 354s |
| Halden Security Rebrand | HALT | 0 | — | — | — | 0.2484 | 393s |
| Meridian Hero Film | PASS | 1 | pass_with_notes | 8.2 | 0.52 | 0.6387 | 653s |
| Bolt & Rivet Industrial | PASS | 0 | pass_with_notes | 8.2 | 0.38 | 0.3976 | 313s |

## Critique behaviour

- First-pass approval rate: **67%**
- Mean revisions per brief: 0.33
- Mean score: 8.18/10
- Verdicts: {'pass': 0, 'pass_with_notes': 3, 'fail': 0}

### Score by dimension

| Dimension | Mean |
|-----------|------|
| execution_risk | 7.33 |
| clarity | 8 |
| differentiation | 8 |
| emotional_impact | 8 |
| originality | 8 |
| story_strength | 8 |
| brand_alignment | 8.33 |
| memorability | 9 |
| strategic_accuracy | 9 |

## Research

- Mean dossier confidence: 0.427
- Runs with search enabled: 0/5
- Search queries: 0 (cache hits: 0)
- Mean credible sources/brief: 0
- Mean open questions/brief: 8.33

## Agent performance

| Agent | Runs | Rejected | Failed | Retries | Invalid JSON | Mean conf. | Mean latency | Cost £ |
|-------|------|----------|--------|---------|--------------|------------|--------------|--------|
| research_plan | 5 | 0 | 0 | 0 | 0 | 0.49 | 35887ms | 0.1220 |
| research | 5 | 0 | 2 | 3 | 2 | 0.43 | 276590ms | 0.6351 |
| strategy | 3 | 0 | 0 | 0 | 0 | 0.42 | 46672ms | 0.3473 |
| creative | 4 | 1 | 0 | 0 | 0 | 0.70 | 77002ms | 0.4930 |
| critique | 4 | 0 | 0 | 0 | 0 | 0.71 | 24375ms | 0.2621 |

## Prompt versions in use

- `creative` → **v2.0**
- `critique` → **v3.0**
- `research` → **v2.0**
- `research_plan` → **v1.0**
- `strategy` → **v2.0**

## Knowledge versions in use

- `creative_standards` → **v1.0**
- `production_standards` → **v1.0**

## Recommendations

- Mean dossier confidence is 0.43 with search disabled on some runs. Enable a SearchProvider before judging research quality — you are currently measuring model recall, not research.
- 'research' returned invalid JSON 2 time(s) (retry rate 0.6). Tighten the output instruction in research/vX.Y.md or lower its temperature.
- 'research' FAILED 2 time(s) — it could not produce a valid output within its retry budget. This is the highest-priority prompt fix.
- HALT — Ledgerline Series B Launch: research: no contract-valid output after 2 attempts — The read operation timed out
- HALT — Halden Security Rebrand: research: no contract-valid output after 2 attempts — unterminated JSON object in model output

## Failure detail

### Ledgerline Series B Launch

```
research: no contract-valid output after 2 attempts — The read operation timed out
```
Artifacts: `validation\20260714-071216\runs\ledgerline-series-b-launch-1784009536`

### Halden Security Rebrand

```
research: no contract-valid output after 2 attempts — unterminated JSON object in model output
```
Artifacts: `validation\20260714-071216\runs\halden-security-rebrand-1784010287`


## Concepts produced

### Kernel Runtime Launch

**Positioning:** Kernel is the inference runtime that assumes you will not believe it — so it is built to be verified rather than trusted: open to read, one line to try, one number to check against your own bill.

**Concept:** A single load-bearing wall built entirely from one engineer's handwritten routing script — every line a brick — that he has to keep patching by hand while it holds up the whole building above him.

*Critique: pass_with_notes · mean 8.11/10*

**Findings:**
- *cosmetic* — clarity: Shot 3: 'it resolves not as a wall but as a single load-bearing column/pier. Above and around it, a full working floor — dozens of people at standing desks... the entire structure's weight visibly resting on his lattice.' The load-bearing metaphor risks reading as literal-but-implausible architecture (a code lattice holding up a modern open-plan office) that a hostile engineer — the exact target — may find silly rather than resonant on first viewing.
- *cosmetic* — differentiation: The 'person trapped by / entombed inside the thing they built' image (shot 6, 'no door on his side of the wall') has precedent — the walled-in craftsman is a known literary/visual trope (Poe's Cask of Amontillado lineage, and 'you built your own prison' is a recognisable ad beat).

### Meridian Hero Film

**Positioning:** Meridian is the only clinical trial operations partner that treats the time it saves as the point — because in every trial, time is a person waiting. Everyone else sells reliability as the destination. We treat reliability as the price of entry, and the weeks it buys back as the reason.

**Concept:** A wall of identical wall-clocks, all running — except one, which has stopped; a hand reaches past all the working ones to check the dead one first.

*Critique: pass_with_notes · mean 8.22/10*

**Findings:**
- *cosmetic* — brand_reinforcement / strategic_precision: The endcard reads 'Reliability is the price of entry.' / 'The weeks are the point.' / Meridian. The visual delivers 'time given back to everyone else,' but the brief's most dangerous instruction is: 'Do not resolve that gap for the audience... Build from THAT, not from a line about patients waiting.' The two-line super comes close to explaining the reversal the image already made.
- *cosmetic* — execution_risk: Shot 6 requires 'hundreds of hands moving as one' in perfect synchronized leap while the single dead clock stays frozen. AI generation of mass-identical-element unison motion with one deliberate exception held frozen is the single hardest continuity ask in the film.

### Bolt & Rivet Industrial

**Positioning:** Bolt & Rivet is not in the business of selling fasteners. It is in the business of making sure the person who chose the supplier never has to explain why the line stopped.

**Concept:** A single loose bolt, filmed like the most valuable object on earth — carried on a red velvet cushion, escorted, insured, mourned — while everything it was actually holding together waits, unmoving, in the background.

*Critique: pass_with_notes · mean 8.22/10*

**Findings:**
- *cosmetic* — originality: The 'ordinary object treated as priceless treasure' device — auction house, velvet cushion, white gloves, reverent reveal — is a known comic/dramatic structure (e.g. IKEA's lamp reframing, various 'this is more valuable than you think' spots, luxury-parody ads). The bolt-on-a-cushion is fresh in this category but the grammar itself is borrowed.
- *cosmetic* — clarity: The closing line 'We'd rather be the reason nobody noticed.' is a strong strategic idea but arrives cold after a film about a stopped, mourned, ceremonially-handled line — i.e. a film in which everyone very much DID notice. The tagline's meaning ('invisible when we succeed') slightly contradicts the film's staged spectacle of consequence.

---

**Read the concepts.** These metrics tell you whether the machine ran; only you can tell whether the advertising is any good. Send this report back for prompt tuning.
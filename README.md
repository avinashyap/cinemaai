# CinemaAI OS

Production-grade AI reasoning pipeline for cinematic advertising concepts.

**Current pipeline:**
`Client Brief → Adaptive Research → Marketing Strategy → Executive Creative Director ⇄ Creative Critique → Approved Concept`

## Design guarantees

- **Model-agnostic.** Five frozen provider interfaces (Reasoning, Image,
  Embedding, Search, Storage). `providers/factory.py` is the only vendor-aware
  module; a test asserts no vendor name appears in the orchestrator or agent
  runtime. Swapping vendors is a config edit.
- **No fabricated citations.** Enforced at three layers — prompt, contract
  validator, and a guard that cross-checks every cited URL against what the
  SearchProvider actually returned. A hallucinated source halts the run.
- **Search disabled by default.** `search.provider: none`; the Research Agent
  degrades to brief + documents + user sources + internal knowledge, and says so
  in its confidence score and open questions.
- **Fully observable.** Every run produces an execution trace (agent, timings,
  retries, confidence, tokens, cost, model, prompt version + content hash,
  artifact, approval status), per-agent metrics, and a cost ledger.
- **Nothing hard-coded.** Models, temperatures, retry limits, gate thresholds,
  budgets, provider selection and prompt versions all live in configuration.
- **Halts preserve everything.** A failed gate writes all artifacts and the
  trace before raising — a halt is a human decision point, not data loss.
- **Adaptive research.** The Research Agent plans its own searches, judges source
  credibility, and decides when the evidence is sufficient. No fixed templates.
- **The critic has teeth.** Nine-dimension scorecard plus a quality bar enforced
  *independently of the critic's own verdict* — a critique that says "pass" while
  scoring 3/10 on originality is overruled.
- **Standards are versioned knowledge, not code.** Creative and Production
  standards are ingested verbatim; updating them means dropping in a new version.

## Quick start

```bash
pip install -e ".[dev]"
pytest                                          # 79 tests, fully offline, no cost

python -m cinemaai.cli run --brief examples/brief_orbit.yaml
python -m cinemaai.cli prompts                  # prompt versions in use
python -m cinemaai.cli knowledge                # standards versions in use
python -m cinemaai.cli cache                    # search cache stats
```

## Live validation

Run the full pipeline against real briefs with your own API key. See
**`docs/Live_Validation.md`** for the complete guide.

```bash
export ANTHROPIC_API_KEY="..."          # never commit; never paste into a chat

python -m cinemaai.cli validate \
    --briefs examples/live \
    --set providers.reasoning=anthropic \
    --set search.provider=tavily        # optional but recommended
```

Produces `validation/<ts>/validation_report.{md,json}` plus every artifact,
trace, metric and cost for all five briefs. Expect roughly £2–6 for the set.

Live providers:

```bash
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY
export TAVILY_API_KEY=...      # optional; search stays off unless enabled

python -m cinemaai.cli run --brief examples/brief_orbit.yaml \
    --set providers.reasoning=anthropic \
    --set search.provider=tavily
```

## Run output

```
runs/<slug>-<ts>/
  artifacts/      00_client_brief · 01_research_dossier · 02_marketing_strategy
                  03_creative_concept · 04_creative_critique · 05_approved_concept
                  (plus every rejected attempt, _a0/_a1)
  observability/  execution_trace.json · execution_trace.md
                  agent_metrics.json  · cost_ledger.json
```

## Documentation

`docs/` — Architecture · Agent_Specifications · API · Knowledge_Architecture ·
Workflow · Configuration · Decisions · Changelog

## Milestones

- [x] **M1** — contracts, config, cost ledger, orchestrator, offline end-to-end
- [x] **M2** — provider abstraction, Research Agent + SearchProvider, reasoning
      pipeline through Approved Concept, traces, metrics, prompt versioning
- [x] **M3.0** — validation harness, adaptive research, critique scorecard,
      cache TTL, knowledge system
- [ ] **M3.1** — prompt tuning against live validation results
- [ ] **M3.2** — Story Architect + story validation
- [ ] **M4** — Image Director, image generation, Visual QA
- [ ] **M5** — final storyboard assembly and hardening

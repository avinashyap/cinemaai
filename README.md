# CinemaAI OS

Production-grade AI reasoning pipeline for cinematic advertising concepts.

**Milestone 2 pipeline:**
`Client Brief → Research → Marketing Strategy → Executive Creative Director ⇄ Creative Critique → Approved Concept`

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

## Quick start

```bash
pip install -e ".[dev]"
pytest                                              # 46 tests, fully offline

python -m cinemaai.cli run --brief examples/brief_orbit.yaml
python -m cinemaai.cli prompts                      # prompt versions in use
```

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
- [ ] **M3** — Story Architect
- [ ] **M4** — Image Director, image generation, Visual QA
- [ ] **M5** — final storyboard assembly and hardening

# CinemaAI Pipeline

The CinemaAI creative pipeline MVP: **Brief → Strategy → Creative ⇄ Critique →
Story Architect → Image Director → Image Generation ⇄ Visual QA → Final
Storyboard.**

Implements the frozen contracts from `CinemaAI_Agent_Specifications_v1.md`
(envelope + per-agent payloads as Pydantic schemas). Sales, CRM, billing and
other business operations are deferred until this core pipeline is validated.

## Design guarantees

- **No hard-coded limits.** Iteration caps, confidence thresholds, budgets,
  model tiers, and pricing all live in `config/*.yaml`. `config/local.yaml`
  (gitignored) overrides anything locally.
- **Loop guards everywhere.** Creative⇄Critique and Generation⇄QA loops halt
  or escalate at configured limits — never spin. QA exhaustion flags the shot
  for human review and completes the run; Critique exhaustion halts with
  artifacts preserved.
- **Every model call costed.** `CostLedger` records tokens/images and £/$ per
  call; `costs.json` lands in every run directory. Budget enforcement is
  configurable (`budget.enforce`): warn-and-continue by default, hard-stop
  when enabled.
- **Provider-agnostic agents.** Domain behavior lives in editable prompt
  templates (`src/cinemaai/agents/prompts/`); code owns only validation and
  flow. Mock providers make the whole pipeline run offline and deterministic.

## Quick start

```bash
pip install -e ".[dev]"
pytest                                   # 13 tests, all offline

# offline dry run (mock providers, deterministic fixtures)
python -m cinemaai.cli run --brief examples/brief_orbit.yaml --mock

# live run (Milestones 2–5 wiring)
export ANTHROPIC_API_KEY=...             # LLM agents
export EACHLABS_API_KEY=... GPT_IMAGE_ENDPOINT=...   # image generation
python -m cinemaai.cli run --brief examples/brief_orbit.yaml
```

Run artifacts land in `runs/<slug>-<ts>/`: numbered per-stage deliverables,
generated images with prompt sidecars, `storyboard.md`, `costs.json`,
`run_log.json`.

## Layout

```
config/            default.yaml (limits/thresholds/budget/tiers) · pricing.yaml
src/cinemaai/
  contracts/       frozen envelope + payload schemas
  core/            config · cost ledger · LLM providers · image providers
  agents/          runtime base · roster · prompts/*.md
  orchestrator/    pipeline graph, gates, loop guards
  cli.py
tests/             fixtures (double as dry-run data) + suite
```

## Milestones

- [x] **M1** — foundation: contracts, config, ledger, providers, orchestrator,
      offline end-to-end
- [ ] **M2** — Strategy + Creative + Critique live on the Anthropic API
- [ ] **M3** — Story Architect integration hardening (EKG/beat validation on real output)
- [ ] **M4** — GPT-Image adapter verified live + Visual QA on real images (vision input)
- [ ] **M5** — final assembly polish, cost report, real-brief acceptance run

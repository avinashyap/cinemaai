# Configuration

`config/default.yaml` is the single source of every tunable value.
`config/local.yaml` (gitignored) is deep-merged over it. `--set key=value`
overrides any key at the command line. **Nothing is hard-coded in source.**

## Providers

```yaml
providers:
  reasoning: mock      # mock | anthropic | openai
  image: mock          # mock | gpt_image      (M4)
  embedding: mock      # mock                  (unused in M2)
  storage: local       # local | memory
```

## Search — disabled by default

```yaml
search:
  provider: none       # none | tavily | brave | static
  limits:
    max_queries: 6
    max_results_per_query: 5
    max_pages: 30
    max_cost_usd: 1.00     # 0 disables the ceiling
    timeout_s: 20.0
    retries: 1
    retry_backoff_s: 1.0
  cache:
    enabled: true          # per-project; a repeated query costs nothing
```

With `provider: none` the Research Agent degrades to client brief + uploaded
documents + user sources + internal knowledge, and never raises.

## Models, tiers and temperature

```yaml
models:
  tiers:      {TINY: ..., MEDIUM: ..., LARGE: ...}
  agent_tiers: {research: MEDIUM, strategy: LARGE, creative: LARGE, critique: LARGE}
  temperature: {default: 0.7, research: 0.3, creative: 0.9, critique: 0.2}
  max_output_tokens: 8192
```

Temperature is per-agent by design: research should be sober (0.3), creative
should reach (0.9), critique should be consistent between runs (0.2).

## Prompt versions

```yaml
prompts:
  root: "src/cinemaai/agents/prompts"
  default_version: null      # null -> highest version on disk
  versions:
    strategy: null           # or "v1.0" to pin
```

## Iteration limits and thresholds

```yaml
iteration_limits:
  critique_revisions: 2      # creative revisions before halt
  same_tier_retries: 1       # invalid-JSON retries per agent call

thresholds:
  critique_pass: pass_with_notes   # pass | pass_with_notes
  min_dossier_confidence: 0.0      # 0 = off
  min_competitors: 2
  min_emotional_opportunities: 1
  min_storyboard_shots: 8
```

## Budget

```yaml
budget:
  enforce: false       # false -> warn and continue; true -> raise BudgetExceeded
  max_run_gbp: 25.00
  warn_at_fraction: 0.8
  usd_to_gbp: 0.79
```

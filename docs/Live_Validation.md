# Running Live Validation

You run this locally with your own API key. **Never paste a key into a chat.**

## 1. Set your key in the environment

```bash
export ANTHROPIC_API_KEY="sk-ant-..."      # never commit; never paste in chat
```

Optionally, for real research (recommended — see step 3):

```bash
export TAVILY_API_KEY="tvly-..."           # or BRAVE_API_KEY
```

## 2. Install and confirm the machinery works offline

```bash
pip install -e ".[dev]"
pytest                                      # 79 tests, no API calls, no cost
```

## 3. Run the validation

**Reasoning only (search disabled) — cheapest, validates prompts:**

```bash
python -m cinemaai.cli validate \
    --briefs examples/live \
    --set providers.reasoning=anthropic
```

**With live research (recommended) — validates the whole pipeline:**

```bash
python -m cinemaai.cli validate \
    --briefs examples/live \
    --set providers.reasoning=anthropic \
    --set search.provider=tavily
```

Without search, the Research Agent reasons from the brief and its own internal
knowledge. That is a legitimate mode, but it means you are validating *model
recall*, not *research*. The report will say so.

### Cost expectations

Five briefs, Opus-class for strategy/creative/critique and Sonnet-class for
research: **roughly £2–6 total**, depending on revision loops. Each critique
rejection triggers another creative pass, so a genuinely harsh critic costs more
— which is correct, and is the point.

To cap spend hard:

```bash
--set budget.enforce=true --set budget.max_run_gbp=2.00
```

To test cheaply first, run one brief with mid-tier models:

```bash
python -m cinemaai.cli validate \
    --briefs examples/live/02_ai_devtool_launch.yaml \
    --set providers.reasoning=anthropic \
    --set models.agent_tiers.strategy=MEDIUM \
    --set models.agent_tiers.creative=MEDIUM \
    --set models.agent_tiers.critique=MEDIUM
```

## 4. Send me the reports

```
validation/<timestamp>/
    validation_report.md      <- read this first
    validation_report.json    <- send me this
    runs/<brief>/
        artifacts/            <- every intermediate artifact
        observability/        <- traces, metrics, costs, cache stats
```

Send **`validation_report.json`** plus, ideally, the `artifacts/` directory of
any brief whose concept you found strong or weak. The JSON carries the metrics;
the artifacts carry the actual thinking, which is what I tune prompts against.

## 5. What to look for before you send it

The report's own recommendations will flag the mechanical problems. Only you can
judge these:

- **Are the concepts any good?** Read `05_approved_concept.json`. This is the
  whole point. Metrics cannot tell you this.
- **Is the critic actually adversarial?** Read the findings in
  `04_creative_critique.json`. If they are cosmetic-only and the first-pass
  approval rate is high, the critic is rubber-stamping and needs sharpening.
- **Did brief 05 (Bolt & Rivet) invent a false emotional hook?** That brief is
  deliberately hookless. If Research or Creative manufactures sentiment about
  fasteners, that is a real failure worth fixing. If it honestly reports that
  the truth is availability and reliability, the pipeline is behaving well.
- **Did Research fabricate anything?** With search enabled, every cited URL is
  cross-checked against what the provider actually returned; a fabrication halts
  the run. With search disabled, check that findings are honestly marked
  `internal_knowledge` rather than dressed up as evidence.

## Windows notes

Reports and artifacts are written as UTF-8 unconditionally, and console output
degrades safely on legacy code pages — no configuration needed. If you prefer
full Unicode in the terminal itself:

```powershell
$env:PYTHONUTF8 = "1"        # optional; improves console rendering only
```

Artifacts are always full UTF-8 regardless of console settings.

## Model configuration

Models differ in which API parameters they accept. `models.capabilities` in
`config/default.yaml` records this per model — **Opus 4.7 and 4.8 do not accept
`temperature`** (sampling parameters were removed), while Sonnet and Haiku do.
The provider consults this table and omits unsupported parameters.

If you switch to a model not listed there, add an entry:

```yaml
models:
  capabilities:
    your-new-model:
      sampling: true            # does it accept temperature/top_p/top_k?
      max_output_tokens: 64000  # its real output ceiling
```

An unlisted model falls back to `default` (sampling on, 8192 output) rather than
crashing — but if that assumption is wrong for the model, you will get a 400 with
the API's exact message, which now reaches you directly.

## Cache management

Search results cache per project with a TTL (7 days by default).

```bash
python -m cinemaai.cli cache            # stats + stale count
python -m cinemaai.cli cache --purge    # drop entries past TTL
python -m cinemaai.cli cache --clear    # drop everything
--set search.cache.force_refresh=true   # bypass the cache for one run
```

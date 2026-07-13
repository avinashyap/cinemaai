# Internal API

Milestone 2 exposes a Python API and a CLI. No HTTP service yet (deferred).

## CLI

```bash
cinemaai run --brief examples/brief_orbit.yaml
cinemaai run --brief b.yaml --set providers.reasoning=anthropic
cinemaai run --brief b.yaml --set search.provider=tavily --set search.limits.max_queries=10
cinemaai prompts                      # show available/active prompt versions
```

Exit codes: `0` completed · `2` halted at a gate (artifacts preserved) · `1` error.

## Python

```python
from cinemaai.contracts.brief import ClientBrief
from cinemaai.core.config import Config
from cinemaai.orchestrator.pipeline_m2 import M2Pipeline
from cinemaai.providers.factory import build_providers

config    = Config.load("config")
providers = build_providers(config, run_dir=Path("runs/x"))
result    = M2Pipeline(config=config, providers=providers).run(brief)

result.approved_concept   # ApprovedConcept
result.trace              # ExecutionTrace
result.ledger             # CostLedger
result.artifacts          # {stage: locator}
```

## Provider interfaces (frozen)

```python
class ReasoningProvider(ABC):
    def complete(self, *, model, system, user, max_tokens, temperature) -> ReasoningResult

class ImageProvider(ABC):
    def generate(self, *, model, prompt, negative, out_path) -> ImageResult

class EmbeddingProvider(ABC):
    def embed(self, *, model, texts) -> EmbeddingResult

class SearchProvider(ABC):
    enabled: bool
    def search(self, *, query, max_results, timeout_s) -> SearchResult

class StorageProvider(ABC):
    def write_text(self, key, content) -> str
    def write_bytes(self, key, content) -> str
    def read_text(self, key) -> str
    def exists(self, key) -> bool
```

### Registering a new provider

1. Implement the interface in `providers/<kind>.py`.
2. Add one entry to the matching registry in `providers/factory.py`.
3. Name it in config. No business-logic change; no orchestrator change.

Implementations must not retry internally — retry policy belongs to the agent
runtime (LLM) and `ResearchService` (search), so it stays configurable and
traceable.

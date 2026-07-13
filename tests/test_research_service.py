"""Search policy: limits, budget, graceful degradation, trace recording."""
from __future__ import annotations

from cinemaai.agents.research_service import ResearchService
from cinemaai.core.costs import CostLedger
from cinemaai.observability.trace import ExecutionTrace
from cinemaai.providers.search import NullSearchProvider, StaticSearchProvider
from tests import fixtures_m2 as F


def _service(config, provider):
    trace = ExecutionTrace(run_id="r", project="p")
    ledger = CostLedger(config)
    return ResearchService(config=config, provider=provider, ledger=ledger,
                           trace=trace), trace, ledger


def test_disabled_search_degrades_without_error(config):
    service, trace, _ = _service(config, NullSearchProvider())
    pack = service.gather(["query one", "query two"])
    assert pack.enabled is False
    assert pack.allowed_urls == set()
    assert "disabled" in pack.budget_note
    assert trace.search_steps == []


def test_query_budget_is_enforced(config):
    cfg = config.override("search.limits.max_queries", 2)
    service, trace, _ = _service(cfg, StaticSearchProvider(F.CANNED_SEARCH))
    pack = service.gather(["a", "b", "c", "d"])
    assert len(pack.results) == 2
    assert service.budget.exhausted_reason == "max_queries reached"
    assert len(trace.search_steps) == 2


def test_page_budget_is_enforced(config):
    cfg = config.override("search.limits.max_pages", 2)   # 2 hits per query
    service, _, _ = _service(cfg, StaticSearchProvider(F.CANNED_SEARCH))
    pack = service.gather(["a", "b", "c"])
    assert len(pack.results) == 1
    assert service.budget.exhausted_reason == "max_pages reached"


def test_cost_ceiling_is_enforced(config):
    cfg = config.override("search.limits.max_cost_usd", 0.001)
    cfg.pricing.setdefault("search", {})["static"] = 0.01
    service, _, ledger = _service(cfg, StaticSearchProvider(F.CANNED_SEARCH))
    pack = service.gather(["a", "b", "c"])
    assert len(pack.results) == 1                     # first query blew the ceiling
    assert service.budget.exhausted_reason == "max_cost_usd reached"


def test_every_search_is_traced_with_required_fields(config):
    service, trace, _ = _service(config, StaticSearchProvider(F.CANNED_SEARCH))
    service.gather(["cinemaai overview"])
    step = trace.search_steps[0]
    assert step.provider == "static"
    assert step.query == "cinemaai overview"
    assert step.result_count == 2
    assert step.cache_hit is False
    assert set(step.source_urls) == F.ALLOWED_URLS
    assert step.latency_ms >= 0
    assert step.cost_usd is not None


def test_provider_failure_is_survived_not_propagated(config):
    class ExplodingProvider(StaticSearchProvider):
        name = "exploding"

        def search(self, **kwargs):
            raise ConnectionError("upstream down")

    cfg = config.override("search.limits.retries", 1)
    service, trace, _ = _service(cfg, ExplodingProvider())
    pack = service.gather(["a"])                      # must not raise
    assert pack.results == []
    assert trace.search_steps[0].result_count == 0

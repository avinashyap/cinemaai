"""ResearchService — the only component that drives the SearchProvider.

Owns search policy: query budget, page budget, cost ceiling, timeout, retries,
trace recording. The Research Agent asks it for evidence; the orchestrator
never touches a search API. When search is disabled (`search.provider: none`)
every call returns empty and the agent degrades gracefully.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..core.config import Config
from ..core.costs import CostLedger
from ..observability.trace import ExecutionTrace
from ..providers.base import SearchProvider, SearchResult


@dataclass
class SearchBudget:
    """Live budget state for one run."""
    max_queries: int
    max_pages: int
    max_cost_usd: float
    queries_used: int = 0
    pages_used: int = 0
    cost_used_usd: float = 0.0
    exhausted_reason: str = ""

    def can_query(self) -> bool:
        if self.queries_used >= self.max_queries:
            self.exhausted_reason = "max_queries reached"
            return False
        if self.pages_used >= self.max_pages:
            self.exhausted_reason = "max_pages reached"
            return False
        if self.max_cost_usd and self.cost_used_usd >= self.max_cost_usd:
            self.exhausted_reason = "max_cost_usd reached"
            return False
        return True


@dataclass
class EvidencePack:
    """What the Research Agent receives instead of raw API access."""
    enabled: bool
    provider: str
    results: list[SearchResult] = field(default_factory=list)
    budget_note: str = ""

    @property
    def allowed_urls(self) -> set[str]:
        """The ONLY URLs the agent may cite. Anything else is fabrication."""
        return {hit.url for result in self.results for hit in result.hits}

    def as_context(self) -> list[dict]:
        return [{"query": r.query,
                 "provider": r.provider,
                 "cache_hit": r.cache_hit,
                 "hits": [{"title": h.title, "url": h.url,
                           "snippet": h.snippet[:600], "published": h.published}
                          for h in r.hits]}
                for r in self.results]


class ResearchService:
    """Executes a search plan under configured limits, recording everything."""

    def __init__(self, *, config: Config, provider: SearchProvider,
                 ledger: CostLedger, trace: ExecutionTrace) -> None:
        self._config = config
        self._provider = provider
        self._ledger = ledger
        self._trace = trace
        limits = config.get("search.limits", {})
        self._budget = SearchBudget(
            max_queries=limits.get("max_queries", 6),
            max_pages=limits.get("max_pages", 30),
            max_cost_usd=limits.get("max_cost_usd", 0.0))
        self._max_results = limits.get("max_results_per_query", 5)
        self._timeout_s = limits.get("timeout_s", 20.0)
        self._retries = limits.get("retries", 1)
        self._backoff_s = limits.get("retry_backoff_s", 1.0)

    @property
    def enabled(self) -> bool:
        return self._provider.enabled

    @property
    def budget(self) -> SearchBudget:
        return self._budget

    def gather(self, queries: list[str], *, agent: str = "research") -> EvidencePack:
        """Run a search plan. Never raises on provider failure — a failed query
        is recorded and skipped so research degrades rather than collapses."""
        if not self.enabled:
            return EvidencePack(enabled=False, provider=self._provider.name,
                                budget_note="external search disabled "
                                            "(search.provider: none)")

        results: list[SearchResult] = []
        for query in queries:
            if not self._budget.can_query():
                break
            result = self._search_with_retry(query, agent=agent)
            if result is None:
                continue
            results.append(result)
            self._budget.queries_used += 1
            self._budget.pages_used += len(result.hits)
            if not result.cache_hit:
                self._budget.cost_used_usd += self._cost_of(result)

        return EvidencePack(enabled=True, provider=self._provider.name,
                            results=results,
                            budget_note=self._budget.exhausted_reason)

    # ------------------------------------------------------------- internals
    def _search_with_retry(self, query: str, *, agent: str) -> SearchResult | None:
        for attempt in range(self._retries + 1):
            try:
                result = self._provider.search(
                    query=query, max_results=self._max_results,
                    timeout_s=self._timeout_s)
            except Exception as exc:                     # network / provider error
                if attempt >= self._retries:
                    self._trace.record_search(
                        agent=agent, provider=self._provider.name, query=query,
                        result_count=0, latency_ms=0.0, cache_hit=False,
                        source_urls=[], cost_usd=0.0)
                    return None
                time.sleep(self._backoff_s * (attempt + 1))
                continue

            cost = 0.0 if result.cache_hit else self._cost_of(result)
            if not result.cache_hit and cost:
                self._ledger.record_search(
                    agent=agent, provider=result.provider, queries=1,
                    usd_actual=cost, note=query[:80])
            self._trace.record_search(
                agent=agent, provider=result.provider, query=query,
                result_count=len(result.hits), latency_ms=result.latency_ms,
                cache_hit=result.cache_hit, source_urls=result.urls,
                cost_usd=cost)
            return result
        return None

    def _cost_of(self, result: SearchResult) -> float:
        if result.cost_usd is not None:
            return result.cost_usd
        return float(self._config.get(f"search.{result.provider}", 0.0)
                     or self._config.pricing.get("search", {})
                     .get(result.provider, 0.0))

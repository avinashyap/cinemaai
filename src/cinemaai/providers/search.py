"""SearchProvider implementations + the caching decorator.

Default is NullSearchProvider (`search.provider: none`): the Research Agent
degrades to brief/documents/user-sources/internal-knowledge and never raises.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import httpx

from .base import SearchHit, SearchProvider, SearchResult


class NullSearchProvider(SearchProvider):
    """External search disabled. Returns an empty, honest result."""

    name = "none"

    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult:
        return SearchResult(query=query, hits=[], provider=self.name)


class TavilySearchProvider(SearchProvider):
    """Tavily search API."""

    name = "tavily"
    URL = "https://api.tavily.com/search"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("TAVILY_API_KEY", "")
        if not self._api_key:
            raise RuntimeError("TAVILY_API_KEY is not set")

    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult:
        started = time.perf_counter()
        response = httpx.post(
            self.URL,
            json={"api_key": self._api_key, "query": query,
                  "max_results": max_results},
            timeout=timeout_s)
        response.raise_for_status()
        payload = response.json()
        hits = [SearchHit(title=item.get("title", ""),
                          url=item.get("url", ""),
                          snippet=item.get("content", ""),
                          published=item.get("published_date"),
                          score=item.get("score"))
                for item in payload.get("results", [])
                if item.get("url")]
        return SearchResult(query=query, hits=hits, provider=self.name,
                            latency_ms=(time.perf_counter() - started) * 1000)


class BraveSearchProvider(SearchProvider):
    """Brave Search API."""

    name = "brave"
    URL = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("BRAVE_API_KEY", "")
        if not self._api_key:
            raise RuntimeError("BRAVE_API_KEY is not set")

    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult:
        started = time.perf_counter()
        response = httpx.get(
            self.URL,
            headers={"x-subscription-token": self._api_key,
                     "accept": "application/json"},
            params={"q": query, "count": max_results},
            timeout=timeout_s)
        response.raise_for_status()
        payload = response.json()
        hits = [SearchHit(title=item.get("title", ""),
                          url=item.get("url", ""),
                          snippet=item.get("description", ""),
                          published=item.get("age"))
                for item in payload.get("web", {}).get("results", [])
                if item.get("url")]
        return SearchResult(query=query, hits=hits, provider=self.name,
                            latency_ms=(time.perf_counter() - started) * 1000)


class StaticSearchProvider(SearchProvider):
    """Deterministic provider for tests: query -> canned SearchResult."""

    name = "static"

    def __init__(self, canned: dict[str, list[dict]] | None = None) -> None:
        self._canned = canned or {}
        self.queries: list[str] = []

    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult:
        self.queries.append(query)
        raw = self._canned.get(query, self._canned.get("*", []))[:max_results]
        hits = [SearchHit(**hit) for hit in raw]
        return SearchResult(query=query, hits=hits, provider=self.name,
                            latency_ms=1.0)


class CachingSearchProvider(SearchProvider):
    """Decorator: per-project on-disk cache so a query is never paid for twice
    within a project. Wraps ANY SearchProvider (Requirement 6)."""

    def __init__(self, inner: SearchProvider, cache_dir: Path) -> None:
        self._inner = inner
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def name(self) -> str:  # type: ignore[override]
        return self._inner.name

    @property
    def enabled(self) -> bool:
        return self._inner.enabled

    def _key(self, query: str, max_results: int) -> Path:
        digest = hashlib.sha256(
            f"{self._inner.name}|{query}|{max_results}".encode()).hexdigest()[:16]
        return self._cache_dir / f"{digest}.json"

    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult:
        cache_file = self._key(query, max_results)
        if cache_file.exists():
            data = json.loads(cache_file.read_text())
            return SearchResult(
                query=data["query"],
                hits=[SearchHit(**h) for h in data["hits"]],
                provider=data["provider"],
                latency_ms=0.0,
                cost_usd=0.0,          # a cache hit costs nothing
                cache_hit=True)
        result = self._inner.search(query=query, max_results=max_results,
                                    timeout_s=timeout_s)
        cache_file.write_text(json.dumps({
            "query": result.query, "provider": result.provider,
            "hits": [h.__dict__ for h in result.hits]}, indent=2))
        return result

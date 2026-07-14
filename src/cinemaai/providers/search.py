"""SearchProvider implementations + the caching decorator.

Default is NullSearchProvider (`search.provider: none`): the Research Agent
degrades to brief/documents/user-sources/internal-knowledge and never raises.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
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


@dataclass
class CacheStats:
    """Observable cache behavior (Improvement 4)."""
    hits: int = 0
    misses: int = 0
    expired: int = 0
    forced: int = 0
    writes: int = 0

    @property
    def lookups(self) -> int:
        return self.hits + self.misses + self.expired + self.forced

    @property
    def hit_rate(self) -> float:
        return round(self.hits / self.lookups, 3) if self.lookups else 0.0

    def to_dict(self) -> dict:
        return {"hits": self.hits, "misses": self.misses,
                "expired": self.expired, "forced": self.forced,
                "writes": self.writes, "lookups": self.lookups,
                "hit_rate": self.hit_rate}


class CachingSearchProvider(SearchProvider):
    """Decorator: per-project on-disk cache with TTL and refresh control.

    A query is never paid for twice within its TTL. Entries older than the TTL
    are treated as misses and refetched — the cache never silently serves stale
    information beyond `ttl_seconds`.

    Args:
        inner: the provider being cached.
        cache_dir: per-project cache root.
        ttl_seconds: entry lifetime. 0 or None disables expiry (cache forever).
        force_refresh: bypass reads entirely and rewrite every entry.
    """

    def __init__(self, inner: SearchProvider, cache_dir: Path,
                 ttl_seconds: float | None = None,
                 force_refresh: bool = False) -> None:
        self._inner = inner
        self._cache_dir = Path(cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._ttl = ttl_seconds or 0
        self._force = force_refresh
        self.stats = CacheStats()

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

    def _age_seconds(self, entry: dict) -> float:
        return max(0.0, time.time() - entry.get("cached_at", 0.0))

    def is_expired(self, entry: dict) -> bool:
        return bool(self._ttl) and self._age_seconds(entry) > self._ttl

    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult:
        cache_file = self._key(query, max_results)

        if self._force:
            self.stats.forced += 1
        elif cache_file.exists():
            entry = json.loads(cache_file.read_text(encoding="utf-8"))
            if self.is_expired(entry):
                self.stats.expired += 1          # stale: refetch below
            else:
                self.stats.hits += 1
                return SearchResult(
                    query=entry["query"],
                    hits=[SearchHit(**h) for h in entry["hits"]],
                    provider=entry["provider"],
                    latency_ms=0.0, cost_usd=0.0, cache_hit=True)
        else:
            self.stats.misses += 1

        result = self._inner.search(query=query, max_results=max_results,
                                    timeout_s=timeout_s)
        cache_file.write_text(
            json.dumps({"query": result.query, "provider": result.provider,
                        "cached_at": time.time(),
                        "hits": [h.__dict__ for h in result.hits]}, indent=2),
            encoding="utf-8")
        self.stats.writes += 1
        return result

    # ------------------------------------------------------------ management
    def invalidate(self, query: str, max_results: int) -> bool:
        """Manual refresh: drop one entry. Returns True if it existed."""
        cache_file = self._key(query, max_results)
        if cache_file.exists():
            cache_file.unlink()
            return True
        return False

    def clear(self) -> int:
        """Manual refresh: drop the whole project cache. Returns entries removed."""
        removed = 0
        for entry in self._cache_dir.glob("*.json"):
            entry.unlink()
            removed += 1
        return removed

    def purge_expired(self) -> int:
        """Drop only entries past their TTL. Returns entries removed."""
        if not self._ttl:
            return 0
        removed = 0
        for path in self._cache_dir.glob("*.json"):
            try:
                entry = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if self.is_expired(entry):
                path.unlink()
                removed += 1
        return removed

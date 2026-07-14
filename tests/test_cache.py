"""Search cache: TTL, refresh, statistics (M3.0 Improvement 4)."""
from __future__ import annotations

import json
import time

from cinemaai.providers.search import CachingSearchProvider, StaticSearchProvider
from tests import fixtures_m2 as F


def _cached(tmp_path, **kwargs):
    inner = StaticSearchProvider(F.CANNED_SEARCH)
    return inner, CachingSearchProvider(inner, tmp_path / "cache", **kwargs)


def test_hit_avoids_a_second_api_call(tmp_path):
    inner, cache = _cached(tmp_path)
    cache.search(query="q", max_results=5, timeout_s=5)
    result = cache.search(query="q", max_results=5, timeout_s=5)
    assert result.cache_hit is True
    assert len(inner.queries) == 1
    assert cache.stats.hits == 1 and cache.stats.misses == 1


def test_expired_entry_is_refetched_not_served(tmp_path):
    """The cache must never silently serve stale data beyond its TTL."""
    inner, cache = _cached(tmp_path, ttl_seconds=0.05)
    cache.search(query="q", max_results=5, timeout_s=5)
    time.sleep(0.08)
    result = cache.search(query="q", max_results=5, timeout_s=5)
    assert result.cache_hit is False           # stale -> refetched
    assert len(inner.queries) == 2
    assert cache.stats.expired == 1


def test_ttl_zero_means_never_expire(tmp_path):
    inner, cache = _cached(tmp_path, ttl_seconds=0)
    cache.search(query="q", max_results=5, timeout_s=5)
    entry = json.loads(next((tmp_path / "cache").glob("*.json")).read_text(encoding="utf-8"))
    entry["cached_at"] = 0.0                   # ancient
    next((tmp_path / "cache").glob("*.json")).write_text(json.dumps(entry), encoding="utf-8")
    assert cache.is_expired(entry) is False
    assert cache.search(query="q", max_results=5, timeout_s=5).cache_hit is True


def test_force_refresh_bypasses_the_cache(tmp_path):
    inner, cache = _cached(tmp_path)
    cache.search(query="q", max_results=5, timeout_s=5)
    forced = CachingSearchProvider(inner, tmp_path / "cache", force_refresh=True)
    result = forced.search(query="q", max_results=5, timeout_s=5)
    assert result.cache_hit is False
    assert forced.stats.forced == 1
    assert len(inner.queries) == 2


def test_manual_invalidate_and_clear(tmp_path):
    inner, cache = _cached(tmp_path)
    cache.search(query="a", max_results=5, timeout_s=5)
    cache.search(query="b", max_results=5, timeout_s=5)
    assert cache.invalidate("a", 5) is True
    assert cache.invalidate("a", 5) is False   # already gone
    assert cache.clear() == 1                  # only 'b' remained
    assert cache.search(query="b", max_results=5, timeout_s=5).cache_hit is False


def test_purge_expired_removes_only_stale_entries(tmp_path):
    inner, cache = _cached(tmp_path, ttl_seconds=0.05)
    cache.search(query="old", max_results=5, timeout_s=5)
    time.sleep(0.08)
    cache.search(query="new", max_results=5, timeout_s=5)
    assert cache.purge_expired() == 1
    assert cache.search(query="new", max_results=5, timeout_s=5).cache_hit is True


def test_statistics_are_reported(tmp_path):
    inner, cache = _cached(tmp_path)
    cache.search(query="a", max_results=5, timeout_s=5)   # miss
    cache.search(query="a", max_results=5, timeout_s=5)   # hit
    cache.search(query="b", max_results=5, timeout_s=5)   # miss
    stats = cache.stats.to_dict()
    assert stats["hits"] == 1 and stats["misses"] == 2
    assert stats["writes"] == 2 and stats["lookups"] == 3
    assert stats["hit_rate"] == 0.333

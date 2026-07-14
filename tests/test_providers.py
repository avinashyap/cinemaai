"""Provider abstraction: swappable, config-driven, no vendor leakage."""
from __future__ import annotations

from pathlib import Path

import pytest

from cinemaai.core.config import Config
from cinemaai.providers import (EmbeddingProvider, ImageProvider,
                                ReasoningProvider, SearchProvider,
                                StorageProvider, build_providers)
from cinemaai.providers.factory import UnknownProviderError
from cinemaai.providers.search import (CachingSearchProvider,
                                       NullSearchProvider, StaticSearchProvider)
from cinemaai.providers.storage import InMemoryStorageProvider
from tests import fixtures_m2 as F


def test_default_bundle_satisfies_all_five_interfaces(config, tmp_path):
    providers = build_providers(config, run_dir=tmp_path, mock_fixtures={})
    assert isinstance(providers.reasoning, ReasoningProvider)
    assert isinstance(providers.search, SearchProvider)
    assert isinstance(providers.storage, StorageProvider)
    assert isinstance(providers.image, ImageProvider)
    assert isinstance(providers.embedding, EmbeddingProvider)


def test_search_is_disabled_by_default(config, tmp_path):
    providers = build_providers(config, run_dir=tmp_path, mock_fixtures={})
    assert isinstance(providers.search, NullSearchProvider)
    assert providers.search.enabled is False
    result = providers.search.search(query="anything", max_results=5, timeout_s=1)
    assert result.hits == []          # degrades, never raises


def test_providers_swappable_by_config(config, tmp_path):
    cfg = config.override("providers.storage", "memory")
    providers = build_providers(cfg, run_dir=tmp_path, mock_fixtures={})
    assert isinstance(providers.storage, InMemoryStorageProvider)


def test_unknown_provider_is_a_clear_error(config, tmp_path):
    cfg = config.override("providers.reasoning", "nonexistent-vendor")
    with pytest.raises(UnknownProviderError, match="not registered"):
        build_providers(cfg, run_dir=tmp_path, mock_fixtures={})


def test_enabled_search_is_wrapped_in_cache(config, tmp_path):
    cfg = config.override("search.provider", "static")
    providers = build_providers(cfg, run_dir=tmp_path / "proj-1",
                                mock_fixtures={})
    assert isinstance(providers.search, CachingSearchProvider)
    assert providers.search.enabled is True


def test_orchestrator_module_names_no_vendor():
    """Business logic must not reference a vendor. Guards the frozen rule."""
    source = Path("src/cinemaai/orchestrator/pipeline_m2.py").read_text(encoding="utf-8").lower()
    for vendor in ("anthropic", "openai", "claude", "gpt-", "tavily", "brave"):
        assert vendor not in source, f"vendor '{vendor}' leaked into orchestrator"
    agents = Path("src/cinemaai/agents/base.py").read_text(encoding="utf-8").lower()
    for vendor in ("anthropic", "openai", "claude"):
        assert vendor not in agents, f"vendor '{vendor}' leaked into agent runtime"


def test_search_cache_prevents_duplicate_calls(tmp_path):
    inner = StaticSearchProvider(F.CANNED_SEARCH)
    cached = CachingSearchProvider(inner, tmp_path / "cache")
    first = cached.search(query="cinemaai", max_results=5, timeout_s=5)
    second = cached.search(query="cinemaai", max_results=5, timeout_s=5)
    assert first.cache_hit is False and second.cache_hit is True
    assert len(inner.queries) == 1          # the API was hit exactly once
    assert second.hits[0].url == first.hits[0].url
    assert second.cost_usd == 0.0           # a cache hit is free

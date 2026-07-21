"""Provider factory — the ONLY module that maps config strings to vendors.

Business logic (orchestrator, agents) imports `Providers` and the abstract
interfaces; it never imports a concrete provider class. Swapping vendors is
a config edit, not a code change.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..core.config import Config
from .base import (EmbeddingProvider, ImageProvider, ReasoningProvider,
                   SearchProvider, StorageProvider)
from .embedding import MockEmbeddingProvider
from .images import GptImageProvider, MockImageProvider
from .reasoning import (AnthropicReasoningProvider, MockReasoningProvider,
                        OpenAIReasoningProvider)
from .search import (BraveSearchProvider, CachingSearchProvider,
                     NullSearchProvider, StaticSearchProvider,
                     TavilySearchProvider)
from .storage import InMemoryStorageProvider, LocalStorageProvider


@dataclass(frozen=True)
class Providers:
    """The provider bundle injected into the orchestrator."""
    reasoning: ReasoningProvider
    search: SearchProvider
    storage: StorageProvider
    image: ImageProvider | None = None
    embedding: EmbeddingProvider | None = None


class UnknownProviderError(ValueError):
    """Raised when configuration names a provider that isn't registered."""


# Registries. Adding a vendor = one entry here + one implementation class.
REASONING_REGISTRY: dict[str, Callable[[], ReasoningProvider]] = {
    "anthropic": AnthropicReasoningProvider,
    "openai": OpenAIReasoningProvider,
}

SEARCH_REGISTRY: dict[str, Callable[[], SearchProvider]] = {
    "none": NullSearchProvider,
    "tavily": TavilySearchProvider,
    "brave": BraveSearchProvider,
}

IMAGE_REGISTRY: dict[str, Callable[[], ImageProvider]] = {
    "mock": MockImageProvider,
    "gpt_image": GptImageProvider,
}

EMBEDDING_REGISTRY: dict[str, Callable[[], EmbeddingProvider]] = {
    "mock": MockEmbeddingProvider,
}


def build_providers(config: Config, *, run_dir: Path,
                    mock_fixtures: dict | None = None,
                    search_override: SearchProvider | None = None) -> Providers:
    """Construct the provider bundle from configuration.

    Args:
        config: loaded configuration.
        run_dir: root for the run's artifacts and search cache.
        mock_fixtures: when reasoning provider is 'mock', the fixture map.
        search_override: inject a SearchProvider directly (tests).

    Raises:
        UnknownProviderError: configuration names an unregistered provider.
    """
    # --- reasoning -------------------------------------------------------
    reasoning_name = config.get("providers.reasoning", "mock")
    if reasoning_name == "mock":
        reasoning: ReasoningProvider = MockReasoningProvider(mock_fixtures or {})
    elif reasoning_name in REASONING_REGISTRY:
        # Timeout was never passed here, so every run silently used the
        # provider's 180s default -- invisible in config and untunable. A large
        # dossier on a MEDIUM model can legitimately run past that, and the
        # resulting httpx.ReadTimeout surfaced as a generic "provider error"
        # that burned a retry. Make it explicit and configurable.
        reasoning = REASONING_REGISTRY[reasoning_name](
            timeout_s=float(config.get("models.request_timeout_s", 300.0)))
    else:
        raise UnknownProviderError(
            f"providers.reasoning='{reasoning_name}' not registered "
            f"(known: mock, {', '.join(REASONING_REGISTRY)})")

    # --- search (default: none) -------------------------------------------
    if search_override is not None:
        search: SearchProvider = search_override
    else:
        search_name = config.get("search.provider", "none")
        if search_name == "static":
            search = StaticSearchProvider(config.get("search.static_results", {}))
        elif search_name in SEARCH_REGISTRY:
            search = SEARCH_REGISTRY[search_name]()
        else:
            raise UnknownProviderError(
                f"search.provider='{search_name}' not registered "
                f"(known: static, {', '.join(SEARCH_REGISTRY)})")

    if search.enabled and config.get("search.cache.enabled", True):
        cache = CachingSearchProvider(
            search,
            cache_dir=run_dir.parent / "_search_cache" / run_dir.name.split("-")[0],
            ttl_seconds=config.get("search.cache.ttl_seconds", 0),
            force_refresh=config.get("search.cache.force_refresh", False))
        if config.get("search.cache.purge_expired_on_start", True):
            cache.purge_expired()
        search = cache

    # --- storage ----------------------------------------------------------
    storage_name = config.get("providers.storage", "local")
    if storage_name == "local":
        storage: StorageProvider = LocalStorageProvider(run_dir)
    elif storage_name == "memory":
        storage = InMemoryStorageProvider()
    else:
        raise UnknownProviderError(
            f"providers.storage='{storage_name}' not registered (known: local, memory)")

    # --- image / embedding (declared; unused by the M2 pipeline) -----------
    image_name = config.get("providers.image", "mock")
    image = IMAGE_REGISTRY[image_name]() if image_name in IMAGE_REGISTRY else None

    embedding_name = config.get("providers.embedding", "mock")
    embedding = (EMBEDDING_REGISTRY[embedding_name]()
                 if embedding_name in EMBEDDING_REGISTRY else None)

    return Providers(reasoning=reasoning, search=search, storage=storage,
                     image=image, embedding=embedding)

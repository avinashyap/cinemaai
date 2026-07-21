"""Provider registry — the one place a provider name becomes an object.

Selection is by string, resolved from configuration. Nothing else in the
codebase mentions a concrete embedding vendor or index implementation, so
switching either is an environment change:

    CINEMAAI_EMBEDDING_PROVIDER=openai
    CINEMAAI_MEMORY_INDEX=hybrid

Registering a new provider is one entry in the maps below plus a class that
implements the interface. No caller changes.
"""
from __future__ import annotations

import os

from .interfaces import EmbeddingProvider, SearchIndex
from .providers.embeddings import (HashingEmbeddingProvider,
                                   NullEmbeddingProvider,
                                   OpenAIEmbeddingProvider)
from .providers.indexes import HybridIndex, LexicalIndex, VectorIndex


class UnknownProviderError(ValueError):
    """A configured provider name is not registered."""


# --------------------------------------------------------------- embeddings
def _build_null(_: dict) -> EmbeddingProvider:
    return NullEmbeddingProvider()


def _build_hashing(options: dict) -> EmbeddingProvider:
    return HashingEmbeddingProvider(
        dimensions=int(options.get("dimensions") or 256))


def _build_openai(options: dict) -> EmbeddingProvider:
    key = options.get("api_key") or os.environ.get("OPENAI_API_KEY", "")
    if not key:
        # Falling back rather than raising: a missing key must degrade recall,
        # never take the API down. The startup banner reports what was chosen.
        return NullEmbeddingProvider()
    return OpenAIEmbeddingProvider(
        api_key=key,
        model=options.get("model"),
        dimensions=int(options.get("dimensions") or 1536),
    )


EMBEDDING_PROVIDERS = {
    "null": _build_null,
    "none": _build_null,
    "hashing": _build_hashing,
    "openai": _build_openai,
}


def build_embedder(name: str | None = None,
                   **options: object) -> EmbeddingProvider:
    key = (name or os.environ.get("CINEMAAI_EMBEDDING_PROVIDER")
           or "null").strip().lower()
    builder = EMBEDDING_PROVIDERS.get(key)
    if builder is None:
        raise UnknownProviderError(
            f"unknown embedding provider {key!r}; "
            f"registered: {sorted(EMBEDDING_PROVIDERS)}")
    return builder(dict(options))


# ------------------------------------------------------------------ indexes
INDEX_PROVIDERS = {
    "lexical": lambda: LexicalIndex(),
    "vector": lambda: VectorIndex(),
    "hybrid": lambda: HybridIndex(LexicalIndex(), VectorIndex()),
}


def build_index(name: str | None = None,
                embedder: EmbeddingProvider | None = None) -> SearchIndex:
    key = (name or os.environ.get("CINEMAAI_MEMORY_INDEX")
           or "auto").strip().lower()

    if key == "auto":
        # The safe default: only use vectors if something can produce them.
        key = "hybrid" if (embedder and embedder.enabled) else "lexical"

    builder = INDEX_PROVIDERS.get(key)
    if builder is None:
        raise UnknownProviderError(
            f"unknown memory index {key!r}; "
            f"registered: {sorted(INDEX_PROVIDERS)} (or 'auto')")

    index = builder()
    if index.requires_embeddings and not (embedder and embedder.enabled):
        # Configured for vectors with no embedder — that would return nothing
        # at all. Lexical is wrong-but-working; empty is just broken.
        return LexicalIndex()
    return index

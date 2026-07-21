"""EmbeddingProvider implementations.

Declared as a first-class frozen interface. No M2 stage consumes embeddings
(semantic caching and library retrieval arrive in later milestones), so only
the interface plus a deterministic mock ship now — see Decisions.md D-006.
"""
from __future__ import annotations

import hashlib

from .base import EmbeddingProvider, EmbeddingResult


class MockEmbeddingProvider(EmbeddingProvider):
    """Deterministic hash-based pseudo-embeddings. Stable across runs, so
    tests can assert on similarity without a network call."""

    name = "mock"
    DIMS = 16

    def embed(self, *, model: str, texts: list[str]) -> EmbeddingResult:
        vectors: list[list[float]] = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).digest()
            vectors.append([digest[i] / 255.0 for i in range(self.DIMS)])
        return EmbeddingResult(vectors=vectors, model=model,
                               tokens=sum(len(t) // 4 for t in texts))

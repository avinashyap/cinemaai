"""EmbeddingProvider implementations.

Three, in increasing order of capability and cost:

    NullEmbeddingProvider     no vectors at all — the default
    HashingEmbeddingProvider  deterministic, offline, no key
    OpenAIEmbeddingProvider   real semantic vectors

The default is Null on purpose. Phase 2's brief is a memory *architecture*
that works reliably; turning on real embeddings is a one-line configuration
change once a key is in place, and nothing above this module changes when it
happens.
"""
from __future__ import annotations

import asyncio
import hashlib
import math

import httpx

from ..interfaces import EmbeddingProvider
from .indexes import tokenize


class NullEmbeddingProvider(EmbeddingProvider):
    """Embeds nothing. Collections fall back to lexical ranking.

    Not a stub to be replaced — a legitimate operating mode. It guarantees
    memory keeps working with no API key, no network and no cost.
    """

    name = "null"
    dimensions = 0

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[] for _ in texts]


class HashingEmbeddingProvider(EmbeddingProvider):
    """Deterministic bag-of-words hashing into a fixed-width vector.

    HONEST SCOPE FLAG: this is *not* semantic. It maps tokens to dimensions by
    hash, so it captures term overlap, not meaning — "cheap" and "inexpensive"
    land in unrelated dimensions. It exists so the vector and hybrid code paths
    can be exercised, benchmarked and tested offline with no key and no vendor,
    and so a deployment with no embedding budget still gets a working (if
    lexical-equivalent) vector path.

    Use OpenAIEmbeddingProvider when actual semantic recall matters.
    """

    name = "hashing"

    def __init__(self, dimensions: int = 256) -> None:
        self.dimensions = dimensions

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for token in tokenize(text):
            digest = hashlib.blake2b(token.encode("utf-8"),
                                     digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimensions
            # Sign from a second byte range so colliding tokens do not all
            # push the same direction.
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm:
            vector = [value / norm for value in vector]
        return vector

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """Real semantic embeddings via the OpenAI embeddings API.

    Batched, because one request per record is the difference between a fast
    backfill and an unusable one. Failures degrade to empty vectors rather than
    raising: losing semantic ranking is recoverable, losing the user's memory
    write is not.
    """

    name = "openai"

    #: text-embedding-3-small — the quality/cost sweet spot for recall.
    DEFAULT_MODEL = "text-embedding-3-small"
    URL = "https://api.openai.com/v1/embeddings"
    BATCH = 64

    def __init__(self, api_key: str, model: str | None = None,
                 dimensions: int = 1536, timeout: float = 30.0) -> None:
        self.api_key = api_key
        self.model = model or self.DEFAULT_MODEL
        self.dimensions = dimensions if api_key else 0
        self.timeout = timeout

    async def _embed_batch(self, client: httpx.AsyncClient,
                           batch: list[str]) -> list[list[float]]:
        response = await client.post(
            self.URL,
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            json={"model": self.model, "input": batch},
        )
        response.raise_for_status()
        data = response.json().get("data") or []
        return [item.get("embedding") or [] for item in data]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts or not self.api_key:
            return [[] for _ in texts]

        batches = [texts[i:i + self.BATCH]
                   for i in range(0, len(texts), self.BATCH)]
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                results = await asyncio.gather(
                    *(self._embed_batch(client, batch) for batch in batches))
        except (httpx.HTTPError, ValueError):
            return [[] for _ in texts]

        vectors: list[list[float]] = []
        for result in results:
            vectors.extend(result)
        # Never return a short list — callers index by position.
        while len(vectors) < len(texts):
            vectors.append([])
        return vectors[:len(texts)]

"""SearchIndex implementations: lexical, vector, and hybrid.

The lexical scorer is a deliberate, exact port of the one in the original
JS memory store. Ranking parity with the shipped app is a hard requirement for
this phase, so the formula is preserved character for character even where a
better one exists — improving it is a Phase 3 decision, made against measured
recall rather than taste.
"""
from __future__ import annotations

import math
import re

from ..interfaces import SearchIndex
from ..types import MemoryHit, MemoryQuery, MemoryRecord

_TOKEN_RE = re.compile(r"[a-z0-9']+")


def tokenize(text: object) -> list[str]:
    return _TOKEN_RE.findall(str(text or "").lower())


class LexicalIndex(SearchIndex):
    """Length-normalized term-overlap ranking. No embeddings, no network.

    This is the reliable floor of the system: it needs no provider, no key and
    no model, so memory recall keeps working when everything external is down.
    """

    name = "lexical"
    requires_embeddings = False

    def __init__(self) -> None:
        self._terms: dict[str, list[str]] = {}

    async def add(self, record: MemoryRecord) -> None:
        self._terms[record.id] = tokenize(record.text)

    async def remove(self, record_id: str) -> None:
        self._terms.pop(record_id, None)

    async def clear(self) -> None:
        self._terms.clear()

    @staticmethod
    def score(query_terms: list[str], entry_terms: list[str]) -> float:
        if not entry_terms:
            return 0.0
        entry_set = set(entry_terms)
        hits = sum(1 for term in query_terms if term in entry_set)
        return hits / math.sqrt(len(entry_terms))

    async def search(self, query: MemoryQuery,
                     candidates: list[MemoryRecord]) -> list[MemoryHit]:
        query_terms = tokenize(query.text)
        newest = max((r.ts for r in candidates), default=1) or 1

        hits: list[MemoryHit] = []
        for record in candidates:
            terms = self._terms.get(record.id) or tokenize(record.text)
            value = self.score(query_terms, terms)
            if not query_terms:
                # With no query, fall back to recency so an empty search still
                # returns the most recent entries rather than nothing.
                value += 0.001 * record.ts / newest
            elif value <= 0:
                continue
            hits.append(MemoryHit(record=record, score=value, source=self.name))

        hits.sort(key=lambda h: (h.score, h.record.ts), reverse=True)
        return hits


class VectorIndex(SearchIndex):
    """Brute-force cosine similarity over in-memory vectors.

    Exact rather than approximate, and dependency-free. At CinemaAI's data
    volume — thousands of records, not millions — an exact scan is both fast
    enough and more accurate than an ANN index, and it removes any need for a
    vector database in the default install.

    Swapping in FAISS, pgvector, LanceDB or Chroma means implementing this same
    interface; nothing above it changes.
    """

    name = "vector"
    requires_embeddings = True

    def __init__(self) -> None:
        self._vectors: dict[str, list[float]] = {}
        self._norms: dict[str, float] = {}

    async def add(self, record: MemoryRecord) -> None:
        if not record.embedding:
            return
        self._vectors[record.id] = record.embedding
        # Precomputed so each query is a dot product rather than a norm too.
        self._norms[record.id] = math.sqrt(
            sum(value * value for value in record.embedding)) or 1.0

    async def remove(self, record_id: str) -> None:
        self._vectors.pop(record_id, None)
        self._norms.pop(record_id, None)

    async def clear(self) -> None:
        self._vectors.clear()
        self._norms.clear()

    async def search(self, query: MemoryQuery,
                     candidates: list[MemoryRecord],
                     query_vector: list[float] | None = None
                     ) -> list[MemoryHit]:
        if not query_vector:
            return []
        query_norm = math.sqrt(sum(v * v for v in query_vector)) or 1.0

        hits: list[MemoryHit] = []
        for record in candidates:
            vector = self._vectors.get(record.id) or record.embedding
            if not vector:
                continue
            length = min(len(vector), len(query_vector))
            dot = sum(vector[i] * query_vector[i] for i in range(length))
            norm = self._norms.get(record.id) or math.sqrt(
                sum(v * v for v in vector)) or 1.0
            similarity = dot / (norm * query_norm)
            if similarity <= 0:
                continue
            hits.append(MemoryHit(record=record, score=similarity,
                                  source=self.name))

        hits.sort(key=lambda h: (h.score, h.record.ts), reverse=True)
        return hits


class HybridIndex(SearchIndex):
    """Fuses lexical and vector rankings with Reciprocal Rank Fusion.

    RRF rather than a weighted score sum, because lexical overlap and cosine
    similarity are not on comparable scales — adding them directly means the
    weighting silently shifts as either distribution changes. RRF uses only
    rank position, so it is scale-free and needs no tuning per collection.

    A record found by both strategies outranks one found by either alone, which
    is the behaviour worth having: exact keyword matches and semantic
    paraphrases reinforce each other.
    """

    name = "hybrid"
    requires_embeddings = True

    #: Standard RRF damping. Larger values flatten the contribution of rank.
    K = 60

    def __init__(self, lexical: LexicalIndex, vector: VectorIndex) -> None:
        self.lexical = lexical
        self.vector = vector

    async def add(self, record: MemoryRecord) -> None:
        await self.lexical.add(record)
        await self.vector.add(record)

    async def remove(self, record_id: str) -> None:
        await self.lexical.remove(record_id)
        await self.vector.remove(record_id)

    async def clear(self) -> None:
        await self.lexical.clear()
        await self.vector.clear()

    async def search(self, query: MemoryQuery,
                     candidates: list[MemoryRecord],
                     query_vector: list[float] | None = None
                     ) -> list[MemoryHit]:
        lexical_hits = await self.lexical.search(query, candidates)
        vector_hits = await self.vector.search(query, candidates, query_vector)

        if not vector_hits:
            return lexical_hits
        if not lexical_hits:
            return vector_hits

        fused: dict[str, float] = {}
        records: dict[str, MemoryRecord] = {}
        for ranking in (lexical_hits, vector_hits):
            for rank, hit in enumerate(ranking):
                key = hit.record.id
                fused[key] = fused.get(key, 0.0) + 1.0 / (self.K + rank + 1)
                records[key] = hit.record

        hits = [MemoryHit(record=records[key], score=score, source=self.name)
                for key, score in fused.items()]
        hits.sort(key=lambda h: (h.score, h.record.ts), reverse=True)
        return hits

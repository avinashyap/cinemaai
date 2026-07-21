"""Memory collections — one per domain, all over the same engine.

`MemoryCollection` composes a RecordStore, a SearchIndex and an
EmbeddingProvider into the only object callers ever touch. The six subclasses
below add domain semantics (what a record means, how it is recalled) without
reimplementing storage or ranking.

Adding a seventh domain is a subclass, not a subsystem.
"""
from __future__ import annotations

import asyncio
from typing import Any

from .interfaces import EmbeddingProvider, RecordStore, SearchIndex
from .providers.embeddings import NullEmbeddingProvider
from .providers.indexes import HybridIndex, LexicalIndex, VectorIndex
from .providers.stores import InMemoryRecordStore
from .types import MemoryHit, MemoryKind, MemoryQuery, MemoryRecord


class MemoryCollection:
    """A single memory domain: durable records plus recall over them."""

    kind: MemoryKind = MemoryKind.CONVERSATION

    #: Recall cap applied when the caller does not specify one.
    default_limit: int = 5

    def __init__(self, store: RecordStore | None = None,
                 index: SearchIndex | None = None,
                 embedder: EmbeddingProvider | None = None) -> None:
        self.store = store or InMemoryRecordStore()
        self.embedder = embedder or NullEmbeddingProvider()
        self.index = index or self._default_index()
        self._ready = False
        self._lock = asyncio.Lock()

    def _default_index(self) -> SearchIndex:
        """Lexical alone unless embeddings are actually available."""
        if self.embedder.enabled:
            return HybridIndex(LexicalIndex(), VectorIndex())
        return LexicalIndex()

    # ------------------------------------------------------------------ setup
    async def ensure_ready(self) -> None:
        """Load the store into the index once, lazily.

        Lazy rather than at construction so importing the memory package never
        touches the disk — tests, the CLI and Atlas all import it freely.
        """
        if self._ready:
            return
        async with self._lock:
            if self._ready:
                return
            for record in await self.store.all():
                await self.index.add(record)
            self._ready = True

    # ------------------------------------------------------------------ write
    async def remember(self, text: str, *, project: str | None = None,
                       tags: list[str] | None = None,
                       payload: dict[str, Any] | None = None,
                       record_id: str | None = None) -> MemoryRecord:
        """Persist one memory and make it immediately recallable."""
        await self.ensure_ready()

        record = MemoryRecord(
            text=text,
            kind=self.kind,
            project=project,
            tags=list(tags or []),
            payload=dict(payload or {}),
        )
        if record_id:
            record.id = record_id

        if self.embedder.enabled and self.index.requires_embeddings:
            # A failed embedding must not lose the write — the provider
            # returns [] on failure and the record still lands, findable
            # lexically.
            record.embedding = await self.embedder.embed_one(text)

        await self.store.put(record)
        await self.index.add(record)
        return record

    async def forget(self, record_id: str) -> bool:
        await self.ensure_ready()
        await self.index.remove(record_id)
        return await self.store.delete(record_id)

    # ------------------------------------------------------------------- read
    async def recall(self, query: MemoryQuery | str,
                     **overrides: Any) -> list[MemoryHit]:
        """Rank this collection's records against a query."""
        await self.ensure_ready()

        if isinstance(query, str):
            query = MemoryQuery(text=query, limit=self.default_limit)
        for key, value in overrides.items():
            if value is not None:
                setattr(query, key, value)

        records = await self.store.all()
        candidates = [r for r in records if query.matches(r)]
        if not candidates:
            return []

        query_vector: list[float] | None = None
        if (self.embedder.enabled and self.index.requires_embeddings
                and query.text):
            query_vector = await self.embedder.embed_one(query.text)

        if isinstance(self.index, (VectorIndex, HybridIndex)):
            hits = await self.index.search(query, candidates, query_vector)
        else:
            hits = await self.index.search(query, candidates)

        if query.min_score:
            hits = [h for h in hits if h.score >= query.min_score]
        return hits[:query.limit or self.default_limit]

    async def get(self, record_id: str) -> MemoryRecord | None:
        return await self.store.get(record_id)

    async def all(self) -> list[MemoryRecord]:
        return await self.store.all()

    async def count(self) -> int:
        return await self.store.count()

    def describe(self) -> dict[str, Any]:
        """Introspection for /api/memory/stats and the docs."""
        return {
            "kind": self.kind.value,
            "index": self.index.name,
            "embedder": self.embedder.name,
            "embeddings": self.embedder.enabled,
            "dimensions": self.embedder.dimensions,
        }


# --------------------------------------------------------------------------
# The six domains.
# --------------------------------------------------------------------------
class ConversationMemory(MemoryCollection):
    """Every turn Atlas takes. High volume, recency-weighted.

    The most-written and most-read collection: it is consulted before each LLM
    call so previously-answered questions can be served from memory.
    """

    kind = MemoryKind.CONVERSATION
    default_limit = 5

    async def remember_turn(self, *, session_id: str | None,
                            user_text: str, atlas_text: str,
                            executives: list[str] | None = None,
                            project: str | None = None,
                            tags: list[str] | None = None,
                            summary: str = "") -> MemoryRecord:
        executives = executives or []
        return await self.remember(
            # Both sides are indexed: recall must work whether the user
            # remembers their own phrasing or Atlas's answer.
            text=f"{user_text} {atlas_text} {summary}".strip(),
            project=project,
            tags=list(tags) if tags else list(executives),
            payload={
                "sessionId": session_id,
                "userText": user_text,
                "atlasText": atlas_text,
                "executives": executives,
                "summary": summary,
            },
        )


class LongTermMemory(MemoryCollection):
    """Durable facts and stated preferences. Low volume, never expires.

    Small enough to load wholesale into a prompt, which is why facts are worth
    separating from conversation history at all.
    """

    kind = MemoryKind.LONG_TERM
    default_limit = 20


class SemanticMemory(MemoryCollection):
    """Embedded knowledge chunks — documents, references, ingested files.

    The collection that most benefits from real embeddings, and the one the
    Phase 4 knowledge engine builds on.
    """

    kind = MemoryKind.SEMANTIC
    default_limit = 8


class ProjectMemory(MemoryCollection):
    """Per-project decisions, milestones and history.

    Almost always queried with a project filter, which is applied before
    ranking so a large archive stays cheap to search.
    """

    kind = MemoryKind.PROJECT
    default_limit = 10

    async def history(self, project: str) -> list[MemoryRecord]:
        records = await self.store.all()
        return [r for r in records if r.project == project]


class BrandMemory(MemoryCollection):
    """Voice, positioning, visual identity, tone rules.

    Separate from creative work: brand constrains what may be made, creative is
    what was made. Merging them lets a one-off concept quietly become a rule.
    """

    kind = MemoryKind.BRAND
    default_limit = 6


class CreativeMemory(MemoryCollection):
    """Concepts, treatments, references, and what was rejected.

    Rejections matter as much as approvals — without them Atlas re-proposes
    ideas the client already turned down.
    """

    kind = MemoryKind.CREATIVE
    default_limit = 6

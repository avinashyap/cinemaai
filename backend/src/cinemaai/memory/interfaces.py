"""The three memory interfaces.

Everything swappable in the memory system implements one of these. The split
is deliberate: storage, ranking and embedding change independently, and
conflating them is what makes memory systems impossible to migrate later.

    RecordStore       durability      — where records live
    SearchIndex       ranking         — how records are found
    EmbeddingProvider representation  — how text becomes a vector

A collection composes one of each. Atlas and the API talk only to collections,
so replacing the filesystem with Postgres, or the lexical index with pgvector,
never reaches them.

None of these interfaces mention a vendor, a model name, a dimension count or
a file format. That is the whole point.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from .types import MemoryHit, MemoryQuery, MemoryRecord


class RecordStore(ABC):
    """Durable record persistence. Knows nothing about ranking."""

    @abstractmethod
    async def put(self, record: MemoryRecord) -> None:
        """Insert or replace a record."""

    @abstractmethod
    async def get(self, record_id: str) -> MemoryRecord | None:
        ...

    @abstractmethod
    async def all(self) -> list[MemoryRecord]:
        """Every record, oldest first.

        Collections use this to rebuild an index. Implementations backed by a
        real database should override the collection's search path rather than
        making this scale.
        """

    @abstractmethod
    async def delete(self, record_id: str) -> bool:
        ...

    async def count(self) -> int:
        return len(await self.all())


class SearchIndex(ABC):
    """Ranks records against a query.

    An index may ignore embeddings entirely (lexical) or rely on them
    exclusively (vector). The collection decides which to consult; the index
    only has to rank what it is given.
    """

    #: Whether this index needs record.embedding populated before `add`.
    requires_embeddings: bool = False

    #: Reported in results so a hit's provenance is always visible.
    name: str = "index"

    @abstractmethod
    async def add(self, record: MemoryRecord) -> None:
        ...

    @abstractmethod
    async def remove(self, record_id: str) -> None:
        ...

    @abstractmethod
    async def search(self, query: MemoryQuery,
                     candidates: list[MemoryRecord]) -> list[MemoryHit]:
        """Rank `candidates` (already filtered) against `query`."""

    async def clear(self) -> None:
        ...


class EmbeddingProvider(ABC):
    """Turns text into vectors.

    Implementations must be safe to call with an empty list and must return
    one vector per input, in order.
    """

    #: Vector width. Zero means "this provider does not really embed" — the
    #: null provider — which lets collections skip vector work entirely
    #: instead of storing meaningless zero vectors.
    dimensions: int = 0

    name: str = "null"

    @property
    def enabled(self) -> bool:
        return self.dimensions > 0

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        ...

    async def embed_one(self, text: str) -> list[float]:
        vectors = await self.embed([text])
        return vectors[0] if vectors else []

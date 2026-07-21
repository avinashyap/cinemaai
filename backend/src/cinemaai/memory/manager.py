"""MemoryManager — the single entry point to all six memory domains.

Atlas, the API layer and the agents talk to this object and nothing below it.
That is what keeps the storage, index and embedding choices swappable: there
is exactly one seam, and it is here.

    manager.conversation.remember_turn(...)
    manager.brand.recall("what is our tone of voice")
    manager.recall_across(["brand", "creative"], "cinematic language")
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from .collections import (BrandMemory, ConversationMemory, CreativeMemory,
                          LongTermMemory, MemoryCollection, ProjectMemory,
                          SemanticMemory)
from .interfaces import EmbeddingProvider
from .providers.stores import JsonlRecordStore
from .registry import build_embedder, build_index
from .types import MemoryHit, MemoryKind, MemoryQuery

_COLLECTION_TYPES: dict[MemoryKind, type[MemoryCollection]] = {
    MemoryKind.CONVERSATION: ConversationMemory,
    MemoryKind.LONG_TERM: LongTermMemory,
    MemoryKind.SEMANTIC: SemanticMemory,
    MemoryKind.PROJECT: ProjectMemory,
    MemoryKind.BRAND: BrandMemory,
    MemoryKind.CREATIVE: CreativeMemory,
}


class MemoryManager:
    """Owns one collection per memory kind, all sharing provider choices."""

    def __init__(self, root: Path | str, *,
                 embedder: EmbeddingProvider | None = None,
                 index_name: str | None = None) -> None:
        self.root = Path(root)
        self.embedder = embedder or build_embedder()
        self._index_name = index_name

        self.collections: dict[MemoryKind, MemoryCollection] = {}
        for kind, collection_type in _COLLECTION_TYPES.items():
            self.collections[kind] = collection_type(
                store=JsonlRecordStore(self.root / "collections"
                                       / f"{kind.value}.jsonl"),
                index=build_index(index_name, self.embedder),
                embedder=self.embedder,
            )

    # ---------------------------------------------------- named accessors
    # Attributes rather than dict lookups so callers read as prose and typos
    # fail at import time instead of returning None at runtime.
    @property
    def conversation(self) -> ConversationMemory:
        return self.collections[MemoryKind.CONVERSATION]  # type: ignore[return-value]

    @property
    def long_term(self) -> LongTermMemory:
        return self.collections[MemoryKind.LONG_TERM]  # type: ignore[return-value]

    @property
    def semantic(self) -> SemanticMemory:
        return self.collections[MemoryKind.SEMANTIC]  # type: ignore[return-value]

    @property
    def project(self) -> ProjectMemory:
        return self.collections[MemoryKind.PROJECT]  # type: ignore[return-value]

    @property
    def brand(self) -> BrandMemory:
        return self.collections[MemoryKind.BRAND]  # type: ignore[return-value]

    @property
    def creative(self) -> CreativeMemory:
        return self.collections[MemoryKind.CREATIVE]  # type: ignore[return-value]

    def collection(self, kind: MemoryKind | str) -> MemoryCollection:
        if isinstance(kind, str):
            kind = MemoryKind(kind)
        return self.collections[kind]

    # ------------------------------------------------------------- recall
    async def recall_across(self, kinds: list[MemoryKind | str],
                            query: MemoryQuery | str,
                            limit: int = 10) -> list[MemoryHit]:
        """Search several domains at once and merge by score.

        Queried concurrently — the domains are independent, so the cost is the
        slowest one rather than their sum.
        """
        targets = [self.collection(kind) for kind in kinds]
        results = await asyncio.gather(
            *(collection.recall(query) for collection in targets))

        merged: list[MemoryHit] = []
        for hits in results:
            merged.extend(hits)
        merged.sort(key=lambda h: (h.score, h.record.ts), reverse=True)
        return merged[:limit]

    async def warm(self) -> None:
        """Load every collection's index up front.

        Called at API startup so the first user request does not pay the
        one-time load cost.
        """
        await asyncio.gather(*(collection.ensure_ready()
                               for collection in self.collections.values()))

    # -------------------------------------------------------------- report
    async def stats(self) -> dict[str, Any]:
        counts = await asyncio.gather(
            *(collection.count() for collection in self.collections.values()))
        return {
            "root": str(self.root),
            "embedder": self.embedder.name,
            "embeddings": self.embedder.enabled,
            "dimensions": self.embedder.dimensions,
            "collections": {
                kind.value: {**collection.describe(), "records": count}
                for (kind, collection), count
                in zip(self.collections.items(), counts)
            },
        }

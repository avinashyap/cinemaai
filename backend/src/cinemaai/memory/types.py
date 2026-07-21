"""Memory value types — the vocabulary every layer shares.

These are deliberately plain and storage-agnostic. Nothing here knows about
JSON files, vectors, SQL or HTTP, so the same record travels unchanged from
Atlas through a collection into whatever backend is configured.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class MemoryKind(str, Enum):
    """The six memory domains.

    A kind is not a storage detail — it is a semantic scope. Each has its own
    retention expectations, its own recall behaviour, and its own place in
    Atlas's reasoning. They are separate collections so that recalling brand
    guidelines can never be polluted by yesterday's small talk.
    """

    CONVERSATION = "conversation"   # turns; recency matters, volume is high
    LONG_TERM = "long_term"         # durable facts and preferences
    SEMANTIC = "semantic"           # embedded knowledge chunks
    PROJECT = "project"             # per-project decisions and history
    BRAND = "brand"                 # voice, positioning, visual identity
    CREATIVE = "creative"           # concepts, treatments, references


def _new_id() -> str:
    return uuid.uuid4().hex


def _now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class MemoryRecord:
    """One durable unit of memory.

    `text` is what gets embedded and searched. `payload` carries the
    domain-specific structure the caller cares about and is returned verbatim —
    the memory layer never interprets it.
    """

    text: str
    kind: MemoryKind = MemoryKind.CONVERSATION
    id: str = field(default_factory=_new_id)
    ts: int = field(default_factory=_now_ms)
    project: str | None = None
    tags: list[str] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)
    embedding: list[float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "text": self.text,
            "ts": self.ts,
            "project": self.project,
            "tags": list(self.tags),
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MemoryRecord":
        return cls(
            id=data.get("id") or _new_id(),
            kind=MemoryKind(data.get("kind", MemoryKind.CONVERSATION.value)),
            text=data.get("text") or "",
            ts=data.get("ts") or _now_ms(),
            project=data.get("project"),
            tags=list(data.get("tags") or []),
            payload=dict(data.get("payload") or {}),
        )


@dataclass
class MemoryQuery:
    """A recall request.

    Filters are applied before ranking, so a narrow project scope also makes
    the search cheaper rather than merely trimming the results.
    """

    text: str = ""
    limit: int = 5
    project: str | None = None
    tags: list[str] = field(default_factory=list)
    since: int | None = None      # epoch ms, inclusive
    until: int | None = None      # epoch ms, inclusive
    min_score: float = 0.0

    def matches(self, record: MemoryRecord) -> bool:
        if self.project is not None and record.project != self.project:
            return False
        if self.since is not None and record.ts < self.since:
            return False
        if self.until is not None and record.ts > self.until:
            return False
        if self.tags and not set(self.tags) & set(record.tags):
            return False
        return True


@dataclass
class MemoryHit:
    """A ranked recall result, carrying why it was chosen."""

    record: MemoryRecord
    score: float
    source: str = "lexical"   # which index produced it: lexical | vector | hybrid

    def to_dict(self) -> dict[str, Any]:
        return {**self.record.to_dict(), "score": self.score,
                "source": self.source}

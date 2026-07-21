"""RecordStore implementations.

`JsonlRecordStore` is the Phase 2 default: append-only JSONL, one file per
collection. Chosen over a single JSON array because appending a record is an
O(1) append rather than a rewrite of the whole file, and a corrupt trailing
line costs one record instead of the entire collection.

`InMemoryRecordStore` exists for tests and for ephemeral collections.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from ..interfaces import RecordStore
from ..types import MemoryRecord


class InMemoryRecordStore(RecordStore):
    """Volatile store. Fast, and loses everything on restart."""

    def __init__(self) -> None:
        self._records: dict[str, MemoryRecord] = {}

    async def put(self, record: MemoryRecord) -> None:
        self._records[record.id] = record

    async def get(self, record_id: str) -> MemoryRecord | None:
        return self._records.get(record_id)

    async def all(self) -> list[MemoryRecord]:
        return sorted(self._records.values(), key=lambda r: r.ts)

    async def delete(self, record_id: str) -> bool:
        return self._records.pop(record_id, None) is not None


class JsonlRecordStore(RecordStore):
    """Append-only JSONL on disk, with an in-process cache.

    The cache is authoritative once loaded; the file is the durable log. Reads
    never touch the disk after startup, which is what keeps recall fast without
    needing a database.

    Deletes and replacements are handled by rewriting the file atomically —
    both are rare compared to appends.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._records: dict[str, MemoryRecord] = {}
        self._lock = asyncio.Lock()
        self._loaded = False

    # ------------------------------------------------------------------ load
    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = MemoryRecord.from_dict(json.loads(line))
            except (json.JSONDecodeError, ValueError, KeyError):
                # A torn final line from an interrupted write. Skipping it
                # costs one record; refusing to load would cost all of them.
                continue
            self._records[record.id] = record

    def _rewrite(self) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            for record in sorted(self._records.values(), key=lambda r: r.ts):
                handle.write(json.dumps(record.to_dict(),
                                        ensure_ascii=False) + "\n")
        os.replace(tmp, self.path)

    # ---------------------------------------------------------------- writes
    async def put(self, record: MemoryRecord) -> None:
        async with self._lock:
            self._load()
            replacing = record.id in self._records
            self._records[record.id] = record
            if replacing:
                self._rewrite()
            else:
                with self.path.open("a", encoding="utf-8",
                                    newline="\n") as handle:
                    handle.write(json.dumps(record.to_dict(),
                                            ensure_ascii=False) + "\n")

    async def delete(self, record_id: str) -> bool:
        async with self._lock:
            self._load()
            if self._records.pop(record_id, None) is None:
                return False
            self._rewrite()
            return True

    # ----------------------------------------------------------------- reads
    async def get(self, record_id: str) -> MemoryRecord | None:
        async with self._lock:
            self._load()
            return self._records.get(record_id)

    async def all(self) -> list[MemoryRecord]:
        async with self._lock:
            self._load()
            return sorted(self._records.values(), key=lambda r: r.ts)

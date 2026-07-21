"""HTTP adapter over the memory system.

The API's job here is translation, not storage. Durability, ranking and
embeddings all live in `cinemaai.memory`; this module only converts between
that world and the exact JSON shapes the browser has always received.

The wire contract is frozen and must not drift:

    save   -> {"file": str, "summary": str}
    search -> rows of {file, ts, sessionId, project, executives, tags,
                       summary, terms}
    facts  -> {"id", "text", "tags", "ts"}

engine.js reads only `ts` and `summary` from a search row, but the full shape
is preserved so nothing downstream — including the Node parity harness — can
tell the storage engine changed underneath it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..memory import MemoryKind, MemoryManager, MemoryQuery
from ..memory.providers.indexes import tokenize
from ..memory.registry import build_embedder
from .settings import settings

_LEGACY_MARKER = ".migrated"


class MemoryStore:
    """Facade preserving the original store's method signatures."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root or settings.memory_root)
        self.manager = MemoryManager(self.root, embedder=build_embedder())
        self._migrated = False

    # ------------------------------------------------------------ migration
    async def migrate_legacy(self) -> dict[str, int]:
        """Import data written by the Node store, once.

        Anyone upgrading has conversations in Memory/Index/index.json and
        preferences in Memory/Facts/facts.json. Dropping them on the floor
        would silently erase the user's history, so they are imported on first
        boot and the source files are left untouched as a rollback path.
        """
        moved = {"conversations": 0, "facts": 0}
        if self._migrated:
            return moved

        marker = self.root / _LEGACY_MARKER
        if marker.exists():
            self._migrated = True
            return moved

        index_file = self.root / "Memory" / "Index" / "index.json"
        if index_file.exists():
            for entry in _read_json(index_file, []):
                payload = {
                    "sessionId": entry.get("sessionId"),
                    "userText": "",
                    "atlasText": "",
                    "executives": entry.get("executives") or [],
                    "summary": entry.get("summary") or "",
                    "legacyFile": entry.get("file"),
                }
                record = await self.manager.conversation.remember(
                    text=" ".join(entry.get("terms") or [])
                    or (entry.get("summary") or ""),
                    project=entry.get("project"),
                    tags=entry.get("tags") or [],
                    payload=payload,
                )
                if entry.get("ts"):
                    record.ts = int(entry["ts"])
                    await self.manager.conversation.store.put(record)
                moved["conversations"] += 1

        facts_file = self.root / "Memory" / "Facts" / "facts.json"
        if facts_file.exists():
            for fact in _read_json(facts_file, []):
                record = await self.manager.long_term.remember(
                    text=fact.get("text") or "",
                    tags=fact.get("tags") or [],
                    payload={"legacyId": fact.get("id")},
                )
                if fact.get("ts"):
                    record.ts = int(fact["ts"])
                    await self.manager.long_term.store.put(record)
                moved["facts"] += 1

        self.root.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(moved), encoding="utf-8")
        self._migrated = True
        return moved

    # --------------------------------------------------------- conversations
    async def save_conversation(self, payload: dict[str, Any]) -> dict[str, Any]:
        executives = payload.get("executives") or []
        tags = payload.get("tags") or []
        summary = _summarize(payload.get("userText"), payload.get("atlasText"))

        record = await self.manager.conversation.remember_turn(
            session_id=payload.get("sessionId"),
            user_text=payload.get("userText") or "",
            atlas_text=payload.get("atlasText") or "",
            executives=executives,
            project=payload.get("project"),
            tags=tags if tags else executives,
            summary=summary,
        )
        return {"file": _locator(record.id), "summary": summary}

    async def search(self, query: str,
                     filters: dict[str, Any] | None = None) -> list[dict]:
        filters = filters or {}
        hits = await self.manager.conversation.recall(MemoryQuery(
            text=query or "",
            limit=filters.get("limit") or 5,
            project=filters.get("project"),
            since=filters.get("from"),
            until=filters.get("to"),
        ))

        executive = filters.get("executive")
        budget = filters.get("tokenBudget") or 600

        rows = []
        for hit in hits:
            record = hit.record
            payload = record.payload
            # `executive` filters on the executives list specifically, which is
            # payload data rather than a generic tag, so it is applied here.
            if executive and executive not in (payload.get("executives") or []):
                continue
            rows.append({
                "file": payload.get("legacyFile") or _locator(record.id),
                "ts": record.ts,
                "sessionId": payload.get("sessionId"),
                "project": record.project,
                "executives": payload.get("executives") or [],
                "tags": record.tags,
                "summary": (payload.get("summary") or "")[:budget],
                "terms": tokenize(record.text),
            })
        return rows

    # ----------------------------------------------------------------- facts
    async def add_fact(self, text: str,
                       tags: list[str] | None = None) -> dict[str, Any]:
        record = await self.manager.long_term.remember(text=text or "",
                                                       tags=tags or [])
        return {"id": record.id, "text": record.text, "tags": record.tags,
                "ts": record.ts}

    async def list_facts(self) -> list[dict]:
        records = await self.manager.long_term.all()
        return [{"id": r.id, "text": r.text, "tags": r.tags, "ts": r.ts}
                for r in records]

    # -------------------------------------------------------------- projects
    async def save_project_event(self, project: str,
                                 event: dict[str, Any]) -> None:
        await self.manager.project.remember(
            text=json.dumps(event, ensure_ascii=False),
            project=project,
            payload=event,
        )

    async def get_project_history(self, project: str) -> list[dict]:
        records = await self.manager.project.history(project)
        return [{**r.payload, "ts": r.ts} for r in records]

    # ---------------------------------------------------------------- report
    async def stats(self) -> dict[str, Any]:
        return await self.manager.stats()


# ------------------------------------------------------------------ helpers
def _locator(record_id: str) -> str:
    """Stable identifier in the `file` field.

    Records no longer occupy one file each, so this is a locator rather than a
    path. The frontend never reads it — engine.js uses only `ts` and `summary`
    — but the key is preserved because the shape is part of the contract.
    """
    return f"collections/conversation.jsonl#{record_id}"


def _summarize(user_text: Any, atlas_text: Any) -> str:
    """First two sentences, capped at 240 chars. Ported verbatim."""
    source = str(atlas_text or user_text or "")
    return " ".join(re.split(r"(?<=[.!?])\s+", source)[:2])[:240]


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


memory_store = MemoryStore()

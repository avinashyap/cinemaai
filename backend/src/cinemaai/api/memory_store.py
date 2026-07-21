"""Filesystem memory store — the Python port of server/memory/store.js.

Behaviour is preserved exactly: same record shape, same index rows, same
length-normalized lexical ranking, same filter semantics, same 10k index
ceiling. The frontend's MemoryClient cannot tell the difference.

Two deliberate corrections, both approved for this phase:

  1. The root is resolved from configuration, not `process.cwd()`. The Node
     store wrote to "<wherever you launched it>/CinemaAI/Memory", so the data
     location silently depended on which directory you were standing in. It
     now lands in the monorepo's `memory/` regardless of launch directory.

  2. Writes are atomic (temp file + replace). The Node version could leave a
     truncated index.json if the process died mid-write, which would lose the
     entire conversation history rather than one record.

Phase 2 replaces `_score` with real embeddings. Every caller — including the
browser — is written against this interface, so that swap touches this file
only.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import string
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .settings import settings

_TOKEN_RE = re.compile(r"[a-z0-9']+")
_INDEX_CEILING = 10_000
_DEFAULT_LIMIT = 5
_DEFAULT_TOKEN_BUDGET = 600


class MemoryStore:
    """Durable conversation, fact and project memory on the filesystem."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root or settings.memory_root)
        self.dirs = {
            "conversations": self.root / "Memory" / "Conversations",
            "knowledge": self.root / "Memory" / "Knowledge",
            "facts": self.root / "Memory" / "Facts",
            "projects": self.root / "Memory" / "Projects",
            "index": self.root / "Memory" / "Index",
            "logs": self.root / "Logs",
            "config": self.root / "Config",
        }
        self.index_file = self.dirs["index"] / "index.json"
        self.facts_file = self.dirs["facts"] / "facts.json"
        # One writer at a time: two concurrent turns doing read-modify-write on
        # index.json would otherwise drop a record.
        self._lock = asyncio.Lock()
        self._ensure_dirs()

    # ------------------------------------------------------------------ setup
    def _ensure_dirs(self) -> None:
        for path in self.dirs.values():
            path.mkdir(parents=True, exist_ok=True)
        for path in (self.index_file, self.facts_file):
            if not path.exists():
                path.write_text("[]", encoding="utf-8")

    # ------------------------------------------------------------------- util
    @staticmethod
    def _tokenize(text: Any) -> list[str]:
        return _TOKEN_RE.findall(str(text or "").lower())

    @staticmethod
    def _score(query_terms: list[str], entry_terms: list[str]) -> float:
        """TF-ish, length-normalized overlap. Identical to the JS scorer."""
        if not entry_terms:
            return 0.0
        entry_set = set(entry_terms)
        hits = sum(1 for term in query_terms if term in entry_set)
        return hits / (len(entry_terms) ** 0.5)

    @staticmethod
    def _stamp() -> str:
        return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    @staticmethod
    def _summarize(user_text: Any, atlas_text: Any) -> str:
        """Extractive fallback: the first two sentences, capped at 240 chars."""
        source = str(atlas_text or user_text or "")
        sentences = re.split(r"(?<=[.!?])\s+", source)[:2]
        return " ".join(sentences)[:240]

    def _write_json(self, path: Path, data: Any, indent: int | None = None) -> None:
        """Atomic write — a crash mid-write can never truncate the target."""
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, indent=indent, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, path)

    @staticmethod
    def _read_json(path: Path, fallback: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return fallback

    # ---------------------------------------------------------- conversations
    async def save_conversation(self, payload: dict[str, Any]) -> dict[str, Any]:
        """One timestamped JSON file per turn, plus an index row."""
        session_id = payload.get("sessionId")
        user_text = payload.get("userText")
        atlas_text = payload.get("atlasText")
        executives = payload.get("executives") or []
        project = payload.get("project")
        tags = payload.get("tags") or []

        now = datetime.now()
        directory = self.dirs["conversations"] / str(now.year)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{self._stamp()}.json"

        summary = self._summarize(user_text, atlas_text)
        record = {
            "sessionId": session_id,
            "timestamp": now.isoformat(),
            "userText": user_text,
            "atlasText": atlas_text,
            "executives": executives,
            "project": project,
            "tags": tags if tags else executives,
            "summary": summary,
        }

        async with self._lock:
            self._write_json(target, record, indent=2)
            index = self._read_json(self.index_file, [])
            index.append({
                "file": str(target.relative_to(self.root)).replace("\\", "/"),
                "ts": int(now.timestamp() * 1000),
                "sessionId": session_id,
                "project": project,
                "executives": executives,
                "tags": record["tags"],
                "summary": summary,
                "terms": self._tokenize(f"{user_text} {atlas_text} {summary}"),
            })
            self._write_json(self.index_file, index[-_INDEX_CEILING:])

        return {
            "file": str(target.relative_to(self.root)).replace("\\", "/"),
            "summary": summary,
        }

    # ------------------------------------------------------------- retrieval
    async def search(self, query: str,
                     filters: dict[str, Any] | None = None) -> list[dict]:
        """Memory-first retrieval, run before every LLM call."""
        filters = filters or {}
        index = self._read_json(self.index_file, [])
        query_terms = self._tokenize(query)
        limit = filters.get("limit") or _DEFAULT_LIMIT
        token_budget = filters.get("tokenBudget") or _DEFAULT_TOKEN_BUDGET

        candidates = index
        if filters.get("project"):
            candidates = [e for e in candidates
                          if e.get("project") == filters["project"]]
        if filters.get("executive"):
            candidates = [e for e in candidates
                          if filters["executive"] in (e.get("executives") or [])]
        if filters.get("from"):
            candidates = [e for e in candidates
                          if (e.get("ts") or 0) >= filters["from"]]
        if filters.get("to"):
            candidates = [e for e in candidates
                          if (e.get("ts") or 0) <= filters["to"]]

        # With no query terms the JS scorer falls back to a recency nudge so an
        # empty query still returns the most recent entries rather than nothing.
        now_ms = time.time() * 1000
        scored = []
        for entry in candidates:
            base = self._score(query_terms, entry.get("terms") or [])
            if not query_terms:
                base += 0.001 * (entry.get("ts") or 0) / now_ms
            scored.append((base, entry))

        if query_terms:
            scored = [pair for pair in scored if pair[0] > 0]

        scored.sort(key=lambda pair: (pair[0], pair[1].get("ts") or 0),
                    reverse=True)

        results = []
        for _, entry in scored[:limit]:
            trimmed = dict(entry)
            trimmed["summary"] = (entry.get("summary") or "")[:token_budget]
            results.append(trimmed)
        return results

    # ----------------------------------------------------------------- facts
    async def add_fact(self, text: str,
                       tags: list[str] | None = None) -> dict[str, Any]:
        suffix = "".join(random.choices(string.ascii_lowercase + string.digits,
                                        k=5))
        fact = {
            "id": f"{int(time.time() * 1000)}-{suffix}",
            "text": text,
            "tags": tags or [],
            "ts": int(time.time() * 1000),
        }
        async with self._lock:
            facts = self._read_json(self.facts_file, [])
            facts.append(fact)
            self._write_json(self.facts_file, facts, indent=2)
        return fact

    async def list_facts(self) -> list[dict]:
        return self._read_json(self.facts_file, [])

    # --------------------------------------------------------------- projects
    async def save_project_event(self, project: str,
                                 event: dict[str, Any]) -> None:
        target = self.dirs["projects"] / f"{project}.json"
        async with self._lock:
            log = self._read_json(target, [])
            log.append({**event, "ts": int(time.time() * 1000)})
            self._write_json(target, log, indent=2)

    async def get_project_history(self, project: str) -> list[dict]:
        return self._read_json(self.dirs["projects"] / f"{project}.json", [])


memory_store = MemoryStore()

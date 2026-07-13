"""Knowledge registry — versioned reference documents.

Single source of truth for standards that agents must obey. Documents are
ingested VERBATIM and never rewritten by code; updating a standard means
dropping in `vX.Y.md` and (optionally) pinning it in config. No agent code
changes.

Layout:
    knowledge/creative_standards/v1.0.md
    knowledge/production_standards/v1.0.md

Every load records id, version and content hash into the execution trace, so
an artifact is always traceable to the exact standards text that governed it.

Because these documents are large (1,448 + 290 lines), the registry supports
section extraction: agents load the sections they need, not the whole corpus.
This is context engineering, not truncation — the full document remains the
source of truth on disk.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_VERSION_RE = re.compile(r"^v(\d+)\.(\d+)$")


class KnowledgeNotFoundError(FileNotFoundError):
    """A requested knowledge document or version does not exist."""


@dataclass(frozen=True)
class KnowledgeDocument:
    doc_id: str
    version: str
    text: str
    content_hash: str
    path: Path
    line_count: int

    def sections(self) -> dict[str, str]:
        """Split on markdown H1/H2 headings. Returns {heading: body}."""
        out: dict[str, str] = {}
        current, buffer = "_preamble", []
        for line in self.text.splitlines():
            if re.match(r"^#{1,2}\s+\S", line):
                if buffer:
                    out[current] = "\n".join(buffer).strip()
                current = line.lstrip("#").strip()
                buffer = []
            else:
                buffer.append(line)
        if buffer:
            out[current] = "\n".join(buffer).strip()
        return out

    def extract(self, keywords: list[str]) -> str:
        """Return only the sections relevant to `keywords`.

        Matches against BOTH the heading and the section body: these documents
        use broad PART-level headings ("PART 2: CINEMATIC LANGUAGE"), so a term
        an agent needs ("camera", "lens") lives in the body, not the title.
        Heading-only matching would silently return the whole corpus.

        Falls back to the full text when nothing matches, so a bad keyword
        degrades to 'too much context', never to 'no standards'.
        """
        wanted = [k.lower() for k in keywords]
        selected = {
            head: body for head, body in self.sections().items()
            if any(k in head.lower() or k in body.lower() for k in wanted)}
        if not selected:
            return self.text
        return "\n\n".join(f"## {head}\n{body}"
                            for head, body in selected.items())


class KnowledgeRegistry:
    """Loads versioned knowledge documents. One responsibility: knowledge I/O."""

    def __init__(self, root: Path | str,
                 pinned: dict[str, str] | None = None) -> None:
        self._root = Path(root)
        self._pinned = pinned or {}
        self._cache: dict[tuple[str, str], KnowledgeDocument] = {}

    def available(self) -> list[str]:
        if not self._root.is_dir():
            return []
        return sorted(p.name for p in self._root.iterdir() if p.is_dir())

    def available_versions(self, doc_id: str) -> list[str]:
        directory = self._root / doc_id
        if not directory.is_dir():
            return []
        versions = [p.stem for p in directory.glob("v*.md")
                    if _VERSION_RE.match(p.stem)]
        return sorted(versions, key=_sort_key)

    def resolve_version(self, doc_id: str) -> str:
        versions = self.available_versions(doc_id)
        if not versions:
            raise KnowledgeNotFoundError(
                f"no versions of knowledge document '{doc_id}' under {self._root}")
        pinned = self._pinned.get(doc_id)
        if pinned:
            if pinned not in versions:
                raise KnowledgeNotFoundError(
                    f"knowledge.versions.{doc_id}='{pinned}' not found "
                    f"(available: {', '.join(versions)})")
            return pinned
        return versions[-1]

    def load(self, doc_id: str) -> KnowledgeDocument:
        version = self.resolve_version(doc_id)
        key = (doc_id, version)
        if key in self._cache:
            return self._cache[key]
        path = self._root / doc_id / f"{version}.md"
        text = path.read_text(encoding="utf-8")
        document = KnowledgeDocument(
            doc_id=doc_id, version=version, text=text,
            content_hash=hashlib.sha256(text.encode()).hexdigest()[:12],
            path=path, line_count=len(text.splitlines()))
        self._cache[key] = document
        return document


def _sort_key(version: str) -> tuple[int, int]:
    match = _VERSION_RE.match(version)
    return (int(match.group(1)), int(match.group(2))) if match else (0, 0)

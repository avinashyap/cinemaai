"""Prompt registry (Requirement 3) — versioned prompts on disk.

Layout:
    prompts/<agent>/v1.0.md
                   /v1.1.md

Resolution order for the version used by an agent:
    1. config `prompts.versions.<agent>` (pinned)
    2. config `prompts.default_version` if that file exists
    3. highest semantic version present on disk

Every load returns the id, version and a content hash, all of which land in
the execution trace — so an artifact can always be traced to the exact prompt
text that produced it, even if a file is later edited.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_VERSION_RE = re.compile(r"^v(\d+)\.(\d+)$")


class PromptNotFoundError(FileNotFoundError):
    pass


@dataclass(frozen=True)
class LoadedPrompt:
    prompt_id: str      # agent name, e.g. "research"
    version: str        # "v1.0"
    text: str
    content_hash: str   # sha256[:12] of text
    path: Path


class PromptRegistry:
    """Loads versioned prompt templates. One responsibility: prompt I/O."""

    def __init__(self, root: Path, pinned: dict[str, str] | None = None,
                 default_version: str | None = None) -> None:
        self._root = Path(root)
        self._pinned = pinned or {}
        self._default_version = default_version

    def available_versions(self, prompt_id: str) -> list[str]:
        directory = self._root / prompt_id
        if not directory.is_dir():
            return []
        versions = [p.stem for p in directory.glob("v*.md")
                    if _VERSION_RE.match(p.stem)]
        return sorted(versions, key=_sort_key)

    def resolve_version(self, prompt_id: str) -> str:
        available = self.available_versions(prompt_id)
        if not available:
            raise PromptNotFoundError(
                f"no prompt versions found for '{prompt_id}' under {self._root}")
        pinned = self._pinned.get(prompt_id)
        if pinned:
            if pinned not in available:
                raise PromptNotFoundError(
                    f"prompts.versions.{prompt_id}='{pinned}' not found "
                    f"(available: {', '.join(available)})")
            return pinned
        if self._default_version and self._default_version in available:
            return self._default_version
        return available[-1]

    def load(self, prompt_id: str) -> LoadedPrompt:
        version = self.resolve_version(prompt_id)
        path = self._root / prompt_id / f"{version}.md"
        text = path.read_text(encoding="utf-8")
        return LoadedPrompt(
            prompt_id=prompt_id, version=version, text=text,
            content_hash=hashlib.sha256(text.encode()).hexdigest()[:12],
            path=path)


def _sort_key(version: str) -> tuple[int, int]:
    match = _VERSION_RE.match(version)
    if not match:
        return (0, 0)
    return (int(match.group(1)), int(match.group(2)))

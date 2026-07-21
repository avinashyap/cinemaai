"""Specialist skill loading — optional grounding for deliverable sections.

A "skill" is a markdown brief that deepens a specialist's expertise beyond the
one-line roster brief. They are optional: a section is produced from the
specialist's persona and domain brief when no skill file is present, so nothing
here is required for the deliverable to work.

Skills live under a directory named by CINEMAAI_SKILLS_DIR (default: the repo's
frontend/public/skills, which the shipped app already ships). Extensible: drop a
`<owner>.md` file in and it is picked up, cached, on next load.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

# Maps an internal owner key to its skill filename stem, mirroring the frontend.
_OWNER_FILE = {
    "Strategy": "strategy-director",
    "Marketing": "marketing-director",
    "Client Success": "client-success",
    "Production": "production-supervisor",
    "Sales": "sales-director",
    "Creative": "creative-director",
}


def _skills_dir() -> Path:
    override = os.environ.get("CINEMAAI_SKILLS_DIR")
    if override:
        return Path(override)
    # Four parents: skills.py → atlas → cinemaai → src → backend; then repo root.
    root = Path(__file__).resolve().parents[4]
    return root / "frontend" / "public" / "skills"


@lru_cache(maxsize=16)
def load_skill(owner: str) -> str | None:
    """The skill markdown for a department owner, or None if not present."""
    stem = _OWNER_FILE.get(owner)
    if not stem:
        return None
    path = _skills_dir() / f"{stem}.md"
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    # Cap: a whole skill file can be long; the section prompt only needs the
    # framing, and an oversized system prompt slows every section call.
    return text[:4000] or None

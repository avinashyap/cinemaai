"""Atlas's reasoning subsystems — ports of the engine.js pipeline.

Reasoning · Retrieval · Selection · Communication · Validation · Synthesis.

These decide which specialists wake, who leads, how they connect and what
Atlas says. The UI renders that decision directly — the agent ring, the
collaboration edges, the timeline ownership — so any behavioural difference
here is immediately visible on screen.

Every function is therefore a deliberate line-for-line port, including
ordering rules that look incidental. `sorted` is stable in Python and
`Array.prototype.sort` is stable in modern JS, so equal-scoring documents keep
their index order in both. That is why the ring lights up identically.
"""
from __future__ import annotations

from dataclasses import dataclass

from .roster import (AFFINITY, BRIEFS, KNOWLEDGE, KNOWLEDGE_BY_ID, OWNER_IDX,
                     OWNER_TO_NAME, SPECIALISTS, Brief, KnowledgeDoc)


@dataclass
class ScoredDoc:
    id: str
    score: int
    entry: KnowledgeDoc


class Reasoning:
    """Classify intent by scoring each knowledge domain against the utterance."""

    @staticmethod
    def classify(utterance: str) -> list[ScoredDoc]:
        # The JS pads with spaces before matching; keyword phrases such as
        # "who are we" rely on substring search over that padded string.
        padded = " " + (utterance or "").lower() + " "
        scored = []
        for doc in KNOWLEDGE:
            score = sum(1 for keyword in doc.keywords if keyword in padded)
            scored.append(ScoredDoc(id=doc.id, score=score, entry=doc))
        return scored


class Retrieval:
    """Pull the minimum set of documents needed — never the whole index."""

    @staticmethod
    def select(scored: list[ScoredDoc]) -> tuple[list[ScoredDoc], KnowledgeDoc]:
        hits = [s for s in scored if s.score > 0 and s.entry.owner != "Atlas"]
        # Descending by score, then by document priority. Stable, so ties fall
        # back to knowledge-index order in both languages.
        docs = sorted(hits, key=lambda s: (s.score, s.entry.priority),
                      reverse=True)
        # The Agency Playbook is always the fallback authority: on conflict,
        # the Playbook wins.
        return docs, KNOWLEDGE_BY_ID["playbook"]


#: Most specialists Atlas will put on a single request.
#:
#: Retrieval returns every document that scored above zero, and a broad brief
#: touches all of them — which woke the entire company for one question and read
#: as "Mercer, with Koto and Ines and Nova and Orion and Vale". A real executive
#: assigns a lead and one or two others; the rest stay on their own work. Docs
#: arrive sorted by relevance, so the cap keeps the strongest signals.
MAX_ENGAGED = 3


class Selection:
    """Decide which specialists wake, and who leads."""

    @staticmethod
    def choose(docs: list[ScoredDoc]) -> tuple[list[int], int | None, list[str]]:
        owners: list[str] = []
        for doc in docs:
            if doc.entry.owner not in owners:
                owners.append(doc.entry.owner)

        # With no signal at all, Strategy and Creative convene.
        active_owners = (owners or ["Strategy", "Creative"])[:MAX_ENGAGED]
        engaged = [OWNER_IDX[o] for o in active_owners if o in OWNER_IDX]
        primary = engaged[0] if engaged else None
        return engaged, primary, active_owners


class Communication:
    """Collaboration edges among the woken specialists."""

    @staticmethod
    def edges(engaged: list[int]) -> list[list[int]]:
        active = set(engaged)
        result: list[list[int]] = []
        for left, right in AFFINITY:
            a, b = OWNER_IDX.get(left), OWNER_IDX.get(right)
            if a in active and b in active:
                result.append([a, b])

        if not engaged:
            return result

        # The lead is always connected to every collaborator, even when no
        # natural affinity exists — otherwise a specialist can appear engaged
        # but visually detached from the mission.
        lead = engaged[0]
        for idx in engaged:
            if idx == lead:
                continue
            connected = any((e[0] == lead and e[1] == idx)
                            or (e[1] == lead and e[0] == idx) for e in result)
            if not connected:
                result.append([lead, idx])
        return result


class Validation:
    """Confidence per specialist, adjusted by how strongly its domain matched."""

    @staticmethod
    def confidence(owner: str, docs: list[ScoredDoc]) -> int:
        brief = BRIEFS.get(owner)
        base = brief.conf if brief else 85
        match = next((d for d in docs if d.entry.owner == owner), None)
        boost = min(6, match.score * 2) if match else 0
        return min(97, base + boost)


class Synthesis:
    """Merge specialist outputs into one coherent Atlas voice.

    Uses each specialist's real name — never the internal department string —
    gives the actual result, and never restates the user's request.
    """

    @staticmethod
    def respond(owners: list[str]) -> str:
        if not owners:
            return ""
        lead = owners[0]
        support = owners[1:]
        lead_name = OWNER_TO_NAME.get(lead, lead)
        support_names = [OWNER_TO_NAME.get(o, o) for o in support]

        if support_names:
            verb = "are" if len(support_names) > 1 else "is"
            support_sentence = (f" {' and '.join(support_names)} {verb} "
                                f"already weighing in.")
        else:
            support_sentence = ""

        brief = BRIEFS.get(lead)
        lead_out = (brief.output if brief else "").rstrip(".")
        return f"{lead_name}'s on it — {lead_out}.{support_sentence}"


def brief_for(owner: str, docs: list[ScoredDoc]) -> dict:
    """The per-specialist brief attached to a plan."""
    brief: Brief = BRIEFS[owner]
    return {
        "role": owner,
        "objective": brief.objective,
        "reasoning": list(brief.reasoning),
        "output": brief.output,
        "conf": Validation.confidence(owner, docs),
    }


def specialist_direct(idx: int) -> dict:
    """Direct brief when the user pins a specialist in Specialist Mode."""
    owner = SPECIALISTS[idx].owner
    entry = next((k for k in KNOWLEDGE if k.owner == owner), None)
    brief = BRIEFS[owner]
    return {
        "role": owner,
        "objective": brief.objective,
        "reasoning": list(brief.reasoning),
        "output": brief.output,
        "conf": brief.conf,
        "source": entry.title if entry else "Agency Playbook",
    }

"""Deliverable production — the end-to-end creative work product.

When the user gives Atlas a real creative task ("create a launch campaign for
a fintech brand film"), Atlas does not answer in one paragraph. He assembles a
structured, presentation-ready deliverable: each engaged specialist contributes
a real section of their own discipline, and Atlas frames the whole thing.

The arc the user experiences:

    Conversation → Planning → Collaboration → Creation → Review → Presentation

This module owns the CONTRACT (Section, Deliverable), the PROMPTS (one per
specialist section, one for Atlas's framing) and the FALLBACKS (real, in-voice
text when no model is configured, so the whole experience is demoable offline).

The narrator is always Atlas. Section bodies are work product — a positioning
statement, a creative concept, a production plan — not a specialist talking to
the user. Attribution is a label ("Strategy · Mercer"); the voice is Atlas's.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .prompts import sanitize
from .roster import BRIEFS, SPECIALISTS, VOICE


# --------------------------------------------------------------------- contract
@dataclass
class Section:
    """One specialist's contribution to the deliverable."""

    id: str
    title: str
    owner: str          # specialist name — Mercer, Nova, …
    role: str
    domain: str         # internal owner key — Strategy, Creative, …
    body: str = ""
    fallback: bool = False   # produced from a template rather than a model

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "owner": self.owner,
                "role": self.role, "domain": self.domain, "body": self.body,
                "fallback": self.fallback}


@dataclass
class Deliverable:
    """A finished, presentation-ready work product."""

    brief: str
    title: str
    subtitle: str
    sections: list[Section] = field(default_factory=list)
    summary: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {
            "brief": self.brief,
            "title": self.title,
            "subtitle": self.subtitle,
            "sections": [s.to_dict() for s in self.sections],
            "summary": self.summary,
            "createdAt": self.created_at,
            "director": "Atlas",
        }


# ---------------------------------------------------------- deliverable shaping
#: Each specialist's section, by discipline: the heading and what the section is.
_SECTION_SPEC = {
    "Strategy": ("Positioning & Strategy",
                 "the core positioning angle, the audience it speaks to, and "
                 "the sequence to bring it to market"),
    "Creative": ("Creative Direction",
                 "the creative concept and treatment — the idea, the tone, and "
                 "how it looks and feels on screen"),
    "Production": ("Production Plan",
                   "how this gets built — the pipeline, the shots or assets, "
                   "and the quality bar"),
    "Marketing": ("Growth & Distribution",
                  "the channels, the campaign shape, and how attention becomes "
                  "pipeline"),
    "Sales": ("Commercial Approach",
              "how this is positioned commercially and taken to the buyer"),
    "Client Success": ("Engagement & Delivery",
                       "the delivery plan, the milestones, and how the "
                       "relationship is managed"),
}


def title_for(brief: str) -> tuple[str, str]:
    """A project title and subtitle, derived instantly from the brief.

    Templated on purpose — the title should appear the moment work starts, with
    no model latency in front of it.
    """
    clean = re.sub(r"^\s*(please\s+)?(create|generate|produce|build|make|"
                   r"draft|design|develop|write|put together)\s+(me\s+|us\s+|"
                   r"a\s+|an\s+|the\s+)?", "", brief.strip(), flags=re.I)
    clean = clean.rstrip(".!?").strip() or "Creative Brief"
    title = clean[:1].upper() + clean[1:]
    return title, "A CinemaAI production, directed by Atlas"


def plan_sections(engaged: list[int]) -> list[Section]:
    """The empty section shells, one per engaged specialist, in plan order."""
    sections: list[Section] = []
    for idx in engaged:
        spec = SPECIALISTS[idx]
        heading, _ = _SECTION_SPEC.get(
            spec.owner, (spec.role, "their contribution"))
        sections.append(Section(
            id=spec.owner.lower().replace(" ", "-"),
            title=heading, owner=spec.name, role=spec.role, domain=spec.owner))
    return sections


# ------------------------------------------------------------------- prompts
def compose_section_prompt(section: Section, brief: str,
                           skill: str | None = None) -> dict:
    """One specialist producing their real section of the deliverable."""
    _, what = _SECTION_SPEC.get(section.domain, (section.role, "your part"))
    persona = VOICE.get(section.domain, VOICE["Atlas"]).persona

    grounding = (
        f"You are drawing on {section.owner}'s expertise as {section.role}. "
        f"Their working style is {persona}.")
    if skill:
        grounding += f"\n\nTheir skill:\n{skill}"

    system = "\n\n".join([
        "You produce one section of a premium creative deliverable for "
        "CinemaAI, a creative studio.",
        grounding,
        f"Write the '{section.title}' section: {what}.",
        "Write the actual work — real, specific, opinionated content a client "
        "would pay for. Concrete angles, real lines, real numbers where they "
        "fit. 2-4 tight paragraphs, or a short lead paragraph plus 3-5 crisp "
        "bullet points (use '- ' for bullets). No preamble, no 'here is', no "
        "restating the brief, no sign-off. Just the section.",
    ])
    return {
        "system": system,
        "prompt": f'The brief: "{sanitize(brief)}"',
        "temperature": 0.7,
        "maxTokens": 420,
    }


def compose_framing_prompt(brief: str, sections: list[Section]) -> dict:
    """Atlas's spoken framing — the closing narration over the finished work."""
    team = ", ".join(f"{s.owner} on {s.title.lower()}" for s in sections)
    system = "\n\n".join([
        f"You are Atlas, the operating system of CinemaAI — {VOICE['Atlas'].persona}.",
        "Your team just finished a deliverable. Give the client a short, "
        "confident closing — what you've built and why it works — in 2-3 "
        "spoken sentences. Refer to your specialists by name in the third "
        "person (you delegated; they executed). Open with the substance, no "
        "preamble. You are the only one speaking.",
    ])
    return {
        "system": system,
        "prompt": (f'The brief was: "{sanitize(brief)}". Your team and their '
                   f"parts: {team}."),
        "temperature": 0.6,
        "maxTokens": 200,
    }


# ------------------------------------------------------------------ fallbacks
def section_fallback(section: Section) -> str:
    """A real, in-domain section when no model is available.

    Not a placeholder — it is the specialist's brief turned into usable section
    text, so the deliverable is coherent and demoable with no key.
    """
    brief = BRIEFS.get(section.domain)
    if not brief:
        return "Prepared by the team."
    lines = [brief.objective]
    lines.extend(f"- {step}" for step in brief.reasoning)
    lines.append(f"Deliverable: {brief.output}")
    return "\n".join(lines)


def framing_fallback(brief: str, sections: list[Section]) -> str:
    """Atlas's closing when no model is available."""
    leads = ", ".join(s.owner for s in sections[:-1])
    last = sections[-1].owner if sections else "the team"
    who = f"{leads} and {last}" if leads else last
    return (f"Here's the plan, end to end. {who} each took a piece and I've "
            f"pulled it together — it's ready to take forward.")


def spoken_intro(sections: list[Section]) -> str:
    """Atlas's opening, spoken the instant work begins. Templated, real names."""
    if not sections:
        return "On it. Give me a moment to pull this together."
    lead = sections[0]
    others = sections[1:]
    who = f"{lead.owner} leads"
    if others:
        who += ", with " + _join([s.owner for s in others])
    return (f"On it. {who} — I'll bring you the finished piece in a moment.")


def _join(names: list[str]) -> str:
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} and {names[-1]}"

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
    is_review: bool = False  # the closing executive review (Vale)

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "owner": self.owner,
                "role": self.role, "domain": self.domain, "body": self.body,
                "fallback": self.fallback, "isReview": self.is_review}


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


# ---------------------------------------------------------- collaboration graph
# NOT a fixed production chain. Atlas picks a lead (the plan's primary), and the
# lead pulls in only the collaborators the task genuinely needs. Different leads
# produce different sequences, so the organisation stays believable. Vale (Client
# Success) always closes with an executive review.
#
# Verified against the brief's examples:
#   Marketing  Ines → Nova → Koto → Vale      Strategy  Mercer → Orion → Vale
#   Creative   Nova → Koto → Vale             Sales     Orion → Mercer → Vale
_COLLABORATION = {
    "Strategy": ("Sales",),
    "Marketing": ("Creative", "Production"),
    "Creative": ("Production",),
    "Production": ("Creative",),
    "Sales": ("Strategy",),
    "Client Success": ("Strategy",),
}
_REVIEWER = "Client Success"

#: Concise, human-readable status lines shown while a specialist is active — the
#: story the UI tells, never engineering logs.
STATUS_LINES = {
    "Strategy": ("Framing the positioning", "Mapping the prediction gap",
                 "Sequencing the launch"),
    "Marketing": ("Developing marketing strategy", "Finding the target audience",
                  "Analysing competitors"),
    "Creative": ("Creating the campaign concept", "Developing the story",
                 "Building the visual language"),
    "Production": ("Planning production", "Preparing the storyboard",
                   "Optimising the production pipeline"),
    "Sales": ("Qualifying the opportunity", "Building the business case",
              "Shaping the offer"),
    "Client Success": ("Reviewing quality", "Checking consistency",
                       "Approving final delivery"),
}


#: Focused keywords for choosing the deliverable LEAD — what kind of work is
#: this? Kept separate from the knowledge-index routing (which owns the ring and
#: is shared with engine.js): that scoring answers "which document", which is not
#: the same as "who should lead the piece". Checked in priority order; first
#: domain to score wins, so more specific creative/marketing intents beat a
#: generic "build".
_LEAD_KEYWORDS = (
    ("Marketing", ("marketing", "campaign", "growth", "audience", "demand",
                   "go to market", "go-to-market", "channels", "social media",
                   "advertising campaign", "email campaign")),
    ("Creative", ("creative", "film", "concept", "story", "storytelling",
                  "visual", "cinematic", "brand film", "spot", "advert",
                  "treatment", "trailer", "video", "commercial", "aesthetic")),
    ("Sales", ("sales", "proposal", "pitch deck", "pitch", "deal", "prospect",
               "outreach", "quote", "rfp", "cold email")),
    ("Strategy", ("strategy", "positioning", "position ", "differentiate",
                  "differentiation", "roadmap", "go-to-market strategy")),
    ("Production", ("production", "storyboard", "edit", "render", "footage",
                    "pipeline", "shoot", "post-production", "vfx")),
)


def choose_lead(utterance: str, fallback: str = "Strategy") -> str:
    """Pick the lead specialist's domain for a deliverable.

    Task-driven and dynamic: a marketing brief leads with Marketing, a film with
    Creative, a proposal with Sales. Falls back to the plan's primary domain when
    nothing distinctive matches, so it never guesses wildly.
    """
    text = f" {(utterance or '').lower()} "
    best_domain, best_score = None, 0
    for domain, keywords in _LEAD_KEYWORDS:
        score = sum(1 for kw in keywords if kw in text)
        if score > best_score:
            best_domain, best_score = domain, score
    return best_domain or fallback


def build_sequence(lead_domain: str) -> list[str]:
    """The collaboration sequence for a lead: lead → its collaborators → Vale.

    Dynamic and lead-driven, so each task produces its own believable sequence.
    """
    ordered: list[str] = []
    for domain in (lead_domain, *_COLLABORATION.get(lead_domain, ())):
        if domain not in ordered:
            ordered.append(domain)
    # Vale reviews last — always the final voice before Atlas returns.
    ordered = [d for d in ordered if d != _REVIEWER]
    ordered.append(_REVIEWER)
    return ordered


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


_BY_OWNER = {s.owner: s for s in SPECIALISTS}


def sequence_sections(sequence: list[str]) -> list[Section]:
    """One section shell per specialist in the collaboration sequence.

    The final specialist (Vale) is a review, titled accordingly.
    """
    sections: list[Section] = []
    for pos, domain in enumerate(sequence):
        spec = _BY_OWNER.get(domain)
        if spec is None:
            continue
        is_review = (pos == len(sequence) - 1 and domain == _REVIEWER
                     and len(sequence) > 1)
        heading = ("Executive Review" if is_review
                   else _SECTION_SPEC.get(domain, (spec.role, ""))[0])
        section = Section(
            id=domain.lower().replace(" ", "-"),
            title=heading, owner=spec.name, role=spec.role, domain=domain)
        section.is_review = is_review
        sections.append(section)
    return sections


def plan_sections(engaged: list[int]) -> list[Section]:
    """Section shells for an explicit list of specialist indices (legacy path)."""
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
def status_lines_for(domain: str) -> list[str]:
    """The human-readable status lines shown while this specialist works."""
    return list(STATUS_LINES.get(domain, ("Working",)))


def compose_review_prompt(brief: str, sections: list["Section"]) -> dict:
    """Vale's executive review — a short, confident sign-off over the work."""
    parts = ", ".join(f"{s.owner}'s {s.title.lower()}"
                      for s in sections if not s.is_review)
    system = "\n\n".join([
        "You are the executive reviewer at CinemaAI, giving the final "
        "sign-off on a deliverable — the quality, the consistency, and that "
        "it is ready to present.",
        "Write 2-3 tight sentences: what is strong, that it holds together, "
        "and your approval. Confident and specific, no preamble, no restating "
        "the brief.",
    ])
    return {
        "system": system,
        "prompt": f'The brief: "{sanitize(brief)}". The work reviewed: {parts}.',
        "temperature": 0.5,
        "maxTokens": 200,
    }


def review_fallback(sections: list["Section"]) -> str:
    return ("Reviewed end to end — the positioning, the concept and the "
            "production plan hold together and stay on standard. Approved and "
            "ready to present.")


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

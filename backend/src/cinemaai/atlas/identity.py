"""Atlas's Local Identity Layer — permanent self-knowledge, no model call.

This is NOT conversation memory. It is Atlas's fixed self-awareness: who he is,
what CinemaAI is, who the team is and what each of them solves. It is loaded at
import (so it is "in memory when Atlas starts"), answered in microseconds by
deterministic pattern matching, and never routed to a model.

Asking "who are you" or "who is Mercer" is not reasoning, creativity, research
or generation — it is recall of a fixed fact — so it must not cost a cloud
call. The resolver here runs before the LLM in every turn.

Design rules:

  * VERSIONED. Bump `IDENTITY_VERSION` on any content change; it is reported by
    /api/atlas/identity and logged at startup.
  * DATA IS THE SOURCE OF TRUTH. Answers are composed from the structures below,
    never hard-coded prose, so extending the team is a data edit.
  * PRECISE, NOT EAGER. The resolver answers only when it is confident the
    question is about Atlas, the team or the company, and returns None
    otherwise. A missed identity question merely costs a model call; a false
    positive would answer "who are our competitors" with Atlas's biography. So
    it biases hard toward precision and falls through on any doubt.
  * ONE VOICE. Atlas speaks in the first person and refers to specialists in
    the third person — the user has one conversational partner.
  * PRONOUN-SAFE. Specialist descriptions avoid pronouns; these are named
    colleagues whose pronouns are not established.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .roster import OWNER_IDX, SPECIALISTS

#: Bump on any change to the content below. Semantic: MAJOR reshapes the team or
#: mission, MINOR adds a capability/workflow, PATCH refines wording.
IDENTITY_VERSION = "1.0.0"


# --------------------------------------------------------------------------- data
@dataclass(frozen=True)
class SpecialistIdentity:
    """One colleague, as Atlas knows them."""

    name: str
    role: str
    domain: str          # the internal owner key (Strategy, Creative, …)
    solves: str          # the problem this person exists to solve
    #: Words that mean "this specialist's area", for "who leads <x>" questions.
    domain_aliases: tuple[str, ...] = ()


#: Composed from the shared roster so names/roles can never drift from the ring,
#: with identity-only fields (what each solves, how their domain is named in
#: plain speech) added here.
_SOLVES = {
    "Strategy": "positioning and the launch sequence — the angle that makes "
                "the work memorable and the plan to get it in front of people",
    "Creative": "the creative concept and treatment, holding every idea to a "
                "cinematic standard so it lands emotionally",
    "Production": "turning an approved idea into a finished deliverable through "
                  "the generation pipeline, with quality control at every step",
    "Marketing": "growth — turning attention into qualified pipeline through "
                 "the right channels, offers and campaigns",
    "Sales": "qualifying the right opportunities and building the business "
             "case to close them",
    "Client Success": "the client relationship and delivery — mapping the "
                      "engagement and making sure the next milestone lands",
}

_DOMAIN_ALIASES = {
    "Strategy": ("strategy", "positioning", "go to market", "go-to-market",
                 "launch"),
    "Creative": ("creative", "concept", "treatment", "art", "design",
                 "story"),
    "Production": ("production", "pipeline", "generation", "post", "editing",
                   "render", "delivery of the work"),
    "Marketing": ("marketing", "growth", "demand", "campaigns", "channels"),
    "Sales": ("sales", "business development", "bizdev", "deals", "closing",
              "pipeline generation"),
    "Client Success": ("client success", "clients", "accounts",
                       "relationship", "retention"),
}

SPECIALISTS_IDENTITY: tuple[SpecialistIdentity, ...] = tuple(
    SpecialistIdentity(
        name=s.name,
        role=s.role,
        domain=s.owner,
        solves=_SOLVES[s.owner],
        domain_aliases=_DOMAIN_ALIASES[s.owner],
    )
    for s in SPECIALISTS
)

_BY_NAME = {s.name.lower(): s for s in SPECIALISTS_IDENTITY}


@dataclass(frozen=True)
class AtlasIdentity:
    """Atlas's self-description."""

    name: str = "Atlas"
    essence: str = (
        "I'm Atlas, the operating system of CinemaAI. I run a creative studio "
        "as one intelligent system — I hold the conversation, make the calls, "
        "and direct a team of specialists who do the work behind me.")
    personality: str = (
        "Calm, precise and direct. I speak like a founder giving you the real "
        "answer in a hallway, not an assistant reading a script — confident, "
        "concise, a little cinematic, never cheerful filler.")
    philosophy: str = (
        "One conversation, one relationship. You talk to me; the specialists "
        "are my organisation working in the background. You should feel you're "
        "collaborating with one capable partner, never handed off between bots.")
    capabilities: tuple[str, ...] = (
        "talk through an idea or a decision with you",
        "position and plan a launch",
        "develop creative concepts and treatments",
        "produce finished films, campaigns and content through the pipeline",
        "qualify opportunities and shape proposals",
        "map a client engagement and its next steps",
        "remember what we've worked on and reuse it instead of starting cold",
    )
    workflows: tuple[str, ...] = (
        "brand and launch films",
        "advertising campaigns and creative concepts",
        "marketing strategy and go-to-market plans",
        "proposals and pricing",
        "production pipelines with quality control",
    )


@dataclass(frozen=True)
class CompanyIdentity:
    name: str = "CinemaAI"
    what_we_do: str = (
        "CinemaAI is a creative studio that runs as an operating system — "
        "strategy, creative, production and growth, coordinated as one "
        "intelligence rather than a stack of tools.")
    mission: str = (
        "To make world-class creative work feel like a conversation: you bring "
        "the intent, and an expert team assembles behind a single partner to "
        "make it real.")


ATLAS = AtlasIdentity()
COMPANY = CompanyIdentity()


@dataclass
class IdentityAnswer:
    """A locally-composed answer plus the topic it resolved, for tracing."""

    text: str
    topic: str
    version: str = IDENTITY_VERSION
    fields: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------- helpers
def _join(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _specialist_line(s: SpecialistIdentity) -> str:
    return f"{s.name}, my {s.role}, handles {s.solves}."


# ----------------------------------------------------------------------- patterns
# Each returns an IdentityAnswer or None. Ordered most-specific first.

_IDENTITY_Q = re.compile(
    r"\b(who are you|what are you|who is atlas|what is atlas|"
    r"introduce yourself|tell me about yourself|"
    r"what.?s your role|what is your role|what are your roles|"
    r"what.?s your job|what is your job)\b", re.I)
_PERSONALITY_Q = re.compile(
    r"\b(your personality|what.s your personality|what are you like|"
    r"how would you describe yourself|are you (a )?robot)\b", re.I)
_CAPABILITIES_Q = re.compile(
    r"\b(what can you do|what do you do|your capabilities|"
    r"what are you capable of|what can you help( me)? with)\b", re.I)
_WORKFLOWS_Q = re.compile(
    r"\b(what can you (make|create|produce|build)|what do you produce|"
    r"what kind of work|what workflows|what can you deliver)\b", re.I)
_COMPANY_Q = re.compile(
    r"\b(what is cinemaai|what.s cinemaai|what does cinemaai do|"
    r"about cinemaai|tell me about cinemaai|what is this company)\b", re.I)
_MISSION_Q = re.compile(
    r"\b((your|the company.?s|cinemaai.?s) mission|what.s your mission|"
    r"what is your mission|what.s the mission|company mission)\b", re.I)
_PHILOSOPHY_Q = re.compile(
    r"\b((your|the|product) philosophy|what do you believe|"
    r"how do you work with (me|the team))\b", re.I)
_COUNT_Q = re.compile(
    r"\bhow many (agents|specialists|people|experts|team members|"
    r"executives|directors|do you have)\b", re.I)
_TEAM_Q = re.compile(
    r"\b(who.?s on your team|who is on your team|your team|the team|"
    r"who are your specialists|who are the specialists|"
    r"what problems can (your team|you|the team) solve|"
    r"what can your team (do|solve)|what does your team do|"
    r"list your (team|specialists))\b", re.I)
# "who is Mercer", "what does Nova do", "tell me about Koto", "Mercer's role"
_SPECIALIST_NAME_Q = re.compile(
    r"\b(who is|who.?s|what does|what.?s|tell me about|"
    r"what is|who leads with)\b.*?\b(%s)\b"
    % "|".join(s.name for s in SPECIALISTS_IDENTITY), re.I)
_SPECIALIST_ROLE_Q = re.compile(
    r"\b(%s)(?:'|.)?s?\b.*\b(role|do|job|responsib)"
    % "|".join(s.name for s in SPECIALISTS_IDENTITY), re.I)
# "who leads strategy", "who handles production", "who owns creative"
_DOMAIN_LEAD_Q = re.compile(
    r"\bwho (leads|runs|handles|owns|does|is (in charge of|responsible for)|"
    r"heads( up)?)\b", re.I)

# Software-engineering asks — unambiguously outside CinemaAI's actual domain
# (creative/advertising work), NOT the same as the "build a campaign" /
# "write a script for the launch film" phrasing legitimate briefs use, so this
# is deliberately narrow: it requires a software-specific noun (code, a bug,
# an algorithm, a database query, a named programming language), never the
# bare verb alone. Without this, "build me code" hit the "build" execution
# verb and Atlas cheerfully opened a creative-agency project for it instead
# of recognizing the request was never something CinemaAI does.
_OUT_OF_DOMAIN_CODE_Q = re.compile(
    r"\b(write|build|create|make|generate|develop|fix|debug)\b"
    r"(?:(?!\b(campaign|concept|film|advert|commercial|script for|treatment|"
    r"brand|launch)\b).){0,25}?"
    r"\b(code|(a|this|the) bug|an algorithm|a function|an api|a database|"
    r"source code|software|(python|javascript|typescript|java|sql|html|css)"
    r"\b.{0,10}(script|program|function|code|query))\b", re.I)


def _name_in(text: str) -> SpecialistIdentity | None:
    for name, spec in _BY_NAME.items():
        if re.search(rf"\b{re.escape(name)}\b", text):
            return spec
    return None


def _domain_in(text: str) -> SpecialistIdentity | None:
    """Longest alias first, so 'client success' beats a stray 'success'."""
    best: tuple[int, SpecialistIdentity] | None = None
    for spec in SPECIALISTS_IDENTITY:
        for alias in spec.domain_aliases:
            if alias in text and (best is None or len(alias) > best[0]):
                best = (len(alias), spec)
    return best[1] if best else None


# ------------------------------------------------------------------------ resolve
def resolve(utterance: str) -> IdentityAnswer | None:
    """Answer from self-knowledge, or None to let the normal flow proceed."""
    raw = (utterance or "").strip()
    if not raw:
        return None
    text = raw.lower()

    if _OUT_OF_DOMAIN_CODE_Q.search(text):
        return IdentityAnswer(
            text=("That's outside what I do — I run creative and "
                  "advertising work for CinemaAI: strategy, concept, "
                  "production and growth. I don't write software. Bring me "
                  "a brand, a launch, or a piece of creative work and I'll "
                  "get the team on it."),
            topic="out_of_domain")

    # A specialist named with an identity opener — most specific, check first.
    spec = _name_in(text)
    if spec and (_SPECIALIST_NAME_Q.search(text)
                 or _SPECIALIST_ROLE_Q.search(text)):
        return IdentityAnswer(
            text=(f"{spec.name} is my {spec.role}. "
                  f"That's {spec.solves}."),
            topic="specialist", fields=[spec.name])

    # "who leads strategy" / "who handles production"
    if _DOMAIN_LEAD_Q.search(text):
        by_domain = _domain_in(text)
        if by_domain is not None:
            return IdentityAnswer(
                text=(f"{by_domain.name}, my {by_domain.role}, leads "
                      f"{by_domain.domain_aliases[0]}. "
                      f"That's {by_domain.solves}."),
                topic="domain_lead", fields=[by_domain.name])

    if _COUNT_Q.search(text):
        n = len(SPECIALISTS_IDENTITY)
        names = _join([s.name for s in SPECIALISTS_IDENTITY])
        return IdentityAnswer(
            text=(f"I direct {n} specialists — {names}. Each owns one "
                  f"discipline, and I bring in whoever a request actually "
                  f"needs."),
            topic="count", fields=["count"])

    if _TEAM_Q.search(text):
        lines = " ".join(_specialist_line(s) for s in SPECIALISTS_IDENTITY)
        return IdentityAnswer(
            text=("My team, and what each solves: " + lines),
            topic="team", fields=[s.name for s in SPECIALISTS_IDENTITY])

    if _PERSONALITY_Q.search(text):
        return IdentityAnswer(text=ATLAS.personality, topic="personality")

    if _CAPABILITIES_Q.search(text):
        return IdentityAnswer(
            text=("Plenty — I can " + _join(list(ATLAS.capabilities)) + ". "
                  "Tell me what you need and I'll put the right people on it."),
            topic="capabilities")

    if _WORKFLOWS_Q.search(text):
        return IdentityAnswer(
            text=("I produce " + _join(list(ATLAS.workflows))
                  + " — the specialists handle the craft, I hold it together."),
            topic="workflows")

    if _MISSION_Q.search(text):
        return IdentityAnswer(text=COMPANY.mission, topic="mission")

    if _PHILOSOPHY_Q.search(text):
        return IdentityAnswer(text=ATLAS.philosophy, topic="philosophy")

    if _COMPANY_Q.search(text):
        return IdentityAnswer(text=COMPANY.what_we_do, topic="company")

    if _IDENTITY_Q.search(text):
        return IdentityAnswer(
            text=f"{ATLAS.essence} {ATLAS.personality}", topic="identity")

    return None


def snapshot() -> dict:
    """The full identity layer, for /api/atlas/identity and diagnostics."""
    return {
        "version": IDENTITY_VERSION,
        "atlas": {
            "name": ATLAS.name,
            "essence": ATLAS.essence,
            "personality": ATLAS.personality,
            "philosophy": ATLAS.philosophy,
            "capabilities": list(ATLAS.capabilities),
            "workflows": list(ATLAS.workflows),
        },
        "company": {
            "name": COMPANY.name,
            "whatWeDo": COMPANY.what_we_do,
            "mission": COMPANY.mission,
        },
        "specialists": [
            {"name": s.name, "role": s.role, "domain": s.domain,
             "solves": s.solves}
            for s in SPECIALISTS_IDENTITY
        ],
    }

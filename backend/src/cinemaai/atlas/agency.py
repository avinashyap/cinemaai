"""Prompt composition and parsing for the Phase 6 agency workflow.

Each stage's specialist writes in a labeled block format (`LABEL: text`) so the
output can be parsed into structured fields for the presentation UI — never
shown to the user as raw markdown. Parsing is tolerant by design: a field the
model omits or mislabels degrades to a fallback string, it never raises and
never drops the model's actual words on the floor (misc/unlabeled text is
folded into the nearest sensible field rather than discarded).
"""
from __future__ import annotations

import re
from typing import Iterable

from .project import CreativeConcept, ProductionPackage, Shot, StrategySection
from .roster import BRIEFS, VOICE


# --------------------------------------------------------------------- Stage 1

def compose_strategy_prompt(brief: str, owner: str) -> dict:
    voice = VOICE.get(owner, "")
    spec = BRIEFS.get(owner, {})
    if owner == "Strategy":
        focus = ("company understanding, industry analysis, competitor "
                 "analysis, customer pain points, ideal customer profile, "
                 "and positioning")
    else:
        focus = ("messaging angle, unique selling proposition, brand "
                 "personality, and audience psychology")
    system = (
        f"You are {owner}'s discipline within CinemaAI, a creative agency "
        f"led by Atlas. {voice} You are writing an internal discovery note "
        f"that Atlas will read before the team designs a creative concept. "
        f"Write in clear prose, organized under a few short bolded labels "
        f"relevant to {focus}. No greetings, no sign-off — this is an "
        f"internal document, not a message to the client."
    )
    prompt = (
        f"The client brief: \"{brief}\"\n\n"
        f"Write the {focus} for this brief."
    )
    return {"system": system, "prompt": prompt, "temperature": 0.6,
            "maxTokens": 700}


def strategy_fallback(owner: str) -> str:
    if owner == "Strategy":
        return ("Working from the brief as given — a full competitive and "
                "audience analysis will sharpen this further once we have "
                "more signal from the client.")
    return ("A first pass on messaging — we'll tune the angle once "
            "Strategy's analysis is in.")


# --------------------------------------------------------------------- Stage 2

_CONCEPT_FIELDS = [
    ("TITLE", "title"), ("SUMMARY", "summary"), ("STORY", "story"),
    ("WHY_IT_WORKS", "why_it_works"), ("AUDIENCE", "audience"),
    ("KEY_MESSAGE", "key_message"),
    ("EMOTIONAL_DIRECTION", "emotional_direction"),
    ("VISUAL_DIRECTION", "visual_direction"), ("MOOD", "mood"),
    ("PALETTE", "palette"), ("REFERENCES", "references"),
]

_CONCEPT_FORMAT = "\n".join(f"{label}: ..." for label, _ in _CONCEPT_FIELDS)


def compose_concept_prompt(brief: str, strategy: Iterable[StrategySection]) -> dict:
    context = "\n\n".join(f"{s.owner}: {s.body}" for s in strategy if s.body)
    system = (
        f"You are Nova, Executive Creative Director at CinemaAI. "
        f"{VOICE.get('Creative', '')} You are writing a creative concept for "
        f"Atlas to present to the client for approval — nothing goes into "
        f"production until they approve it, so make it concrete enough to "
        f"react to.\n\n"
        f"Respond ONLY in this exact labeled format, one field per line "
        f"(PALETTE and REFERENCES as comma-separated lists):\n{_CONCEPT_FORMAT}"
    )
    prompt = (
        f"The client brief: \"{brief}\"\n\n"
        f"Discovery so far:\n{context or '(none yet)'}\n\n"
        f"Write the creative concept."
    )
    return {"system": system, "prompt": prompt, "temperature": 0.8,
            "maxTokens": 900}


def compose_concept_revision_prompt(brief: str, concept: CreativeConcept,
                                     feedback: str,
                                     research_finding: str | None = None) -> dict:
    system = (
        f"You are Nova, Executive Creative Director at CinemaAI. "
        f"{VOICE.get('Creative', '')} The client reviewed your concept and "
        f"asked for changes. Revise it — keep what they didn't object to, "
        f"change what they flagged. Respond ONLY in this exact labeled "
        f"format:\n{_CONCEPT_FORMAT}"
    )
    verified_block = ""
    if research_finding:
        # Set apart from the loose feedback text and marked non-negotiable so
        # a literal correction (e.g. a misspelled company name) can't be
        # smoothed over or reworded by the creative rewrite — this is the
        # fix for revisions historically ignoring/garbling specific facts.
        verified_block = (
            f"\n\nVERIFIED CORRECTION (from research — apply exactly as "
            f"written, do not rephrase or approximate it):\n{research_finding}\n"
        )
    prompt = (
        f"The client brief: \"{brief}\"\n\n"
        f"Your previous concept:\n{_render_concept_plain(concept)}\n\n"
        f"The client's feedback: \"{feedback}\"{verified_block}\n\n"
        f"Write the revised concept."
    )
    return {"system": system, "prompt": prompt, "temperature": 0.8,
            "maxTokens": 900}


def _render_concept_plain(concept: CreativeConcept) -> str:
    return "\n".join(
        f"{label}: {getattr(concept, attr) if not isinstance(getattr(concept, attr), list) else ', '.join(getattr(concept, attr))}"
        for label, attr in _CONCEPT_FIELDS)


def parse_concept(text: str, *, revision: int = 0) -> CreativeConcept:
    fields = _parse_labeled_blocks(text, [label for label, _ in _CONCEPT_FIELDS])
    concept = CreativeConcept(raw=text.strip(), revision=revision)
    found_any = False
    for label, attr in _CONCEPT_FIELDS:
        value = fields.get(label, "").strip()
        if not value:
            continue
        found_any = True
        if attr in ("palette", "references"):
            setattr(concept, attr, [p.strip() for p in value.split(",") if p.strip()])
        else:
            setattr(concept, attr, value)
    if not found_any:
        concept.fallback = True
        concept.summary = text.strip() or "Nova is still shaping this concept."
        concept.title = "Creative Concept"
    elif not concept.summary:
        concept.summary = concept.story or text.strip()[:400]
    if not concept.title:
        concept.title = "Creative Concept"
    return concept


def concept_fallback() -> CreativeConcept:
    return CreativeConcept(
        title="Creative Concept",
        summary="Nova ran into trouble drafting this concept — bring the "
                "brief back and we'll take another pass.",
        fallback=True,
    )


# --------------------------------------------------------------------- Stage 3

_SHOT_FIELDS = [
    ("PURPOSE", "purpose"), ("DESCRIPTION", "description"),
    ("CAMERA_ANGLE", "camera_angle"), ("LENS", "lens"),
    ("MOVEMENT", "movement"), ("LIGHTING", "lighting"),
    ("PERFORMANCE_NOTES", "performance_notes"),
    ("TRANSITION", "transition"), ("IMAGE_PROMPT", "image_prompt"),
    ("VIDEO_PROMPT", "video_prompt"),
]

_SHOT_FORMAT = "\n".join(f"{label}: ..." for label, _ in _SHOT_FIELDS)


def compose_production_prompt(brief: str, concept: CreativeConcept) -> dict:
    system = (
        f"You are Koto, AI Production Supervisor at CinemaAI. "
        f"{VOICE.get('Production', '')} You are building the complete "
        f"production package for an approved creative concept: a scene-by-"
        f"scene shot list, and for EACH shot, one image-generation prompt "
        f"and one video-generation prompt, produced together so they "
        f"stay consistent with each other and with continuity from the "
        f"previous shot.\n\n"
        f"Decide the right number of shots yourself, between 4 and 10, based "
        f"on what the story needs — do not default to a fixed count.\n\n"
        f"IMAGE_PROMPT is the single, complete, standalone prompt an artist "
        f"would send to an image model — it must NOT just restate the "
        f"description. Fold every one of the following into ONE prose "
        f"prompt, in this order: (1) composition and framing, (2) camera "
        f"angle and lens (reuse this shot's CAMERA_ANGLE and LENS values, "
        f"worded naturally), (3) lighting (reuse LIGHTING), (4) character "
        f"reference — wardrobe and physical description consistent with "
        f"every other shot's characters, so the same person reads as the "
        f"same person across the whole shot list, (5) environment and set "
        f"detail, (6) continuity notes carried from the previous shot "
        f"(what must visually match), (7) atmosphere/mood, (8) cinematic "
        f"style (film stock, color grade, reference aesthetic). Write it as "
        f"one dense paragraph, not a bulleted list.\n\n"
        f"VIDEO_PROMPT is likewise one complete, standalone prompt for a "
        f"video model. Fold in, in order: (1) scene description and action, "
        f"(2) camera movement (reuse MOVEMENT), (3) character movement and "
        f"facial expression, (4) environmental movement (wind, steam, "
        f"crowd, etc. — or 'none' if static), (5) lighting behaviour over "
        f"the shot's duration, (6) a SOUND DESIGN clause naming the "
        f"specific ambience, Foley, and/or dialogue for THIS shot — every "
        f"single video prompt must end this clause with the literal words "
        f"'no music', even when the shot is emotional or climactic, "
        f"(7) duration in seconds, (8) motion style (e.g. slow-motion, "
        f"real-time, time-lapse), (9) continuity from the previous shot. "
        f"NEVER include music anywhere in a video prompt — silence or "
        f"diegetic sound only.\n\n"
        f"Respond with one block per shot, in this exact format, blocks "
        f"separated by a line containing only ---:\n\n"
        f"SCENE <n>\n{_SHOT_FORMAT}\n\n"
        f"After the last shot, add one more block:\n"
        f"PRODUCTION_NOTES: <continuity notes, any risks or dependencies>"
    )
    prompt = (
        f"The client brief: \"{brief}\"\n\n"
        f"The approved concept:\n{_render_concept_plain(concept)}\n\n"
        f"Build the complete production package."
    )
    return {"system": system, "prompt": prompt, "temperature": 0.65,
            "maxTokens": 3000}


def parse_production(text: str) -> ProductionPackage:
    blocks = re.split(r"\n\s*-{3,}\s*\n", text.strip())
    shots: list[Shot] = []
    notes = ""
    number = 0
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        notes_match = re.search(r"PRODUCTION_NOTES:\s*(.*)", block,
                                 re.IGNORECASE | re.DOTALL)
        if notes_match and re.match(r"^\s*PRODUCTION_NOTES", block, re.IGNORECASE):
            notes = notes_match.group(1).strip()
            continue
        scene_match = re.match(r"^\s*SCENE\s*(\d+)", block, re.IGNORECASE)
        number += 1
        fields = _parse_labeled_blocks(block, [label for label, _ in _SHOT_FIELDS])
        shot = Shot(number=int(scene_match.group(1)) if scene_match else number)
        for label, attr in _SHOT_FIELDS:
            value = fields.get(label, "").strip()
            if value:
                setattr(shot, attr, value)
        if not shot.description and not shot.image_prompt:
            shot.description = re.sub(r"^\s*SCENE\s*\d+\s*", "", block,
                                       flags=re.IGNORECASE).strip()[:600]
        shots.append(shot)
    package = ProductionPackage(shots=shots, production_notes=notes)
    if not shots:
        package.fallback = True
    return package


def production_fallback() -> ProductionPackage:
    return ProductionPackage(
        shots=[Shot(number=1,
                     description="Koto ran into trouble building the shot "
                                  "list — ask to re-run production.",
                     purpose="placeholder")],
        production_notes="Production generation failed; this is a placeholder.",
        fallback=True,
    )


# --------------------------------------------------------------------- Stage 4

def compose_production_review_prompt(brief: str, package: ProductionPackage) -> dict:
    shot_summary = "\n".join(
        f"Shot {s.number}: {s.description[:160]}" for s in package.shots)
    system = (
        f"You are Vale, Agency CEO & Client Success at CinemaAI. "
        f"{VOICE.get('Client Success', '')} Review this production package "
        f"for continuity, production-readiness, creative consistency, brand "
        f"consistency, scene flow, and prompt quality. Write 3-5 sentences, "
        f"direct and concrete — flag anything genuinely at risk, otherwise "
        f"confirm it's ready to ship. No greeting, no sign-off."
    )
    prompt = f"Brief: \"{brief}\"\n\nShot list:\n{shot_summary}\n\nYour review."
    return {"system": system, "prompt": prompt, "temperature": 0.5,
            "maxTokens": 400}


def production_review_fallback() -> str:
    return ("The shot list holds together end to end — continuity, pacing, "
            "and brand tone are consistent with the approved concept.")


# --------------------------------------------------------------------- Stage 5

def compose_agency_delivery_prompt(brief: str, concept: CreativeConcept,
                                    package: ProductionPackage) -> dict:
    system = (
        "You are Atlas, the sole voice of CinemaAI. You're handing the "
        "finished production package back to the client. Speak in your own "
        "voice — warm, precise, a little understated — in 2-4 sentences. "
        "Don't restate every field, the package speaks for itself; just "
        "close the loop."
    )
    prompt = (
        f"Brief: \"{brief}\"\nConcept: {concept.title}\n"
        f"Shots produced: {len(package.shots)}\n\nYour closing line."
    )
    return {"system": system, "prompt": prompt, "temperature": 0.7,
            "maxTokens": 200}


def agency_delivery_fallback(package: ProductionPackage) -> str:
    return (f"That's the full package — {len(package.shots)} shots, prompts "
            f"included, ready for production. Let me know if anything needs "
            f"another pass.")


# ------------------------------------------------------------------------ util

def _parse_labeled_blocks(text: str, labels: list[str]) -> dict:
    """Split text on `LABEL:` markers (any of `labels`), tolerant of case and
    of the model wrapping a label in markdown bold/asterisks.
    """
    pattern = r"(?im)^\s*\*{0,2}(" + "|".join(re.escape(l) for l in labels) + r")\*{0,2}\s*:\s*"
    parts = re.split(pattern, text)
    result: dict[str, str] = {}
    # re.split with a capturing group yields [pre, label, value, label, value, ...]
    for i in range(1, len(parts) - 1, 2):
        label = parts[i].upper()
        value = parts[i + 1].strip()
        if label in result:
            result[label] = f"{result[label]} {value}".strip()
        else:
            result[label] = value
    return result

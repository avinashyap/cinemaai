"""Premium PDF export of an agency Project — the deliverable a user can take
away and share, independent of the browser session that produced it.

Deliberately presentation-only: this module reads a `Project.to_dict()`
payload and renders it. It never touches Atlas's decision logic, and it can
render a project at ANY stage — the user asked to be able to receive
strategy + concept content even before approval, not only the finished
package, so every section here is optional and renders only what exists.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timezone
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

# CinemaAI palette, adapted for print: dark ink on a light page rather than the
# dark UI theme, which is unreadable on paper. Copper stays the accent.
COPPER = colors.HexColor("#B8763A")
COPPER_DIM = colors.HexColor("#8A5A30")
INK = colors.HexColor("#1E1B18")
INK_SOFT = colors.HexColor("#4A453F")
RULE = colors.HexColor("#D8C9B5")
CARD_BG = colors.HexColor("#FAF6F0")
CARD_BORDER = colors.HexColor("#E4D2B8")

SITE_URL = "cinemaai.ca"

_STYLES = getSampleStyleSheet()

_TITLE = ParagraphStyle(
    "CinemaTitle", parent=_STYLES["Title"], fontName="Helvetica-Bold",
    fontSize=25, leading=29, textColor=INK, spaceAfter=4)
_SUBTITLE = ParagraphStyle(
    "CinemaSubtitle", parent=_STYLES["Normal"], fontName="Helvetica",
    fontSize=10, textColor=INK_SOFT, spaceAfter=4)
_META = ParagraphStyle(
    "CinemaMeta", parent=_STYLES["Normal"], fontName="Helvetica",
    fontSize=8, textColor=COPPER_DIM, spaceAfter=22)
_BRAND = ParagraphStyle(
    "CinemaBrand", parent=_STYLES["Normal"], fontName="Helvetica-Bold",
    fontSize=10, textColor=COPPER_DIM, spaceAfter=2, alignment=TA_CENTER,
    leading=12)
_H1 = ParagraphStyle(
    "CinemaH1", parent=_STYLES["Heading1"], fontName="Helvetica-Bold",
    fontSize=13.5, textColor=INK, spaceBefore=2, spaceAfter=2, leading=17)
_H2 = ParagraphStyle(
    "CinemaH2", parent=_STYLES["Heading2"], fontName="Helvetica-Bold",
    fontSize=11.5, textColor=COPPER_DIM, spaceBefore=12, spaceAfter=4)
_LABEL = ParagraphStyle(
    "CinemaLabel", parent=_STYLES["Normal"], fontName="Helvetica-Bold",
    fontSize=8, textColor=COPPER_DIM, spaceBefore=8, spaceAfter=2,
    tracking=1)
_BODY = ParagraphStyle(
    "CinemaBody", parent=_STYLES["Normal"], fontName="Helvetica",
    fontSize=10, leading=14.5, textColor=INK_SOFT, spaceAfter=6)
_ATTR = ParagraphStyle(
    "CinemaAttr", parent=_STYLES["Normal"], fontName="Helvetica-Bold",
    fontSize=8.5, textColor=COPPER_DIM, spaceBefore=4, spaceAfter=4)
_MONO = ParagraphStyle(
    "CinemaMono", parent=_STYLES["Normal"], fontName="Courier",
    fontSize=8.5, leading=12.5, textColor=INK_SOFT, spaceAfter=6)
_SCENE = ParagraphStyle(
    "CinemaScene", parent=_STYLES["Normal"], fontName="Helvetica-Bold",
    fontSize=12, textColor=COPPER, spaceBefore=0, spaceAfter=4)


# ------------------------------------------------------------------- markup

def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inline_markdown(text: str) -> str:
    """`**bold**` from the model's raw output becomes real bold in the PDF,
    the same conversion the web UI's `inline()` helper already does — a
    deliverable should never show its own markup as literal asterisks.
    """
    escaped = _escape(text)
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)


def _p(text: Any, style: ParagraphStyle) -> Paragraph | None:
    text = (text or "").strip() if isinstance(text, str) else text
    if not text:
        return None
    body = _inline_markdown(str(text)).replace("\n", "<br/>")
    return Paragraph(body, style)


def _attr_line(owner: str, role: str) -> Paragraph:
    """'MERCER · STRATEGY DIRECTOR' — built from a real middot character, not
    an HTML entity, so uppercasing never mangles it into invalid markup.
    """
    label = f"{(owner or '').upper()} · {(role or '').upper()}"
    return Paragraph(_escape(label), _ATTR)


def _field(label: str, value: Any, story: list) -> None:
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if v)
    node = _p(value, _BODY)
    if not node:
        return
    story.append(Paragraph(label.upper(), _LABEL))
    story.append(node)


def _section_header(title: str, story: list) -> None:
    """A section title with a short solid copper accent rule beneath it —
    the same "small glowing marker beside a label" language the app uses on
    screen, translated to a print-friendly accent.
    """
    story.append(Spacer(1, 16))
    story.append(Paragraph(title, _H1))
    accent = Table([[""]], colWidths=[38], rowHeights=[2.5])
    accent.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), COPPER),
        ("LEFTPADDING", (0, 0), (0, 0), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 0),
        ("TOPPADDING", (0, 0), (0, 0), 0),
        ("BOTTOMPADDING", (0, 0), (0, 0), 0),
    ]))
    story.append(Spacer(1, 5))
    story.append(accent)
    story.append(Spacer(1, 10))


def _shot_card(shot: dict, story: list) -> None:
    """One scene as a bordered, tinted card — the print analogue of the
    web UI's ShotCard, rather than a run of plain paragraphs.
    """
    inner: list = []
    inner.append(Paragraph(f"SCENE {shot.get('number', '')}", _SCENE))
    purpose = _p(shot.get("purpose"), _ATTR)
    if purpose:
        inner.append(purpose)
    desc = _p(shot.get("description"), _BODY)
    if desc:
        inner.append(desc)

    rows = [
        ["Angle", shot.get("cameraAngle") or "—", "Lens", shot.get("lens") or "—"],
        ["Movement", shot.get("movement") or "—", "Lighting", shot.get("lighting") or "—"],
        ["Transition", shot.get("transition") or "—", "", ""],
    ]
    tbl = Table(rows, colWidths=[0.85 * inch, 1.65 * inch, 0.75 * inch, 1.65 * inch])
    tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK_SOFT),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 0), (0, -1), COPPER_DIM),
        ("TEXTCOLOR", (2, 0), (2, -1), COPPER_DIM),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
    ]))
    inner.append(tbl)

    notes = _p(shot.get("performanceNotes"), _BODY)
    if notes:
        inner.append(notes)

    if shot.get("imagePrompt"):
        inner.append(Paragraph("IMAGE PROMPT", _LABEL))
        inner.append(_p(shot["imagePrompt"], _MONO))
    if shot.get("videoPrompt"):
        inner.append(Paragraph("VIDEO PROMPT", _LABEL))
        inner.append(_p(shot["videoPrompt"], _MONO))

    card = Table([[inner]], colWidths=[None])
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), CARD_BG),
        ("BOX", (0, 0), (0, 0), 0.75, CARD_BORDER),
        ("LEFTPADDING", (0, 0), (0, 0), 16),
        ("RIGHTPADDING", (0, 0), (0, 0), 16),
        ("TOPPADDING", (0, 0), (0, 0), 14),
        ("BOTTOMPADDING", (0, 0), (0, 0), 14),
    ]))
    story.append(card)
    story.append(Spacer(1, 14))


# ---------------------------------------------------------------- page frame

def _footer(canvas: Canvas, doc: SimpleDocTemplate) -> None:
    """A thin copper rule, the CinemaAI wordmark, and the site URL — on every
    page, so the deliverable always carries the brand even if pages are
    shared or printed separately.
    """
    canvas.saveState()
    y = 0.55 * inch
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.5)
    canvas.line(0.9 * inch, y + 14, LETTER[0] - 0.9 * inch, y + 14)

    canvas.setFont("Helvetica-Bold", 7.5)
    canvas.setFillColor(COPPER_DIM)
    canvas.drawString(0.9 * inch, y, f"CINEMAAI  ·  {SITE_URL}")

    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(INK_SOFT)
    canvas.drawRightString(LETTER[0] - 0.9 * inch, y, f"Page {canvas.getPageNumber()}")
    canvas.restoreState()


def build_project_pdf(project: dict) -> bytes:
    """Render a project (any stage) into a premium PDF. Returns raw bytes."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=LETTER,
        topMargin=0.85 * inch, bottomMargin=1.05 * inch,
        leftMargin=0.9 * inch, rightMargin=0.9 * inch,
        title=project.get("title") or "CinemaAI Deliverable",
    )
    story: list = []

    story.append(Paragraph("C I N E M A A I", _BRAND))
    story.append(Spacer(1, 10))
    story.append(Paragraph(project.get("title") or "Untitled Project", _TITLE))
    story.append(Paragraph(project.get("subtitle") or "A CinemaAI production, directed by Atlas", _SUBTITLE))
    generated = datetime.now(timezone.utc).strftime("%B %d, %Y")
    story.append(Paragraph(f"Generated {generated}", _META))

    # ---- Creative Strategy -------------------------------------------------
    strategy = project.get("strategy") or []
    if strategy:
        _section_header("Creative Strategy", story)
        for section in strategy:
            story.append(_attr_line(section.get("owner", ""), section.get("role", "")))
            node = _p(section.get("body"), _BODY)
            if node:
                story.append(node)

    # ---- Creative Concept ---------------------------------------------------
    concept = project.get("concept") or {}
    if concept:
        title = "Creative Concept"
        if concept.get("revision"):
            title += f" · Revision {concept['revision']}"
        _section_header(title, story)
        if concept.get("title"):
            story.append(Paragraph(_escape(concept["title"]), _H2))
        for label, key in (
            ("Summary", "summary"), ("Story", "story"),
            ("Why It Works", "whyItWorks"), ("Audience", "audience"),
            ("Key Message", "keyMessage"),
            ("Emotional Direction", "emotionalDirection"),
            ("Visual Direction", "visualDirection"), ("Mood", "mood"),
            ("Palette", "palette"), ("References", "references"),
        ):
            _field(label, concept.get(key), story)

    # ---- Storyboard & Shot List ---------------------------------------------
    production = project.get("production") or None
    if production and production.get("shots"):
        _section_header("Storyboard & Shot List", story)
        for shot in production["shots"]:
            _shot_card(shot, story)

        if production.get("productionNotes"):
            story.append(Paragraph("Production Notes", _H2))
            node = _p(production["productionNotes"], _BODY)
            if node:
                story.append(node)

    # ---- Quality Review -------------------------------------------------
    if project.get("reviewNotes"):
        _section_header("Quality Review", story)
        story.append(_attr_line("Vale", "Agency CEO & Client Success"))
        node = _p(project["reviewNotes"], _BODY)
        if node:
            story.append(node)

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()

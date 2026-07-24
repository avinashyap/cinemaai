"""Deliverable PDF export and its two delivery endpoints — download and email.

Covers rendering at any project stage (the user must be able to receive
strategy + concept content before approving, not only the finished package),
the download endpoint's headers, and the email endpoint's graceful fallback
when SMTP isn't configured — the common, credential-free default.
"""
from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from cinemaai.api import app as app_module
from cinemaai.api.app import app
from cinemaai.api.pdf_export import _attr_line, _inline_markdown, build_project_pdf
from cinemaai.atlas.project import (CreativeConcept, Project, ProductionPackage,
                                    Shot, Stage, StrategySection)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _pre_approval_project(session_id: str) -> Project:
    return Project(
        id="p1", session_id=session_id, brief="Create a launch film",
        stage=Stage.CONCEPT_REVIEW,
        strategy=[StrategySection(owner="Mercer", role="Strategy Director",
                                  title="Discovery & Strategy", body="Notes.")],
        concept=CreativeConcept(title="Quiet Confidence", summary="A calm film."),
    )


def _delivered_project(session_id: str) -> Project:
    proj = _pre_approval_project(session_id)
    proj.stage = Stage.DELIVERED
    proj.production = ProductionPackage(
        shots=[Shot(number=1, purpose="open", description="wide shot",
                    image_prompt="a hero shot", video_prompt="slow dolly, no music")],
        production_notes="keep continuity")
    proj.review_notes = "Ready to ship."
    return proj


# --------------------------------------------------------------- pdf_export
def test_markdown_bold_is_converted_not_left_literal():
    """Regression: the model's raw **bold** markers must become real <b>
    tags, never show up as literal asterisks in the deliverable.
    """
    out = _inline_markdown("**Company Understanding** is the first section.")
    assert "<b>Company Understanding</b>" in out
    assert "**" not in out


def test_attr_line_uses_a_real_middot_not_an_html_entity():
    """Regression: '&middot;'.upper() == '&MIDDOT;', which reportlab's markup
    parser rejects outright — the attribution line must use a literal middot
    character so uppercasing never breaks it.
    """
    node = _attr_line("Mercer", "Strategy Director")
    text = node.text
    assert "MIDDOT" not in text.upper()
    assert "·" in text  # the real middot character
    assert "MERCER" in text and "STRATEGY DIRECTOR" in text


def test_ampersand_in_source_text_renders_correctly():
    """Regression guard alongside the markdown fix: '&' must round-trip as a
    literal ampersand, not break the markup or vanish.
    """
    out = _inline_markdown("Ember & Ash values craft & quality.")
    assert out.count("&amp;") == 2


def test_pdf_renders_pre_approval_project_with_no_production():
    project = _pre_approval_project("s1").to_dict()
    pdf = build_project_pdf(project)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 500


def test_pdf_renders_delivered_project_with_shots():
    project = _delivered_project("s2").to_dict()
    pdf = build_project_pdf(project)
    assert pdf.startswith(b"%PDF")


def test_pdf_renders_a_bare_project_with_almost_nothing():
    """No strategy, no concept, no production — must not crash."""
    project = Project(id="p3", session_id="s3", brief="x").to_dict()
    pdf = build_project_pdf(project)
    assert pdf.startswith(b"%PDF")


# ------------------------------------------------------------------ download
def test_download_endpoint_returns_a_pdf_for_the_session(client):
    app_module.atlas.projects.set(_delivered_project("dl-1"))
    res = client.post("/api/project/deliverable/pdf", json={"sessionId": "dl-1"})
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert "attachment" in res.headers["content-disposition"]
    assert res.content.startswith(b"%PDF")


def test_download_endpoint_404s_with_no_project(client):
    res = client.post("/api/project/deliverable/pdf", json={"sessionId": "no-such-session"})
    assert res.status_code == 404


# --------------------------------------------------------------------- email
def test_email_endpoint_rejects_invalid_address(client):
    app_module.atlas.projects.set(_delivered_project("em-1"))
    res = client.post("/api/project/deliverable/email",
                      json={"sessionId": "em-1", "email": "not-an-email"})
    assert res.status_code == 400
    assert res.json()["sent"] is False


def test_email_endpoint_404s_with_no_project(client):
    res = client.post("/api/project/deliverable/email",
                      json={"sessionId": "no-such-session", "email": "a@b.com"})
    assert res.status_code == 404


def test_email_endpoint_falls_back_gracefully_when_smtp_unconfigured(client, monkeypatch):
    """The default, credential-free case: never a hard failure, always a
    clear reason so the client can offer the direct download instead.
    """
    monkeypatch.setattr(app_module, "settings",
                        dataclasses.replace(app_module.settings, smtp_host=""))
    app_module.atlas.projects.set(_delivered_project("em-2"))
    res = client.post("/api/project/deliverable/email",
                      json={"sessionId": "em-2", "email": "user@example.com"})
    assert res.status_code == 200
    body = res.json()
    assert body["sent"] is False
    assert "download" in body["reason"].lower()


def test_email_endpoint_sends_when_smtp_is_configured(client, monkeypatch):
    sent = {}

    def fake_send(*, to_email, subject, body, pdf_bytes, filename):
        sent["to"] = to_email
        sent["subject"] = subject
        sent["pdf_ok"] = pdf_bytes.startswith(b"%PDF")

    monkeypatch.setattr(app_module, "settings", dataclasses.replace(
        app_module.settings, smtp_host="smtp.example.com",
        smtp_user="u", smtp_password="p"))
    monkeypatch.setattr(app_module, "send_deliverable_email", fake_send)

    app_module.atlas.projects.set(_delivered_project("em-3"))
    res = client.post("/api/project/deliverable/email",
                      json={"sessionId": "em-3", "email": "user@example.com"})

    assert res.status_code == 200
    assert res.json() == {"sent": True}
    assert sent["to"] == "user@example.com"
    assert sent["pdf_ok"] is True

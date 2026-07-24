"""Outbound email for the deliverable PDF — plain SMTP, no vendor SDK.

Deliberately minimal: one function, one job. Never raises past its own
boundary — a failed send must not crash the request; the caller decides how
to tell the user (see the /api/project/deliverable/email endpoint, which
falls back to "here's the download link" wording on failure).
"""
from __future__ import annotations

import logging
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from .settings import settings

log = logging.getLogger("cinemaai.api.email")


class EmailSendError(RuntimeError):
    """Raised when the SMTP send itself fails (auth, connection, etc.)."""


def send_deliverable_email(to_email: str, subject: str, body: str,
                           pdf_bytes: bytes, filename: str) -> None:
    if not settings.smtp_configured:
        raise EmailSendError("SMTP is not configured on this server.")

    msg = MIMEMultipart()
    msg["From"] = settings.smtp_from
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    attachment = MIMEApplication(pdf_bytes, _subtype="pdf")
    attachment.add_header("Content-Disposition", "attachment", filename=filename)
    msg.attach(attachment)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            if settings.smtp_use_tls:
                server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
            server.sendmail(settings.smtp_from, [to_email], msg.as_string())
    except Exception as exc:  # noqa: BLE001 — normalize to one error type
        log.exception("email: send failed")
        raise EmailSendError(str(exc)) from exc

"""Emails for invitations and password resets, through any SMTP provider.

Off unless ASSISTANT_SMTP_HOST, ASSISTANT_SMTP_FROM and ASSISTANT_PUBLIC_URL
are set; then admins copy links themselves, as before.
"""

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.settings import setting

logger = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(setting("SMTP_HOST") and setting("SMTP_FROM") and public_url())


def public_url() -> str | None:
    """Where people open the app. Links in emails are built from this, never
    from the request, so a forged Host header can't send people elsewhere."""

    url = (setting("PUBLIC_URL") or "").rstrip("/")
    return url if url.startswith(("https://", "http://")) else None


def send(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. True if the provider accepted it."""

    if not enabled():
        return False
    message = EmailMessage()
    message["From"] = setting("SMTP_FROM")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    port = int(setting("SMTP_PORT") or 587)
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(setting("SMTP_HOST"), port, timeout=15, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(setting("SMTP_HOST"), port, timeout=15)
            server.starttls(context=ssl.create_default_context())
        with server:
            if setting("SMTP_USER"):
                server.login(setting("SMTP_USER"), setting("SMTP_PASSWORD") or "")
            server.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        # The address isn't logged: it's personal data.
        logger.exception("Could not send an email")
        return False

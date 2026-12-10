"""Redacted health alerts via an optional local SMTP relay."""
import asyncio
import logging
import os
import smtplib
from email.message import EmailMessage
from time import monotonic

log = logging.getLogger("tosai.provider_health")
_next_email = 0.0


def _send(recipient, text, *, subject="TosAI provider alert"):
    message = EmailMessage()
    message["From"] = "tosai@localhost"
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(text)
    with smtplib.SMTP("127.0.0.1", timeout=2) as smtp:
        smtp.send_message(message)


async def report(text, *fields):
    global _next_email
    text = text % fields
    log.error("%s", text)
    recipient = os.getenv("TOSAI_ALERT_EMAIL")
    now = monotonic()
    if recipient and now >= _next_email:
        _next_email = now + 60
        try:
            await asyncio.to_thread(_send, recipient, text)
        except (OSError, ValueError, smtplib.SMTPException):
            log.error("Could not deliver TosAI provider alert through the local relay")

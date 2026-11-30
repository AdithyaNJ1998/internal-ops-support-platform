"""Ticket emails over SMTP, built the same way as Voushify's own email service
(smtplib + email, MAIL_* settings, sender trust@voushify.com via Brevo in production).

Every subject carries the reference in brackets, e.g. "[VS-1042] ...", so a customer's reply
can be matched back to the ticket by the inbound email endpoint.
If MAIL_HOST is empty, sending is skipped (safe for local development and tests).
Emails say that something happened and link to the ticket page; staff reply text is included
because the customer is the author's intended reader.
"""
import html
import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from config import settings

logger = logging.getLogger("voushify.mail")

# Tests read this to see what would have been sent.
OUTBOX: list[dict] = []


def _mail_from_header() -> str:
    name = settings.mail_from_name.strip()
    return formataddr((name, settings.mail_from)) if name else settings.mail_from


def _send(msg: MIMEMultipart, to_email: str) -> None:
    with smtplib.SMTP(settings.mail_host, settings.mail_port, timeout=15) as smtp:
        if settings.mail_use_tls:
            smtp.starttls()
        if settings.mail_username and settings.mail_password:
            smtp.login(settings.mail_username, settings.mail_password)
        smtp.sendmail(settings.mail_from, to_email, msg.as_string())


def ticket_url(reference: str) -> str:
    return f"{settings.support_app_url.rstrip('/')}/support/tickets/{reference}"


def _deliver(to_email: str, subject: str, paragraphs: list[str], kind: str, reference: str) -> None:
    OUTBOX.append({"to": to_email, "subject": subject, "kind": kind, "reference": reference,
                   "body": "\n\n".join(paragraphs)})
    if not settings.mail_host:
        logger.debug("MAIL_HOST not configured; skipping %s email to %s", kind, to_email)
        return
    body = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in paragraphs)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = _mail_from_header()
    msg["To"] = to_email
    msg.attach(MIMEText("\n\n".join(paragraphs), "plain", "utf-8"))
    msg.attach(MIMEText(body, "html", "utf-8"))
    try:
        _send(msg, to_email)
    except Exception:  # an email failure must never undo the ticket change
        logger.exception("Could not send the %s email for %s", kind, reference)


def send_ticket_received(to_email: str, name: str, reference: str, subject: str) -> None:
    _deliver(to_email, f"[{reference}] We received your request: {subject}", [
        f"Hi {name or 'there'},",
        f"Thanks for contacting Voushify Support. Your request {reference} is open and our team will reply soon.",
        f"You can follow it here: {ticket_url(reference)}",
        "You can also reply to this email to add to your request. Please keep the reference in the subject.",
    ], "ticket_received", reference)


def send_ticket_resolved(to_email: str, name: str, reference: str, subject: str, outcome: str) -> None:
    _deliver(to_email, f"[{reference}] Resolved: {subject}", [
        f"Hi {name or 'there'},",
        "Your request is resolved. Here is what we did:",
        outcome,
        f"You can see the whole conversation and tell us if it solved your problem here: {ticket_url(reference)}",
        "If something is still not right, reply to this email and the request opens again.",
    ], "ticket_resolved", reference)


def send_staff_reply(to_email: str, name: str, reference: str, subject: str, reply: str) -> None:
    _deliver(to_email, f"[{reference}] New reply: {subject}", [
        f"Hi {name or 'there'},",
        "Voushify Support replied to your request:",
        reply,
        f"View the conversation: {ticket_url(reference)}",
        "Reply to this email to answer. Please keep the reference in the subject.",
    ], "staff_reply", reference)


def send_consent_request(to_email: str, name: str, reference: str, consent_url: str | None) -> None:
    _deliver(to_email, f"[{reference}] Can our team read your voushes?", [
        f"Hi {name or 'there'},",
        f"To help with request {reference}, our support team is asking to read your network and restricted voushes.",
        "You decide inside Voushify. Nothing is shared unless you agree.",
        f"Answer here: {consent_url or settings.support_app_url}",
    ], "consent_request", reference)

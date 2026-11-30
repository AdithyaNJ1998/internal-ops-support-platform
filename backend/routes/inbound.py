"""Inbound email: a customer's reply to a ticket email is added to that ticket.

POST /api/inbound/email {from, subject, body} with header X-Inbound-Secret: <INBOUND_EMAIL_SECRET>.
The VS-#### in the subject picks the ticket. The sender must be the ticket's customer email,
otherwise the message is ignored with a 404 (same as an unknown reference), so nobody can post
into someone else's ticket by guessing a reference. A resolved ticket is reopened.
"""
import re
import secrets
from email.utils import parseaddr

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from config import settings
from database import transaction
from tickets import REFERENCE_RE, customer_message

router = APIRouter(prefix="/api/inbound", tags=["Inbound email"])

_QUOTE_START = re.compile(r"^(On .+ wrote:|-----Original Message-----|From: .+)$", re.IGNORECASE)


def strip_quoted(body: str) -> str:
    """Keep the new text, drop the quoted older email underneath it."""
    kept = []
    for line in body.replace("\r\n", "\n").split("\n"):
        if _QUOTE_START.match(line.strip()):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


class InboundEmail(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    sender: str = Field(alias="from", min_length=3, max_length=320)
    subject: str = Field(max_length=1000)
    body: str = Field(max_length=100000)


@router.post("/email")
def inbound_email(msg: InboundEmail, x_inbound_secret: str | None = Header(default=None)):
    if not settings.inbound_email_secret:
        raise HTTPException(status_code=503, detail="Inbound email is not configured.")
    if not x_inbound_secret or not secrets.compare_digest(x_inbound_secret, settings.inbound_email_secret):
        raise HTTPException(status_code=401, detail="Bad inbound secret.")
    m = REFERENCE_RE.search(msg.subject)
    if not m:
        raise HTTPException(status_code=404, detail="No ticket reference in the subject.")
    reference = f"VS-{m.group(1)}"
    sender = parseaddr(msg.sender)[1].strip().lower()
    text = strip_quoted(msg.body) or msg.body.strip()
    if not text:
        raise HTTPException(status_code=422, detail="The email has no text.")
    with transaction() as conn:
        t = conn.execute("SELECT * FROM tickets WHERE reference = %s FOR UPDATE", (reference,)).fetchone()
        if not t or t["customer_email"].lower() != sender:
            raise HTTPException(status_code=404, detail="Unknown ticket.")
        customer_message(conn, t, text, "email")
        status, reopen_count = t["status"], conn.execute(
            "SELECT reopen_count FROM tickets WHERE id = %s", (t["id"],)).fetchone()["reopen_count"]
    return {"reference": reference, "status": status, "reopen_count": reopen_count}

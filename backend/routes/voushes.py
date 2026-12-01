"""Customer context and voushes for staff, always fetched live from the Voushify ops API.

Visibility depends only on the voush type (client rule):
  public + reported by a viewer  -> staff can read the text
  network / restricted           -> text only after the voushee granted consent for this ticket
  anything else (public not reported, any other type) -> text is never shown
Voushify applies this rule in its API (text/author/attachments only come back when allowed);
gate() repeats it here as a second check so we never show more than the API allows.
And only on voush-related tickets (voush_requests, sharing_reports). Billing, account/login,
verification and other tickets show no voush content at all.
No read logging and no reason prompt, by the client's decision.
"""
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

import mailer
from database import transaction
from deps import Staff, require
from routes.staff_tickets import access
from normalize import is_reported, reports_of
from tickets import VOUSH_TOPICS, add_event, close_pending_consents, get_ticket, load_ticket, set_status
from voushify_client import REPORTED_VOUSHES_UNAVAILABLE, VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/staff", tags=["Voushes and consent"])

CONSENT_TYPES = ("network", "restricted")


def voushify_http_error(exc: VoushifyError) -> HTTPException:
    """Map a Voushify failure to what our caller sees. Never forwards the key or raw upstream data."""
    if exc.status == 404:
        return HTTPException(status_code=404, detail=exc.detail)
    if exc.status == 429:
        headers = {"Retry-After": str(int(exc.retry_after or 5))}
        return HTTPException(status_code=503, detail="Voushify is busy. Please try again in a moment.", headers=headers)
    if exc.status == 409:
        return HTTPException(status_code=409, detail=exc.detail)
    if exc.status in (400, 422):
        return HTTPException(status_code=422, detail=exc.detail)
    return HTTPException(status_code=502, detail="Could not reach Voushify right now. Please try again.")


def gate(voush: dict, consent_granted: bool) -> dict:
    vtype = voush.get("type")
    api_allowed = bool(voush.get("content_allowed")) and voush.get("text") is not None
    reports = reports_of(voush) if vtype == "public" else []
    reported = bool(reports) or (vtype == "public" and is_reported(voush))
    if vtype == "public" and reported:
        visible, why = True, None
    elif vtype in CONSENT_TYPES:
        visible = consent_granted
        why = None if visible else "Needs the customer's consent."
    else:
        visible, why = False, "This voush type is never shown to staff."
    if visible and not api_allowed:
        visible, why = False, "Voushify did not release this voush."
    return {"id": str(voush.get("id")) if voush.get("id") is not None else None, "type": vtype,
            "reported": reported, "reports": reports,
            "report_reason": (reports[0].get("reason") if reports else voush.get("report_reason")) if vtype == "public" else None,
            "created_at": voush.get("created_at"), "text_visible": visible,
            "text": voush.get("text") if visible else None,
            "author_name": voush.get("author_name") if visible else None, "hidden_reason": why,
            "attachments": [{k: a.get(k) for k in ("id", "kind", "file_name", "content_type", "size_bytes")}
                            for a in (voush.get("attachments") or [])] if visible else []}


def refresh_consent(conn, ticket_id: int, client: VoushifyClient) -> dict | None:
    """The latest consent request for the ticket, with its status re-read from Voushify when pending."""
    row = conn.execute("SELECT * FROM consent_requests WHERE ticket_id = %s ORDER BY created_at DESC LIMIT 1",
                       (ticket_id,)).fetchone()
    if not row:
        return None
    if row["status"] == "pending":
        remote = client.get_consent_request(row["voushify_consent_id"])
        status = remote.get("status", "pending")
        if status not in ("pending", "granted", "declined", "expired", "closed"):
            status = "pending"
        conn.execute("UPDATE consent_requests SET status=%s, checked_at=now() WHERE id=%s", (status, row["id"]))
        if status != row["status"]:
            add_event(conn, ticket_id, "consent_" + status, row["status"], status, None)
        row["status"] = status
    return {"status": row["status"], "requested_at": row["created_at"].isoformat(),
            "checked_at": row["checked_at"].isoformat()}


@router.get("/tickets/{reference}/customer")
def customer_profile(reference: str, _: Staff = Depends(require("viewTickets")),
                     client: VoushifyClient = Depends(get_voushify)):
    with transaction() as conn:
        t = get_ticket(conn, reference)
    try:
        return client.get_user(t["customer_user_id"])
    except VoushifyError as exc:
        raise voushify_http_error(exc)


@router.get("/tickets/{reference}/voushes")
def ticket_voushes(reference: str, staff: Staff = Depends(require("viewTickets")),
                   client: VoushifyClient = Depends(get_voushify)):
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference)["id"])
        if t["topic"] not in VOUSH_TOPICS:
            return {"voush_content": False, "message": "This ticket's topic does not show voush content.",
                    "consent": None, "items": [], "can_request_consent": False}
        try:
            consent = refresh_consent(conn, t["id"], client)
            voushes = client.list_user_voushes(t["customer_user_id"], t["reference"])
        except VoushifyError as exc:
            raise voushify_http_error(exc)
    granted = bool(consent and consent["status"] == "granted")
    items = [gate(v, granted) for v in voushes]
    needs = any(i["type"] in CONSENT_TYPES and not i["text_visible"] for i in items)
    return {"voush_content": True, "consent": consent, "items": items,
            "can_request_consent": needs and access(staff, t)["can_request_consent"]
            and t["status"] != "resolved"
            and not (consent and consent["status"] == "pending")}


@router.get("/tickets/{reference}/consent")
def consent_status(reference: str, _: Staff = Depends(require("viewTickets")),
                   client: VoushifyClient = Depends(get_voushify)):
    with transaction() as conn:
        t = get_ticket(conn, reference)
        try:
            return {"consent": refresh_consent(conn, t["id"], client)}
        except VoushifyError as exc:
            raise voushify_http_error(exc)


@router.post("/tickets/{reference}/consent", status_code=201)
def request_consent(reference: str, background: BackgroundTasks, staff: Staff = Depends(require("reply")),
                    client: VoushifyClient = Depends(get_voushify)):
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference, lock=True)["id"])
        if t["topic"] not in VOUSH_TOPICS:
            raise HTTPException(status_code=422, detail="Consent can only be requested on voush-related tickets.")
        if not access(staff, t)["can_request_consent"]:
            raise HTTPException(status_code=403, detail="Take ownership of the ticket first.")
        current = refresh_consent(conn, t["id"], client)
        if current and current["status"] in ("pending", "granted"):
            raise HTTPException(status_code=409, detail=f"A consent request is already {current['status']}.")
        try:
            remote = client.create_consent_request(user_id=t["customer_user_id"], ticket_reference=t["reference"],
                                                   staff_email=staff.email)
        except VoushifyError as exc:
            raise voushify_http_error(exc)
        conn.execute("INSERT INTO consent_requests (ticket_id, voushify_consent_id, requested_by, status) "
                     "VALUES (%s,%s,%s,'pending')", (t["id"], remote["id"], staff.id))
        add_event(conn, t["id"], "consent_requested", None, "pending", staff.id)
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (t["id"],))
    background.add_task(mailer.send_consent_request, t["customer_email"], t["customer_name"], t["reference"],
                        remote.get("consent_url"))
    return {"consent": {"status": "pending"}}


@router.get("/reported-voushes")
def reported_voushes(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                     _: Staff = Depends(require("viewTickets")), client: VoushifyClient = Depends(get_voushify)):
    try:
        data = client.list_reported_voushes(page, page_size)
    except VoushifyError as exc:
        if exc.status == 404:
            raise HTTPException(status_code=404, detail=REPORTED_VOUSHES_UNAVAILABLE)
        raise voushify_http_error(exc)
    items = []
    for v in data["items"]:
        if v.get("type") != "public" or not v.get("reported"):
            continue  # defensive: the queue must only ever show reported public voushes
        reports = v.get("reports") or reports_of(v)
        items.append({"id": str(v.get("id")) if v.get("id") is not None else None, "text": v.get("text"),
                      "author_name": v.get("author_name"),
                      "report_reason": v.get("report_reason") or (reports[0].get("reason") if reports else None),
                      "reports": reports, "reported_at": v.get("reported_at"),
                      "voushee_id": str(v.get("voushee_id")) if v.get("voushee_id") is not None else None,
                      "voushee_name": v.get("voushee_name"),
                      "voushee_email": v.get("voushee_email")})
    return {**data, "items": items}


@router.get("/tickets/{reference}/voushes/{voush_id}/attachments/{attachment_id}")
def voush_attachment(reference: str, voush_id: str, attachment_id: str,
                     _: Staff = Depends(require("viewTickets")), client: VoushifyClient = Depends(get_voushify)):
    """Streams a voush document/video through our backend (the browser never calls Voushify).
    Voushify decides access with the same rule as the text; we also refuse non-voush topics."""
    with transaction() as conn:
        t = get_ticket(conn, reference)
    if t["topic"] not in VOUSH_TOPICS:
        raise HTTPException(status_code=403, detail="This ticket's topic does not show voush content.")
    try:
        resp = client.get_voush_attachment(voush_id, attachment_id, t["reference"])
    except VoushifyError as exc:
        if exc.status == 403:
            raise HTTPException(status_code=403, detail="This attachment is not available to staff.")
        raise voushify_http_error(exc)
    headers = {k: v for k, v in resp.headers.items() if k.lower() == "content-disposition"}
    return Response(resp.content, media_type=resp.headers.get("content-type", "application/octet-stream"),
                    headers=headers)


class ResolveReport(BaseModel):
    # The live API action is remove (take the voush down) or dismiss. hide is not sent.
    action: Literal["remove", "dismiss"]
    note: str | None = Field(default=None, max_length=1000)


@router.post("/reported-voushes/{voush_id}/resolve")
def resolve_reported(voush_id: str, body: ResolveReport, staff: Staff = Depends(require("moderateVoushes")),
                     client: VoushifyClient = Depends(get_voushify)):
    """Moderate a reported public voush: remove it, or dismiss the report. Only reported public voushes.

    The matching auto-created ticket is resolved as well, so the queue does not keep a case whose
    voush was already moderated from this older page.
    """
    action = body.action
    try:
        result = client.resolve_reported_voush(voush_id, action=action, staff_email=staff.email, note=body.note)
    except VoushifyError as exc:
        if exc.status == 403:
            raise HTTPException(status_code=403, detail="Voushify refused this action.")
        raise voushify_http_error(exc)
    note = (body.note or "").strip() or (
        "Removed the reported voush." if action == "remove" else "Dismissed the voush report.")
    with transaction() as conn:
        link = conn.execute("SELECT ticket_id FROM reported_voush_tickets WHERE voush_id = %s", (voush_id,)).fetchone()
        if link:
            t = load_ticket(conn, link["ticket_id"])
            if t["status"] != "resolved":
                conn.execute("INSERT INTO ticket_messages (ticket_id, author_type, staff_id, visibility, body) "
                             "VALUES (%s,'ops',%s,'internal',%s)", (t["id"], staff.id, f"Decision: {note}"))
                set_status(conn, t, "resolved", staff.id)
                close_pending_consents(conn, t, staff_id=staff.id, staff_email=staff.email, client=client)
                result = {**result, "ticket": t["reference"]}
    return result


@router.post("/reported-voushes/sync")
def sync_reported(_: Staff = Depends(require("viewTickets")), client: VoushifyClient = Depends(get_voushify)):
    """Turn reported voushes that have no ticket yet into tickets now (it also runs by itself)."""
    import reported_tickets

    try:
        created = reported_tickets.sync(client, force=True)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    return {"created": created}

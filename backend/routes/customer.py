"""Customer ticket pages (replacing Voushify's). Customers sign in to Voushify, which redirects
here with a short-lived signed token; we verify it with the Voushify API and open a customer
session that only ever sees that customer's own tickets."""
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

import mailer
from config import settings
from database import transaction
from deps import Customer, current_customer
from routes.voushes import voushify_http_error
from security import create_token
import categories
from tickets import (add_event, auto_assign, attachment_file, attachments, customer_message, get_ticket,
                     save_images, set_status, ticket_out, timeline)
from normalize import as_id, user_id_forms
from voushify_client import VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/customer", tags=["Customer"])


class HandoffBody(BaseModel):
    token: str = Field(min_length=8, max_length=2000)


@router.post("/session")
def start_session(body: HandoffBody, client: VoushifyClient = Depends(get_voushify)):
    try:
        who = client.verify_handoff(body.token)
    except VoushifyError as exc:
        if exc.status in (400, 401, 403, 404, 422):
            raise HTTPException(status_code=401, detail="This sign-in link is not valid any more. Please open Support from Voushify again.")
        raise voushify_http_error(exc)
    if not who.get("user_id") or not who.get("email"):
        raise HTTPException(status_code=401, detail="Voushify did not confirm who you are.")
    token, lifetime = create_token("customer", str(who["user_id"]), settings.customer_session_minutes,
                                   email=who["email"], name=who.get("name") or "")
    return {"access_token": token, "token_type": "bearer", "expires_in": lifetime,
            "customer": {"user_id": str(who["user_id"]), "email": who["email"], "name": who.get("name") or ""}}


@router.get("/me")
def me(customer: Customer = Depends(current_customer)):
    return customer.as_dict()


@router.get("/topics")
def topics(
    customer: Customer = Depends(current_customer),
    client: VoushifyClient = Depends(get_voushify),
):
    """Return categories available to the customer's plan."""
    try:
        plan = client.get_user(customer.user_id).get("plan")
    except VoushifyError as exc:
        raise voushify_http_error(exc)

    return [
        {
            "value": c["key"],
            "label": c["label"],
            "description": c["description"],
            "group": c["group_label"],
        }
        for c in categories.active_for_plan(plan)
    ]


@router.get("/tickets")
def my_tickets(customer: Customer = Depends(current_customer)):
    with transaction() as conn:
        rows = conn.execute("SELECT * FROM tickets WHERE customer_user_id = ANY(%s) AND source = 'customer' ORDER BY updated_at DESC",
                            (user_id_forms(customer.user_id),)).fetchall()
    return {"items": [ticket_out(r, for_staff=False) for r in rows]}


@router.post("/tickets", status_code=201)
def create_ticket(
    background: BackgroundTasks,
    topic: Annotated[str, Form()],
    subject: Annotated[str, Form(min_length=3, max_length=200)],
    description: Annotated[str, Form(min_length=10, max_length=10000)],
    images: Annotated[list[UploadFile] | None, File()] = None,
    customer: Customer = Depends(current_customer),
    client: VoushifyClient = Depends(get_voushify),
):
    try:
        plan = client.get_user(customer.user_id).get("plan")
    except VoushifyError as exc:
        raise voushify_http_error(exc)

    allowed_topics = {
        c["key"] for c in categories.active_for_plan(plan)
    }

    if topic not in allowed_topics:
        raise HTTPException(
            status_code=422,
            detail="Please choose a topic available for your plan."
        )
    with transaction() as conn:
        t = conn.execute(
            "INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description) "
            "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
            (as_id(customer.user_id), customer.email, customer.name, topic, subject.strip(), description.strip())).fetchone()
        add_event(conn, t["id"], "created", None, "open", None)
        save_images(conn, t["id"], images or [])
        auto_assign(conn, t)
    background.add_task(mailer.send_ticket_received, customer.email, customer.name, t["reference"], t["subject"])
    out = ticket_out(t, for_staff=False)
    # The form only says "we emailed you" when mail is actually configured.
    out["emailed"] = bool(settings.mail_host)
    return out


@router.get("/tickets/{reference}")
def my_ticket(reference: str, customer: Customer = Depends(current_customer)):
    with transaction() as conn:
        t = get_ticket(conn, reference, customer_user_id=customer.user_id)
        return {**ticket_out(t, for_staff=False), "timeline": timeline(conn, t["id"], include_internal=False),
                "attachments": attachments(conn, t["id"])}


class ReplyBody(BaseModel):
    body: str = Field(min_length=1, max_length=10000)


@router.post("/tickets/{reference}/messages", status_code=201)
def reply(reference: str, body: ReplyBody, customer: Customer = Depends(current_customer)):
    with transaction() as conn:
        t = get_ticket(conn, reference, customer_user_id=customer.user_id, lock=True)
        customer_message(conn, t, body.body.strip(), "web")
    return my_ticket(reference, customer)


@router.post("/tickets/{reference}/reopen")
def reopen(reference: str, customer: Customer = Depends(current_customer)):
    with transaction() as conn:
        t = get_ticket(conn, reference, customer_user_id=customer.user_id, lock=True)
        if t["status"] != "resolved":
            raise HTTPException(status_code=409, detail="Only a resolved ticket can be reopened.")
        set_status(conn, t, "open", None)
    return my_ticket(reference, customer)


@router.post("/tickets/{reference}/images", status_code=201)
def add_images(reference: str, images: Annotated[list[UploadFile], File()],
               customer: Customer = Depends(current_customer)):
    with transaction() as conn:
        t = get_ticket(conn, reference, customer_user_id=customer.user_id, lock=True)
        save_images(conn, t["id"], images)
        return attachments(conn, t["id"])


@router.get("/tickets/{reference}/attachments/{attachment_id}")
def my_attachment(reference: str, attachment_id: int, customer: Customer = Depends(current_customer)):
    with transaction() as conn:
        t = get_ticket(conn, reference, customer_user_id=customer.user_id)
        return attachment_file(conn, t["id"], attachment_id)




# ---- thumbs up / down after a ticket is resolved (Reda, 27 Oct) -------------------------------

class RatingBody(BaseModel):
    rating: str = Field(pattern="^(up|down)$")
    comment: str | None = Field(default=None, max_length=1000)


@router.post("/tickets/{reference}/rating")
def rate(reference: str, body: RatingBody, customer: Customer = Depends(current_customer)):
    """Did this solve your problem? Allowed while the ticket is resolved; a later answer replaces it.
    Thumbs down does not reopen by itself: the page then offers the Reopen button."""
    with transaction() as conn:
        t = get_ticket(conn, reference, customer_user_id=customer.user_id, lock=True)
        if t["status"] != "resolved":
            raise HTTPException(status_code=409, detail="You can rate a ticket once it is resolved.")
        value = 1 if body.rating == "up" else -1
        comment = (body.comment or "").strip() or None
        conn.execute("UPDATE tickets SET rating = %s, rating_comment = %s, rated_at = now() WHERE id = %s",
                     (value, comment, t["id"]))
        add_event(conn, t["id"], "rated", None, f"{'Thumbs up' if value == 1 else 'Thumbs down'}"
                  + (f": {comment}" if comment else ""), None)
    return my_ticket(reference, customer)


# ---- Upgrade to Pro, approved by a manager (Reda, 27 Oct) -------------------------------------

UPGRADE_TO = "pro"
ABOVE_PRO = ("pro", "premium")


def _plan_request_out(r: dict | None) -> dict | None:
    if not r:
        return None
    return {"id": r["id"], "from_plan": r["from_plan"], "to_plan": r["to_plan"], "status": r["status"],
            "note": r["note"], "decision_note": r["decision_note"], "created_at": r["created_at"].isoformat(),
            "decided_at": r["decided_at"].isoformat() if r["decided_at"] else None}


@router.get("/plan")
def my_plan(customer: Customer = Depends(current_customer), client: VoushifyClient = Depends(get_voushify)):
    """The customer's plan (from Voushify) and their latest upgrade request, if any."""
    try:
        plan = client.get_user(customer.user_id).get("plan")
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    with transaction() as conn:
        last = conn.execute("SELECT * FROM plan_change_requests WHERE customer_user_id = ANY(%s) "
                            "ORDER BY created_at DESC, id DESC LIMIT 1", (user_id_forms(customer.user_id),)).fetchone()
    return {"plan": plan, "can_request_upgrade": plan not in ABOVE_PRO and not (last and last["status"] == "pending"),
            "upgrade_to": UPGRADE_TO, "latest_request": _plan_request_out(last)}


class PlanRequestBody(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.post("/plan-requests", status_code=201)
def request_upgrade(body: PlanRequestBody, customer: Customer = Depends(current_customer),
                    client: VoushifyClient = Depends(get_voushify)):
    try:
        plan = client.get_user(customer.user_id).get("plan")
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    if plan in ABOVE_PRO:
        raise HTTPException(status_code=409, detail=f"You are already on the {plan} plan.")
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM plan_change_requests WHERE customer_user_id = ANY(%s) AND status = 'pending'",
                        (user_id_forms(customer.user_id),)).fetchone():
            raise HTTPException(status_code=409, detail="You already have an upgrade request waiting for approval.")
        conn.execute("INSERT INTO plan_change_requests (customer_user_id, customer_email, customer_name, from_plan, "
                     "to_plan, note) VALUES (%s,%s,%s,%s,%s,%s)",
                     (as_id(customer.user_id), customer.email, customer.name, plan, UPGRADE_TO, (body.note or "").strip() or None))
    return my_plan(customer, client)

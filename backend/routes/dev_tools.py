"""Testing and data-pull tools (Reda, 27 Oct). Only when ENV=dev or staging, so they never run in production
(every route answers 404 otherwise), and only for Super Admin.

  GET  /api/dev/status                 is it on?
  POST /api/dev/tickets                make a ticket as any customer, without the Voushify sign-in
  GET  /api/dev/customers/{id}         pull a customer's raw Voushify record and all our data on them
  POST /api/dev/tickets/{ref}/age      move a ticket N days into the past (to test auto-resolve etc.)
  POST /api/dev/auto-resolve           run the 5-day auto-resolve now
  POST /api/dev/reset-demo             wipe tickets and put the demo data back
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import categories
import permissions
from config import settings
from database import transaction
from deps import Staff, current_staff
from normalize import as_id, user_id_forms
from routes.voushes import voushify_http_error
from tickets import add_event, auto_assign, auto_resolve_stale, get_ticket, load_ticket, ticket_out
from voushify_client import VoushifyClient, VoushifyError, get_voushify

# dev = your laptop, staging = the shared Render demo the whole team uses. Never production.
DEV_ENVS = ("dev", "staging")

router = APIRouter(prefix="/api/dev", tags=["Test tools (dev only)"])


def dev_superadmin(staff: Staff = Depends(current_staff)) -> Staff:
    if settings.env not in DEV_ENVS:
        raise HTTPException(status_code=404, detail="Not found.")
    if staff.role != "superadmin":
        raise HTTPException(status_code=403, detail="Test tools are for Super Admin only.")
    return staff


@router.get("/status")
def status(staff: Staff = Depends(current_staff)):
    return {"enabled": settings.env in DEV_ENVS and staff.role == "superadmin", "env": settings.env,
            "auto_resolve_days": settings.auto_resolve_days}


class NewTicket(BaseModel):
    user_id: str = Field(min_length=1, max_length=100)
    topic: str
    subject: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=10000)


@router.post("/tickets", status_code=201)
def make_ticket(body: NewTicket, _: Staff = Depends(dev_superadmin), client: VoushifyClient = Depends(get_voushify)):
    if not categories.is_active(body.topic):
        raise HTTPException(status_code=422, detail="Unknown or hidden topic.")
    try:
        u = client.get_user(body.user_id.strip())
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    with transaction() as conn:
        t = conn.execute("INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description) "
                         "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
                         (as_id(u["id"]), u["email"], u.get("name") or "", body.topic, body.subject.strip(),
                          body.description.strip())).fetchone()
        add_event(conn, t["id"], "created", None, "open", None)
        auto_assign(conn, t)
        t = load_ticket(conn, t["id"])
    return ticket_out(t, for_staff=True)


@router.get("/customers/{user_id}")
def pull_customer(user_id: str, _: Staff = Depends(dev_superadmin), client: VoushifyClient = Depends(get_voushify)):
    try:
        raw = client.get_user(user_id)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    with transaction() as conn:
        tickets = conn.execute("SELECT reference, topic, subject, status, owner_id, reopen_count, rating, created_at, "
                               "resolved_at FROM tickets WHERE customer_user_id = ANY(%s) ORDER BY created_at DESC",
                               (user_id_forms(user_id),)).fetchall()
        plans = conn.execute("SELECT id, from_plan, to_plan, status, created_at, decided_at FROM plan_change_requests "
                             "WHERE customer_user_id = ANY(%s) ORDER BY created_at DESC", (user_id_forms(user_id),)).fetchall()
    return {"voushify_record": raw, "tickets": tickets, "plan_requests": plans}


class Age(BaseModel):
    days: int = Field(ge=1, le=365)


@router.post("/tickets/{reference}/age")
def age_ticket(reference: str, body: Age, _: Staff = Depends(dev_superadmin)):
    """Shift the ticket and everything on it N days back, as if it all happened earlier."""
    with transaction() as conn:
        t = get_ticket(conn, reference, lock=True)
        shift = f"{body.days} days"
        conn.execute("UPDATE tickets SET created_at = created_at - %s::interval, updated_at = updated_at - %s::interval, "
                     "resolved_at = resolved_at - %s::interval, rated_at = rated_at - %s::interval WHERE id = %s",
                     (shift, shift, shift, shift, t["id"]))
        for table in ("ticket_events", "ticket_messages"):
            conn.execute(f"UPDATE {table} SET created_at = created_at - %s::interval WHERE ticket_id = %s", (shift, t["id"]))
        t = load_ticket(conn, t["id"])
    return ticket_out(t, for_staff=True)


@router.post("/auto-resolve")
def run_auto_resolve(_: Staff = Depends(dev_superadmin)):
    with transaction() as conn:
        done = auto_resolve_stale(conn)
    return {"resolved": done}


class Confirm(BaseModel):
    confirm: str


@router.post("/reset-demo")
def reset_demo(body: Confirm, _: Staff = Depends(dev_superadmin)):
    """Delete every ticket, request and log, then load the demo tickets again. Staff and settings stay."""
    if body.confirm != "RESET":
        raise HTTPException(status_code=422, detail='Type RESET to confirm.')
    from pathlib import Path

    db = Path(__file__).resolve().parent.parent / "db"
    demo = [(db / f).read_text() for f in ("003_demo_tickets.sql", "012_demo_ticket_pack.sql",
                                                        "demo_nov3_approvals.sql")]
    with transaction() as conn:
        conn.execute("TRUNCATE plan_change_requests, fix_tool_runs, consent_requests, ticket_attachments, ticket_events, "
                     "ticket_messages, ticket_past_owners, tickets RESTART IDENTITY CASCADE")
        conn.execute("ALTER SEQUENCE ticket_reference_seq RESTART WITH 1001")
        for sql in demo:
            conn.execute(sql)
        from tickets import assign_waiting
        assign_waiting(conn)
        n = conn.execute("SELECT count(*) AS n FROM tickets").fetchone()["n"]
    permissions.invalidate()
    categories.invalidate()
    return {"tickets": n}

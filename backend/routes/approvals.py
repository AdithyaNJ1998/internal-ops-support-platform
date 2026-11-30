"""Manager approval for high-sensitivity actions (Nov 3 meeting): suspend account, billing/refunds and plan
changes. These are the fix tools marked sensitive in routes/ticket_fix_tools.py.

  1. An agent picks the tool on the ticket and fills it in. Without 'approveActions' it is not run:
     an action request is saved and the ticket status becomes  Request sent.
  2. A manager (anyone with 'approveActions', never the person who asked) approves  -> Accepted
     or declines with a reason                                                  -> Declined
  3. The agent (or the manager) carries out the approved change from the ticket -> Completed
     The agent then replies to the customer and resolves the ticket as usual.
  A request nobody answers within APPROVAL_EXPIRE_HOURS (default 72) expires: that is not a decline
  (Nov 3). The ticket goes back to In progress and the agent can ask again.

Approvals tab: GET /api/staff/approvals lists requests (plus plan upgrade requests from customers, when
the caller may approve those). Everything is in the ticket's activity.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from config import settings
from database import transaction
from deps import Staff, require
from tickets import add_event, get_ticket, load_ticket, set_status
from voushify_client import VoushifyClient, get_voushify

router = APIRouter(prefix="/api/staff", tags=["Approvals"])

SELECT = ("SELECT r.*, t.reference, t.subject, t.customer_name, t.customer_email, t.customer_user_id, "
          "rq.name AS requested_by_name, d.name AS decided_by_name, c.name AS completed_by_name "
          "FROM action_requests r JOIN tickets t ON t.id = r.ticket_id "
          "JOIN staff rq ON rq.id = r.requested_by LEFT JOIN staff d ON d.id = r.decided_by "
          "LEFT JOIN staff c ON c.id = r.completed_by ")


def _iso(v):
    return v.isoformat() if v else None


def request_out(r: dict) -> dict:
    return {"id": r["id"], "ticket_reference": r["reference"], "ticket_subject": r["subject"],
            "customer_name": r["customer_name"], "customer_email": r["customer_email"],
            "customer_user_id": r["customer_user_id"], "tool": r["tool"], "tool_label": r["tool_label"],
            "values": r["input"] or {}, "reason": r["reason"], "status": r["status"],
            "requested_by": r["requested_by_name"], "requested_by_id": r["requested_by"],
            "created_at": _iso(r["created_at"]), "decided_by": r["decided_by_name"], "decision_note": r["decision_note"],
            "decided_at": _iso(r["decided_at"]), "completed_by": r["completed_by_name"], "result": r["result"],
            "completed_at": _iso(r["completed_at"])}


def open_request_for(conn, ticket_id: int) -> dict | None:
    """The pending or approved (not yet carried out) request on a ticket."""
    row = conn.execute(SELECT + "WHERE r.ticket_id = %s AND r.status IN ('pending', 'approved') "
                       "ORDER BY r.id DESC LIMIT 1", (ticket_id,)).fetchone()
    return request_out(row) if row else None


def latest_request_for(conn, ticket_id: int) -> dict | None:
    row = conn.execute(SELECT + "WHERE r.ticket_id = %s ORDER BY r.id DESC LIMIT 1", (ticket_id,)).fetchone()
    return request_out(row) if row else None


def _summary(values: dict) -> str:
    return ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in values.items() if str(v).strip())


def create_request(conn, ticket: dict, tool: dict, label: str, values: dict, reason: str, staff: Staff) -> int:
    if ticket["status"] == "resolved":
        raise HTTPException(status_code=409, detail="This ticket is resolved. A manager has to reopen it first.")
    if open_request_for(conn, ticket["id"]):
        raise HTTPException(status_code=409, detail="A request on this ticket is already waiting for a manager.")
    rid = conn.execute("INSERT INTO action_requests (ticket_id, tool, tool_label, input, reason, requested_by) "
                       "VALUES (%s,%s,%s,%s::jsonb,%s,%s) RETURNING id",
                       (ticket["id"], tool["key"], label, json.dumps(values), reason, staff.id)).fetchone()["id"]
    detail = _summary(values)
    add_event(conn, ticket["id"], "approval_requested", None, label + (f" ({detail})" if detail else ""), staff.id)
    set_status(conn, ticket, "request_sent", staff.id)
    return rid


def expire_stale(conn) -> list[int]:
    """Pending requests older than settings.approval_expire_hours become 'expired'. Returns their ids."""
    hours = settings.approval_expire_hours
    if hours <= 0:
        return []
    rows = conn.execute("UPDATE action_requests SET status = 'expired', decided_at = now(), "
                        "decision_note = %s WHERE status = 'pending' AND created_at < now() - make_interval(hours => %s) "
                        "RETURNING id, ticket_id, tool_label",
                        (f"No manager answered within {hours} hours.", hours)).fetchall()
    for r in rows:
        add_event(conn, r["ticket_id"], "approval_expired", r["tool_label"], f"{hours} hours", None)
        t = load_ticket(conn, r["ticket_id"])
        if t["status"] == "request_sent":
            set_status(conn, t, "in_progress", None)
    return [r["id"] for r in rows]


@router.get("/approvals")
def list_approvals(status: str = Query("pending", pattern="^(pending|decided|all)$"),
                   staff: Staff = Depends(require("approveActions"))):
    where = {"pending": "WHERE r.status = 'pending' ", "decided": "WHERE r.status <> 'pending' ", "all": ""}[status]
    with transaction() as conn:
        expire_stale(conn)
        rows = conn.execute(SELECT + where + "ORDER BY r.created_at DESC, r.id DESC LIMIT 200").fetchall()
        pending = conn.execute("SELECT count(*) AS n FROM action_requests WHERE status = 'pending'").fetchone()["n"]
    return {"items": [request_out(r) for r in rows], "pending": pending, "me": staff.id}


@router.get("/approvals/count")
def approvals_count(staff: Staff = Depends(require("approveActions", "approvePlanChange"))):
    with transaction() as conn:
        expire_stale(conn)
        actions = conn.execute("SELECT count(*) AS n FROM action_requests WHERE status = 'pending'").fetchone()["n"]
        plans = conn.execute("SELECT count(*) AS n FROM plan_change_requests WHERE status = 'pending'").fetchone()["n"]
    return {"actions": actions if staff.can("approveActions") else 0,
            "plans": plans if staff.can("approvePlanChange") else 0}


class Decision(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


def _decide(request_id: int, staff: Staff, approve: bool, note: str | None) -> dict:
    with transaction() as conn:
        r = conn.execute("SELECT * FROM action_requests WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
        if not r:
            raise HTTPException(status_code=404, detail="No such request.")
        if r["status"] != "pending":
            raise HTTPException(status_code=409, detail=f"This request was already {r['status']}.")
        if r["requested_by"] == staff.id:
            raise HTTPException(status_code=403, detail="Someone else has to approve your own request.")
        note = (note or "").strip() or None
        if not approve and (not note or len(note) < 3):
            raise HTTPException(status_code=422, detail="Say why you are declining (a few words).")
        conn.execute("UPDATE action_requests SET status = %s, decided_by = %s, decision_note = %s, decided_at = now() "
                     "WHERE id = %s", ("approved" if approve else "declined", staff.id, note, r["id"]))
        t = load_ticket(conn, r["ticket_id"])
        add_event(conn, t["id"], "approval_accepted" if approve else "approval_declined", r["tool_label"], note, staff.id)
        if t["status"] != "resolved":
            set_status(conn, t, "accepted" if approve else "declined", staff.id)
        return request_out(conn.execute(SELECT + "WHERE r.id = %s", (r["id"],)).fetchone())


@router.post("/approvals/{request_id}/approve")
def approve(request_id: int, body: Decision, staff: Staff = Depends(require("approveActions"))):
    return _decide(request_id, staff, True, body.note)


@router.post("/approvals/{request_id}/decline")
def decline(request_id: int, body: Decision, staff: Staff = Depends(require("approveActions"))):
    return _decide(request_id, staff, False, body.note)


@router.post("/tickets/{reference}/approval/run")
def run_approved(reference: str, staff: Staff = Depends(require("viewTickets")),
                 client: VoushifyClient = Depends(get_voushify)):
    """Carry out the approved change. The person who asked, or anyone who may approve, can do it."""
    from routes.ticket_fix_tools import BY_KEY, execute_tool

    with transaction() as conn:
        ticket = get_ticket(conn, reference, lock=True)
        r = conn.execute("SELECT * FROM action_requests WHERE ticket_id = %s AND status = 'approved' "
                         "ORDER BY id DESC LIMIT 1 FOR UPDATE", (ticket["id"],)).fetchone()
        if not r:
            raise HTTPException(status_code=409, detail="There is no approved request to carry out on this ticket.")
        if r["requested_by"] != staff.id and not staff.can("approveActions"):
            raise HTTPException(status_code=403, detail="Only the person who asked, or a manager, can carry this out.")
        tool = BY_KEY.get(r["tool"])
        if not tool:
            raise HTTPException(status_code=409, detail="This fix tool no longer exists.")
        run_id, summary = execute_tool(conn, ticket, r["tool"], r["input"] or {}, r["reason"], staff, client,
                                       approved_request=r["id"])
        conn.execute("UPDATE action_requests SET status = 'completed', completed_by = %s, result = %s, "
                     "completed_at = now() WHERE id = %s", (staff.id, summary, r["id"]))
        add_event(conn, ticket["id"], "approval_completed", r["tool_label"], summary, staff.id)
        t = load_ticket(conn, ticket["id"])
        set_status(conn, t, "completed", staff.id)
    return {"run_id": run_id, "summary": summary}


@router.post("/tickets/{reference}/approval/cancel")
def cancel(reference: str, staff: Staff = Depends(require("viewTickets"))):
    """Withdraw a request that is still waiting (only the person who asked, or a manager)."""
    with transaction() as conn:
        ticket = get_ticket(conn, reference, lock=True)
        r = conn.execute("SELECT * FROM action_requests WHERE ticket_id = %s AND status IN ('pending', 'approved') "
                         "ORDER BY id DESC LIMIT 1 FOR UPDATE", (ticket["id"],)).fetchone()
        if not r:
            raise HTTPException(status_code=409, detail="Nothing to cancel on this ticket.")
        if r["requested_by"] != staff.id and not staff.can("approveActions"):
            raise HTTPException(status_code=403, detail="Only the person who asked, or a manager, can cancel it.")
        conn.execute("UPDATE action_requests SET status = 'cancelled' WHERE id = %s", (r["id"],))
        add_event(conn, ticket["id"], "approval_cancelled", r["tool_label"], None, staff.id)
        t = load_ticket(conn, ticket["id"])
        if t["status"] in ("request_sent", "accepted"):
            set_status(conn, t, "in_progress", staff.id)
    return {"ok": True}

"""Upgrade to Pro approvals (Reda, 27 Oct): customers ask on Help and Support, a manager approves or
declines here. Only an approval changes the plan in Voushify. Permission 'approvePlanChange'
(Managers and Super Admin by default)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from database import transaction
from deps import Staff, require
from routes.voushes import voushify_http_error
from voushify_client import VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/staff/plan-requests", tags=["Plan requests"])


def _out(r: dict) -> dict:
    return {"id": r["id"], "customer_user_id": r["customer_user_id"], "customer_name": r["customer_name"],
            "customer_email": r["customer_email"], "from_plan": r["from_plan"], "to_plan": r["to_plan"],
            "note": r["note"], "status": r["status"], "decided_by": r.get("decided_by_name"),
            "decision_note": r["decision_note"], "created_at": r["created_at"].isoformat(),
            "decided_at": r["decided_at"].isoformat() if r["decided_at"] else None}


SELECT = ("SELECT r.*, s.name AS decided_by_name FROM plan_change_requests r "
          "LEFT JOIN staff s ON s.id = r.decided_by ")


@router.get("")
def list_requests(status: str = Query("pending", pattern="^(pending|decided|all)$"),
                  _: Staff = Depends(require("approvePlanChange"))):
    where = {"pending": "WHERE r.status = 'pending' ", "decided": "WHERE r.status <> 'pending' ", "all": ""}[status]
    with transaction() as conn:
        rows = conn.execute(SELECT + where + "ORDER BY r.created_at DESC, r.id DESC LIMIT 200").fetchall()
        pending = conn.execute("SELECT count(*) AS n FROM plan_change_requests WHERE status = 'pending'").fetchone()["n"]
    return {"items": [_out(r) for r in rows], "pending": pending}


@router.get("/count")
def pending_count(_: Staff = Depends(require("approvePlanChange"))):
    with transaction() as conn:
        return {"pending": conn.execute("SELECT count(*) AS n FROM plan_change_requests WHERE status = 'pending'").fetchone()["n"]}


class Decision(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


def _pending(conn, request_id: int) -> dict:
    r = conn.execute("SELECT * FROM plan_change_requests WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="No such request.")
    if r["status"] != "pending":
        raise HTTPException(status_code=409, detail=f"This request was already {r['status']}.")
    return r


@router.post("/{request_id}/approve")
def approve(request_id: int, body: Decision, staff: Staff = Depends(require("approvePlanChange")),
            client: VoushifyClient = Depends(get_voushify)):
    with transaction() as conn:
        r = _pending(conn, request_id)
        try:
            client.user_action(r["customer_user_id"], "plan", staff_email=staff.email,
                               reason=f"Approved upgrade request #{r['id']}", plan=r["to_plan"])
        except VoushifyError as exc:
            raise voushify_http_error(exc)
        conn.execute("UPDATE plan_change_requests SET status = 'approved', decided_by = %s, decision_note = %s, "
                     "decided_at = now() WHERE id = %s", (staff.id, (body.note or "").strip() or None, r["id"]))
        row = conn.execute(SELECT + "WHERE r.id = %s", (r["id"],)).fetchone()
    return _out(row)


@router.post("/{request_id}/decline")
def decline(request_id: int, body: Decision, staff: Staff = Depends(require("approvePlanChange"))):
    note = (body.note or "").strip()
    if len(note) < 3:
        raise HTTPException(status_code=422, detail="Tell the customer why (a few words).")
    with transaction() as conn:
        r = _pending(conn, request_id)
        conn.execute("UPDATE plan_change_requests SET status = 'declined', decided_by = %s, decision_note = %s, "
                     "decided_at = now() WHERE id = %s", (staff.id, note, r["id"]))
        row = conn.execute(SELECT + "WHERE r.id = %s", (r["id"],)).fetchone()
    return _out(row)

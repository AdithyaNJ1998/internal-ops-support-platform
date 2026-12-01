"""Fix tools for internal ops (Reda: "suggested fix tools", e.g. merge accounts).

Each tool changes data in Voushify through its ops API (the mock locally), never by copying customer
data here. Every run is logged in fix_tool_runs. Needs the 'useFixTools' permission (Super Admin by
default). Since Nov 3 this standalone page also needs 'approveActions' (managers and up), because it runs
without a ticket and so without the approval flow; agents use the tools on the ticket page. Each tool has a preview (shows exactly what will change) and a run (does it).
To add a tool: add it to TOOLS, add a preview and a run route, and add its card in FixTools.tsx.
"""
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database import transaction
from deps import Staff, require_all
from routes.voushes import voushify_http_error
from normalize import as_id, user_id_forms
from tickets import add_event
from voushify_client import VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/staff/fix-tools", tags=["Fix tools"])

TOOLS = [
    {"key": "merge_accounts", "label": "Merge two customer accounts",
     "description": "The same person signed up twice. Their voushes and support tickets move to the account "
                    "you keep, and the other account is closed (it can no longer sign in)."},
    {"key": "set_account_status", "label": "Reactivate or suspend an account",
     "description": "Turn a suspended account back on, or suspend one (for example a spam account)."},
]


def _profile(client: VoushifyClient, user_id: str) -> dict:
    try:
        user = client.get_user(str(user_id).strip())
    except VoushifyError as exc:
        if exc.status == 404:
            raise HTTPException(status_code=404, detail=f"No Voushify account with id {user_id}.")
        raise voushify_http_error(exc)
    if isinstance(user, dict) and user.get("id") is not None:
        user = {**user, "id": as_id(user["id"])}
    return user


def _ticket_counts(conn, user_id) -> dict:
    # Pass text, never a raw int: customer_user_id is text, and 1001 must also match u_1001.
    r = conn.execute("SELECT count(*) AS total, count(*) FILTER (WHERE status <> 'resolved') AS open "
                     "FROM tickets WHERE customer_user_id = ANY(%s)", (user_id_forms(user_id),)).fetchone()
    return {"total": r["total"], "open": r["open"]}


def _log(conn, tool: str, staff: Staff, data: dict, result: dict) -> int:
    return conn.execute("INSERT INTO fix_tool_runs (tool, staff_id, staff_email, input, result) "
                        "VALUES (%s,%s,%s,%s::jsonb,%s::jsonb) RETURNING id",
                        (tool, staff.id, staff.email, json.dumps(data), json.dumps(result, default=str))).fetchone()["id"]


@router.get("")
def list_tools(_: Staff = Depends(require_all("useFixTools", "approveActions"))):
    return TOOLS


@router.get("/runs")
def runs(_: Staff = Depends(require_all("useFixTools", "approveActions"))):
    """The last 50 fix tool runs, newest first (who did what and why)."""
    with transaction() as conn:
        rows = conn.execute("SELECT id, tool, staff_email, input, result, created_at FROM fix_tool_runs "
                            "ORDER BY created_at DESC, id DESC LIMIT 50").fetchall()
    return [{**r, "created_at": r["created_at"].isoformat()} for r in rows]


# ---- merge accounts --------------------------------------------------------------------------

class MergeBody(BaseModel):
    keep_user_id: str = Field(min_length=1, max_length=100)
    merge_user_id: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=5, max_length=500)


def _check_pair(keep: dict, gone: dict) -> None:
    if keep["id"] == gone["id"]:
        raise HTTPException(status_code=422, detail="Pick two different accounts.")
    if "merged" in (keep.get("account_status"), gone.get("account_status")):
        raise HTTPException(status_code=409, detail="One of these accounts was already merged into another.")


@router.get("/merge-accounts/preview")
def merge_preview(keep: str, merge: str, _: Staff = Depends(require_all("useFixTools", "approveActions")),
                  client: VoushifyClient = Depends(get_voushify)):
    """Both accounts side by side, and what the merge would move."""
    a, b = _profile(client, keep), _profile(client, merge)
    _check_pair(a, b)
    with transaction() as conn:
        ta, tb = _ticket_counts(conn, a["id"]), _ticket_counts(conn, b["id"])
    warnings = []
    if a.get("email", "").lower() != b.get("email", "").lower() and a.get("name", "").lower() != b.get("name", "").lower():
        warnings.append("These accounts have a different name and email. Make sure they really are the same person.")
    if b.get("plan") and a.get("plan") and b["plan"] != a["plan"]:
        warnings.append(f"The account you keep stays on its own plan ({a['plan']}); the {b['plan']} plan of the "
                        "closed account is not carried over.")
    return {"keep": {**a, "ticket_counts": ta}, "merge": {**b, "ticket_counts": tb},
            "will_move": {"voushes": (b.get("voush_counts") or {}).get("total", 0), "tickets": tb["total"]},
            "warnings": warnings}


@router.post("/merge-accounts")
def merge_accounts(body: MergeBody, staff: Staff = Depends(require_all("useFixTools", "approveActions")),
                   client: VoushifyClient = Depends(get_voushify)):
    keep, gone = _profile(client, body.keep_user_id), _profile(client, body.merge_user_id)
    _check_pair(keep, gone)
    try:
        result = client.merge_users(keep_user_id=keep["id"], merge_user_id=gone["id"], staff_email=staff.email,
                                    reason=body.reason.strip())
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    with transaction() as conn:
        moved = conn.execute("UPDATE tickets SET customer_user_id = %s, updated_at = now() WHERE customer_user_id = ANY(%s) "
                             "RETURNING id, reference", (as_id(keep["id"]), user_id_forms(gone["id"]))).fetchall()
        for t in moved:
            add_event(conn, t["id"], "customer_merged", gone["id"], keep["id"], staff.id)
        summary = {"kept": keep["id"], "merged": gone["id"], "moved_voushes": len(result.get("moved_voush_ids", [])),
                   "moved_tickets": [t["reference"] for t in moved]}
        run_id = _log(conn, "merge_accounts", staff, body.model_dump(), summary)
    return {"run_id": run_id, **summary, "kept_profile": result.get("kept")}


# ---- reactivate / suspend ------------------------------------------------------------------

class StatusBody(BaseModel):
    user_id: str = Field(min_length=1, max_length=100)
    account_status: str = Field(pattern="^(active|suspended)$")
    reason: str = Field(min_length=5, max_length=500)


@router.get("/account-status/preview")
def status_preview(user_id: str, _: Staff = Depends(require_all("useFixTools", "approveActions")),
                   client: VoushifyClient = Depends(get_voushify)):
    p = _profile(client, user_id)
    with transaction() as conn:
        return {"user": {**p, "ticket_counts": _ticket_counts(conn, p["id"])}}


@router.post("/account-status")
def set_status(body: StatusBody, staff: Staff = Depends(require_all("suspendAccounts", "approveActions")),
               client: VoushifyClient = Depends(get_voushify)):
    p = _profile(client, body.user_id)
    if p.get("account_status") == body.account_status:
        raise HTTPException(status_code=409, detail=f"This account is already {body.account_status}.")
    try:
        result = client.set_account_status(p["id"], account_status=body.account_status, staff_email=staff.email,
                                           reason=body.reason.strip())
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    summary = {"user": p["id"], "before": result.get("before"), "after": body.account_status}
    with transaction() as conn:
        run_id = _log(conn, "set_account_status", staff, body.model_dump(), summary)
    return {"run_id": run_id, **summary, "profile": result.get("user")}

"""Fix tools on the ticket page (Reda, 13 and 27 Oct): the right-hand column shows "Suggested tools" for
the ticket's topic and "Other tools" below. Each tool fixes something on the ticket's customer in
Voushify (through its ops API, the mock locally), is logged in fix_tool_runs with the ticket, and adds
a "Used fix tool" line to the ticket's activity.

Each tool names the permission it needs (Nov 3: every role only sees the tools it may use):
  useFixTools      password reset, change email, verify by hand, merge duplicate
  manageBilling    change plan, refund                      (sensitive)
  suspendAccounts  suspend / reactivate                     (sensitive)
  moderateVoushes  remove or dismiss a reported voush
Sensitive tools need a manager's approval: staff without 'approveActions' send a request instead
(ticket status "Request sent"), see routes/approvals.py.

To add a tool: add an entry to TOOLS (key, label, description, permission, sensitive, topics it is
suggested for, fields) and a branch in _run(). If it needs a new permission, add one line to
permissions.PERMISSIONS. The ticket page builds the form from `fields`, so no frontend change is needed.
"""
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database import transaction
from deps import Staff, require
from routes.voushes import voushify_http_error
from normalize import as_id, user_id_forms
from tickets import add_event, get_ticket
from voushify_client import VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/staff/tickets", tags=["Fix tools"])

PLANS = ["free", "basic", "pro", "premium"]

# topics: ticket topic keys (see ticket_categories) this tool is suggested for.
# field types: text, email, number, select (with options), customer (search box for another account).
TOOLS = [
    {"key": "password_reset", "permission": "useFixTools", "sensitive": False, "label": "Send password reset link",
     "description": "Email the customer a fresh link to set a new password.",
     "topics": ["account_login"], "fields": []},
    {"key": "change_email", "permission": "useFixTools", "sensitive": False, "label": "Change login email",
     "description": "Move the login to a new email address (for example they lost access to the old one).",
     "topics": ["account_login", "tech_notifications"],
     "fields": [{"name": "new_email", "label": "New email", "type": "email"}]},
    {"key": "verify_manually", "permission": "useFixTools", "sensitive": False, "label": "Verify account by hand",
     "description": "Mark the account verified after you checked their ID or student documents yourself.",
     "topics": ["verification"], "fields": []},
    {"key": "change_plan", "permission": "manageBilling", "sensitive": True, "label": "Change plan",
     "description": "Move the customer to another plan.",
     "topics": ["billing_plan", "billing"],
     "fields": [{"name": "plan", "label": "New plan", "type": "select", "options": PLANS}]},
    {"key": "refund", "permission": "manageBilling", "sensitive": True, "label": "Issue a refund",
     "description": "Refund the customer, up to 500 USD.",
     "topics": ["billing", "billing_plan", "feedback_unhappy"],
     "fields": [{"name": "amount", "label": "Amount (USD)", "type": "number"}]},
    {"key": "hide_reported_voush", "permission": "moderateVoushes", "sensitive": False, "label": "Remove a reported voush",
     "description": "Take down a public voush on this customer's profile that someone reported.",
     "topics": ["sharing_reports", "voush_requests"],
     "fields": [{"name": "voush_id", "label": "Reported voush", "type": "select", "options": []}]},
    {"key": "dismiss_voush_report", "permission": "moderateVoushes", "sensitive": False, "label": "Dismiss a voush report",
     "description": "The reported voush is fine: keep it on the profile and close the report.",
     "topics": ["sharing_reports"],
     "fields": [{"name": "voush_id", "label": "Reported voush", "type": "select", "options": []}]},
    {"key": "merge_accounts", "permission": "useFixTools", "sensitive": False, "label": "Merge a duplicate account",
     "description": "The customer signed up twice. The other account's voushes and tickets move to this "
                    "customer, and the other account is closed.",
     "topics": ["account_login"],
     "fields": [{"name": "other_user_id", "label": "Duplicate account to close", "type": "customer"}]},
    {"key": "set_account_status", "permission": "suspendAccounts", "sensitive": True, "label": "Suspend or reactivate account",
     "description": "Suspend this account (for example spam), or turn a suspended account back on.",
     "topics": ["account_login", "sharing_reports"], "fields": []},
]
BY_KEY = {t["key"]: t for t in TOOLS}


class RunBody(BaseModel):
    values: dict = Field(default_factory=dict)
    reason: str = Field(min_length=5, max_length=500)


def _profile(client: VoushifyClient, user_id: str) -> dict:
    try:
        user = client.get_user(user_id)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    if isinstance(user, dict) and user.get("id") is not None:
        user = {**user, "id": as_id(user["id"])}
    return user


def _reported(client: VoushifyClient, user_id: str) -> tuple[list[dict], str | None]:
    """Reported voushes for this user, plus an error when the endpoint is not available.

    A 404 used to come back as an empty list, which looked like "nothing was reported".
    """
    try:
        items = client.list_reported_voushes(page_size=100).get("items", [])
    except VoushifyError as exc:
        if exc.status == 404:
            return [], exc.detail or "Reported voushes are not available from Voushify yet."
        return [], None
    return [v for v in items if as_id(v.get("voushee_id")) == as_id(user_id)], None


def _tool_for(tool: dict, p: dict | None, reported: list[dict], reported_error: str | None = None) -> dict:
    """The tool as the ticket page shows it, with options and anything that makes it unavailable now."""
    t = {k: v for k, v in tool.items() if k not in ("topics", "permission")}
    t["fields"] = [dict(f) for f in tool["fields"]]
    why = None
    if p is None:
        why = "Voushify profile unavailable."
    elif p.get("account_status") == "merged":
        why = "This account was merged into another one."
    elif tool["key"] == "verify_manually" and (p.get("id_verified") if "id_verified" in p else p.get("verified")):
        why = "Already verified."
    elif tool["key"] == "change_plan":
        t["fields"][0]["options"] = [x for x in PLANS if x != p.get("plan")]
    elif tool["key"] in ("hide_reported_voush", "dismiss_voush_report"):
        t["fields"][0]["options"] = [{"value": v["id"], "label": f"{(v.get('text') or v['id'])[:60]} "
                                      f"({v.get('report_reason') or 'reported'})"} for v in reported]
        if reported_error:
            why = reported_error
        elif not reported:
            why = "No reported voushes on this profile."
    elif tool["key"] == "set_account_status":
        suspended = p.get("account_status") == "suspended"
        t["label"] = "Reactivate account" if suspended else "Suspend account"
        t["description"] = ("Turn this suspended account back on." if suspended
                            else "Suspend this account (for example a spam account). They can't sign in until reactivated.")
    t["unavailable"] = why
    return t


def visible_tools(staff: Staff) -> list[dict]:
    """The tools this staff member's role may use (Nov 3: each role only sees its own tools)."""
    return [t for t in TOOLS if staff.can(t["permission"])]


@router.get("/{reference}/fix-tools")
def ticket_tools(reference: str, staff: Staff = Depends(require("viewTickets")),
                 client: VoushifyClient = Depends(get_voushify)):
    from routes.approvals import open_request_for

    with transaction() as conn:
        ticket = get_ticket(conn, reference)
        runs = conn.execute("SELECT r.tool, r.staff_email, r.result, r.created_at FROM fix_tool_runs r "
                            "WHERE r.ticket_id = %s ORDER BY r.created_at DESC, r.id DESC LIMIT 10",
                            (ticket["id"],)).fetchall()
        pending = open_request_for(conn, ticket["id"])
    mine = visible_tools(staff)
    p, error = None, None
    try:
        p = client.get_user(ticket["customer_user_id"])
    except VoushifyError as exc:
        error = exc.detail
    needs_reported = any(t["key"] in ("hide_reported_voush", "dismiss_voush_report") for t in mine)
    reported, reported_error = _reported(client, p["id"]) if p and needs_reported else ([], None)
    approver = staff.can("approveActions")
    tools = []
    for d in mine:
        t = _tool_for(d, p, reported, reported_error)
        t["needs_approval"] = bool(d["sensitive"]) and not approver
        if t["needs_approval"] and pending and not t["unavailable"]:
            t["unavailable"] = "A request on this ticket is already waiting for a manager."
        tools.append((t, d))
    topic = ticket["topic"]
    return {
        "can_use": bool(mine),
        "customer": p and {k: p.get(k) for k in ("id", "name", "email", "plan", "account_status", "verified",
                                                 "email_verified", "phone_verified", "id_verified")},
        "customer_error": error,
        "suggested": [t for t, d in tools if topic in d["topics"]],
        "other": [t for t, d in tools if topic not in d["topics"]],
        "recent": [{"tool": BY_KEY.get(r["tool"], {}).get("label", r["tool"]), "by": r["staff_email"],
                    "summary": (r["result"] or {}).get("summary"), "at": r["created_at"].isoformat()} for r in runs],
    }


def _need(values: dict, name: str) -> str:
    v = str(values.get(name) or "").strip()
    if not v:
        raise HTTPException(status_code=422, detail=f"Fill in: {name.replace('_', ' ')}.")
    return v


def _run(key: str, values: dict, reason: str, p: dict, staff: Staff, client: VoushifyClient, conn) -> str:
    """Does the fix in Voushify and returns one line saying what changed."""
    uid, me = p["id"], staff.email
    if key == "password_reset":
        r = client.user_action(uid, "password-reset", staff_email=me, reason=reason)
        return f"Password reset link sent to {r['sent_to']}"
    if key == "change_email":
        r = client.user_action(uid, "email", staff_email=me, reason=reason, new_email=_need(values, "new_email"))
        return f"Login email changed from {r['before']} to {r['after']}"
    if key == "verify_manually":
        client.user_action(uid, "verify", staff_email=me, reason=reason)
        return "Account marked verified"
    if key == "change_plan":
        plan = _need(values, "plan")
        if plan not in PLANS:
            raise HTTPException(status_code=422, detail=f"Plan must be one of {', '.join(PLANS)}.")
        r = client.user_action(uid, "plan", staff_email=me, reason=reason, plan=plan)
        return f"Plan changed from {r['before']} to {r['after']}"
    if key == "refund":
        try:
            amount = float(_need(values, "amount"))
        except ValueError:
            raise HTTPException(status_code=422, detail="Amount must be a number.")
        r = client.user_action(uid, "refunds", staff_email=me, reason=reason, amount=amount)
        return f"Refunded {r['amount']:.2f} {r['currency']} ({r['id']})"
    if key in ("hide_reported_voush", "dismiss_voush_report"):
        vid = _need(values, "voush_id")
        if vid not in {v["id"] for v in _reported(client, uid)[0]}:
            raise HTTPException(status_code=422, detail="That voush is not a reported voush on this customer's profile.")
        hide = key == "hide_reported_voush"
        client.resolve_reported_voush(vid, action="remove" if hide else "dismiss", staff_email=me, note=reason)
        return f"Reported voush {vid} {'removed' if hide else 'kept, report dismissed'}"
    if key == "merge_accounts":
        other = _profile(client, _need(values, "other_user_id"))
        if other["id"] == uid:
            raise HTTPException(status_code=422, detail="Pick the other account, not this customer.")
        if other.get("account_status") == "merged":
            raise HTTPException(status_code=409, detail="That account was already merged into another.")
        r = client.merge_users(keep_user_id=uid, merge_user_id=other["id"], staff_email=me, reason=reason)
        moved = conn.execute("UPDATE tickets SET customer_user_id = %s, updated_at = now() WHERE customer_user_id = ANY(%s) "
                             "RETURNING id", (as_id(uid), user_id_forms(other["id"]))).fetchall()
        for t in moved:
            add_event(conn, t["id"], "customer_merged", other["id"], uid, staff.id)
        return (f"Merged {other['name']} ({other['id']}) into this customer: "
                f"{len(r.get('moved_voush_ids', []))} voushes and {len(moved)} tickets moved")
    if key == "set_account_status":
        new = "active" if p.get("account_status") == "suspended" else "suspended"
        client.set_account_status(uid, account_status=new, staff_email=me, reason=reason)
        return "Account reactivated" if new == "active" else "Account suspended"
    raise HTTPException(status_code=404, detail="No such fix tool.")


def check_tool(tool: dict, p: dict, client: VoushifyClient) -> dict:
    needs_reported = tool["key"] in ("hide_reported_voush", "dismiss_voush_report")
    if needs_reported:
        reported, reported_error = _reported(client, p["id"])
    else:
        reported, reported_error = [{"id": "-"}], None
    shown = _tool_for(tool, p, reported, reported_error)
    if shown["unavailable"]:
        raise HTTPException(status_code=409, detail=shown["unavailable"])
    return shown


def execute_tool(conn, ticket: dict, key: str, values: dict, reason: str, staff: Staff,
                 client: VoushifyClient, *, approved_request: int | None = None) -> tuple[int, str]:
    """Run the tool now, log it and add it to the ticket's activity. Returns (run id, summary)."""
    tool = BY_KEY[key]
    p = _profile(client, ticket["customer_user_id"])
    shown = check_tool(tool, p, client)
    try:
        summary = _run(key, values, reason, p, staff, client, conn)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    add_event(conn, ticket["id"], "fix_tool_used", shown["label"], summary, staff.id)
    run_id = conn.execute(
        "INSERT INTO fix_tool_runs (tool, staff_id, staff_email, input, result, ticket_id) "
        "VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,%s) RETURNING id",
        (key, staff.id, staff.email, json.dumps({"customer": p["id"], "values": values, "reason": reason,
                                                 "approved_request": approved_request}),
         json.dumps({"summary": summary}), ticket["id"])).fetchone()["id"]
    return run_id, summary


@router.post("/{reference}/fix-tools/{key}")
def run_tool(reference: str, key: str, body: RunBody, staff: Staff = Depends(require("viewTickets")),
             client: VoushifyClient = Depends(get_voushify)):
    """Run a tool. A sensitive tool (billing, refunds, plan changes, suspending) run by someone without
    'approveActions' is not run: it becomes a request for a manager (ticket status: Request sent)."""
    from routes.approvals import create_request

    tool = BY_KEY.get(key)
    if not tool:
        raise HTTPException(status_code=404, detail="No such fix tool.")
    if not staff.can(tool["permission"]):
        raise HTTPException(status_code=403, detail="Your role cannot use this tool.")
    reason = body.reason.strip()
    with transaction() as conn:
        ticket = get_ticket(conn, reference, lock=True)
        if tool["sensitive"] and not staff.can("approveActions"):
            p = _profile(client, ticket["customer_user_id"])
            shown = check_tool(tool, p, client)
            _validate(key, body.values)
            req = create_request(conn, ticket, tool, shown["label"], body.values, reason, staff)
            return {"requested": True, "request_id": req,
                    "summary": f"{shown['label']}: sent to a manager for approval"}
        run_id, summary = execute_tool(conn, ticket, key, body.values, reason, staff, client)
    return {"run_id": run_id, "summary": summary}


def _validate(key: str, values: dict) -> None:
    """Form checks done before a request goes to a manager (the same as when it runs)."""
    for f in BY_KEY[key]["fields"]:
        _need(values, f["name"])
    if key == "change_plan" and values.get("plan") not in PLANS:
        raise HTTPException(status_code=422, detail=f"Plan must be one of {', '.join(PLANS)}.")
    if key == "refund":
        try:
            amount = float(values.get("amount"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="Amount must be a number.")
        if not 0 < amount <= 500:
            raise HTTPException(status_code=422, detail="Refund amount must be more than 0 and at most 500.")

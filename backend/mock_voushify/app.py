"""A local stand-in for the Voushify ops API, with made-up data. NOT the real Voushify.

Run on its own:   uvicorn mock_voushify.app:app --port 8100
Or in-process:    VOUSHIFY_API_BASE_URL=inprocess (the backend then calls this app directly)

Every /ops/v1 call needs header X-Ops-Api-Key (MOCK_VOUSHIFY_API_KEY, default "dev-mock-key").
Changing calls also need X-Acting-Staff-Email, and the same address in the body as acting_staff_email.
Both must be @voushify.com. User ids on the wire are integers (1001). The older u_1001 form still
looks up the same person, so the demo data keeps working.
Errors come back as {"detail": "..."} like the real API.
The /ops/v1/_mock/... routes exist only here: they play the customer's side (signing in to
Voushify, answering a consent request) so the flows can be clicked through locally.
"""
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

from datetime import date as _date

from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, BeforeValidator

# Live writes send user ids as JSON integers. Accept those and the older u_1001 text.
UserId = Annotated[str, BeforeValidator(lambda value: "" if value is None else str(value).strip())]

app = FastAPI(title="MOCK Voushify ops API (local only)")

HANDOFF_TTL_SECONDS = 120


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _checks(email: bool, phone: bool, id_ok: bool) -> dict:
    # `verified` stays the ID check so older callers keep working. The three flags are separate.
    return {"email_verified": email, "phone_verified": phone, "id_verified": id_ok, "verified": id_ok}


USERS: dict[str, dict] = {
    "u_1001": {"id": "u_1001", "email": "maya.patel@example.com", "name": "Maya Patel", "handle": "mayap",
               "plan": "pro", "account_status": "active", **_checks(True, True, True), "joined_at": "2025-03-14T10:00:00+00:00"},
    "u_1002": {"id": "u_1002", "email": "leo.martins@example.com", "name": "Leo Martins", "handle": "leom",
               "plan": "basic", "account_status": "active", **_checks(True, False, False), "joined_at": "2025-08-02T15:30:00+00:00"},
    "u_1003": {"id": "u_1003", "email": "sara.kim@example.com", "name": "Sara Kim", "handle": "sarak",
               "plan": "premium", "account_status": "active", **_checks(True, True, True), "joined_at": "2024-11-20T09:12:00+00:00"},
    "u_1004": {"id": "u_1004", "email": "omar.haddad@example.com", "name": "Omar Haddad", "handle": "omarh",
               "plan": "free", "account_status": "suspended", **_checks(True, False, True), "joined_at": "2026-01-05T18:45:00+00:00"},
    # Extra demo customers (3 Nov) for the bigger demo ticket pack in db/012.
    "u_1005": {"id": "u_1005", "email": "priya.nair@example.com", "name": "Priya Nair", "handle": "priyan",
               "plan": "basic", "account_status": "active", **_checks(False, False, False), "joined_at": "2026-06-11T08:20:00+00:00"},
    "u_1006": {"id": "u_1006", "email": "jonah.reed@example.com", "name": "Jonah Reed", "handle": "jonahr",
               "plan": "free", "account_status": "active", **_checks(True, True, True), "joined_at": "2025-12-01T12:00:00+00:00"},
    "u_1007": {"id": "u_1007", "email": "elena.rossi@example.com", "name": "Elena Rossi", "handle": "elenar",
               "plan": "premium", "account_status": "active", **_checks(True, True, True), "joined_at": "2024-05-09T17:40:00+00:00"},
    "u_1008": {"id": "u_1008", "email": "kofi.mensah@example.com", "name": "Kofi Mensah", "handle": "kofim",
               "plan": "pro", "account_status": "active", **_checks(True, False, False), "joined_at": "2025-10-23T09:05:00+00:00"},
    # A second Maya, named so staff can tell the accounts apart (the email is the old one).
    "u_1009": {"id": "u_1009", "email": "maya.patel.old@example.com", "name": "Maya Patel (old account)", "handle": "mayap2",
               "plan": "free", "account_status": "active", **_checks(False, False, False), "joined_at": "2026-10-30T21:10:00+00:00"},
}

# type: public | network | restricted, or any other Voushify type (never shown to staff).
# reported: a viewer reported it (only matters for public). hidden: staff moderated a reported public voush.
VOUSHES: dict[str, dict] = {}


def _voush(vid, voushee, author, vtype, text, reported=False, reason=None, attachments=(), reports=None):
    created = "2026-09-1%sT12:00:00+00:00" % vid[-1]
    if reports is None:
        reports = [{"reason": reason, "reported_at": created, "reporter": "A viewer"}] if reported else []
    VOUSHES[vid] = {"id": vid, "voushee_id": voushee, "author_name": author, "type": vtype, "text": text,
                    "reported": bool(reported or reports), "report_reason": reason, "reports": reports,
                    "hidden": False, "created_at": created,
                    "attachments": [dict(a, id=f"{vid}_a{i}") for i, a in enumerate(attachments, 1)]}


ATTACHMENT_BYTES = b"Mock attachment content (not a real file).\n"


_voush("v_501", "u_1001", "Daniel Ortiz", "public", "Maya delivered our redesign two weeks early. Highly recommend.")
_voush("v_502", "u_1001", "Anon Viewer", "public", "This person is a scammer, do not trust them!!", True, "Harassment")
_voush("v_503", "u_1001", "Priya Shah", "network", "Worked with Maya at Lumen; dependable and kind.",
       attachments=[{"kind": "document", "file_name": "reference.pdf", "content_type": "application/pdf", "size_bytes": 42}])
_voush("v_504", "u_1001", "Chris Wu", "restricted", "Maya handled a sensitive HR matter for us discreetly.")
_voush("v_505", "u_1001", "Jordan Lee", "other", "Stands for any type other than public, network or restricted.")
_voush("v_506", "u_1002", "Kim Novak", "public", "Leo fixed my bike for free. Great guy.")
_voush("v_507", "u_1002", "Unknown", "public", "Fake reviews everywhere on this profile.", True, "Spam")
_voush("v_508", "u_1003", "Ana Silva", "restricted", "Sara mentored me through my first year.")
_voush("v_509", "u_1003", "Tom Baker", "public", "Sara's references are made up.", True, "False information")

CONSENTS: dict[str, dict] = {}
HANDOFFS: dict[str, dict] = {}

# Fix tools change USERS and VOUSHES; keep the starting data so tests (and you) can put it back.
import copy as _copy  # noqa: E402

_SEED_USERS = _copy.deepcopy(USERS)
_SEED_VOUSHEES = {vid: v["voushee_id"] for vid, v in VOUSHES.items()}


REFUNDS: list[dict] = []
PLANS = ("free", "basic", "pro", "premium")


def reset_fix_tool_state() -> None:
    USERS.clear()
    USERS.update(_copy.deepcopy(_SEED_USERS))
    REFUNDS.clear()
    for vid, owner in _SEED_VOUSHEES.items():
        if vid in VOUSHES:
            VOUSHES[vid]["voushee_id"] = owner


def require_key(x_ops_api_key: str | None = Header(default=None)) -> None:
    expected = os.getenv("MOCK_VOUSHIFY_API_KEY", "dev-mock-key")
    if not x_ops_api_key:
        raise HTTPException(status_code=401, detail="Missing API key.")
    if not secrets.compare_digest(x_ops_api_key, expected):
        raise HTTPException(status_code=403, detail="This API key is not allowed.")


def acting_staff(x_acting_staff_email: str | None = Header(default=None)) -> str:
    if not x_acting_staff_email or not x_acting_staff_email.lower().endswith("@voushify.com"):
        raise HTTPException(status_code=422, detail="X-Acting-Staff-Email must be a @voushify.com address.")
    return x_acting_staff_email.strip().lower()


def _same_staff(header: str, body_email: str | None) -> None:
    """The live API rejects a write when the header and the body name different people."""
    if header != (body_email or "").strip().lower():
        raise HTTPException(status_code=422, detail="X-Acting-Staff-Email must match acting_staff_email.")


def _canon_uid(value) -> str:
    """1001, "1001", and "u_1001" are the same mock user. Other ids stay as text."""
    if isinstance(value, bool) or value is None:
        return "" if value is None else str(value)
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    if len(text) > 2 and text.lower().startswith("u_") and text[2:].isdigit():
        return text[2:]
    return text


def _same_uid(a, b) -> bool:
    return _canon_uid(a) == _canon_uid(b) and _canon_uid(a) != ""


def _public_id(value):
    """Wire form: Voushify user ids are integers."""
    text = _canon_uid(value)
    return int(text) if text.isdigit() else value


def _public_user(user: dict) -> dict:
    out = dict(user)
    out["id"] = _public_id(user["id"])
    if out.get("merged_into") is not None:
        out["merged_into"] = _public_id(out["merged_into"])
    return out


def _public_consent(consent: dict) -> dict:
    return {**consent, "user_id": _public_id(consent["user_id"])}


def _page(items: list, page: int, page_size: int) -> dict:
    start = (page - 1) * page_size
    return {"items": items[start:start + page_size], "total": len(items), "page": page, "page_size": page_size}


def _consent_granted(user_id, ticket_reference: str | None) -> bool:
    return bool(ticket_reference) and any(
        _same_uid(c["user_id"], user_id) and c["ticket_reference"] == ticket_reference and c["status"] == "granted"
        for c in CONSENTS.values())


def _allowed(v: dict, ticket_reference: str | None) -> bool:
    """Voushify's rule, applied on Voushify's side: content only comes back when staff may see it."""
    if v["type"] == "public":
        return bool(v["reported"])
    if v["type"] in ("network", "restricted"):
        return _consent_granted(v["voushee_id"], ticket_reference)
    return False


def _out(v: dict, ticket_reference: str | None) -> dict:
    ok = _allowed(v, ticket_reference)
    reports = list(v.get("reports") or [])
    if v["type"] == "public" and v["reported"] and not reports:
        reports = [{"reason": v.get("report_reason"), "reported_at": v.get("created_at"), "reporter": None}]
    return {"id": v["id"], "voushee_id": _public_id(v["voushee_id"]), "type": v["type"], "reported": v["reported"],
            "report_reason": v["report_reason"] if v["type"] == "public" else None,
            "reports": reports if v["type"] == "public" else [],
            "hidden": v["hidden"],
            "created_at": v["created_at"], "content_allowed": ok,
            "author_name": v["author_name"] if ok else None, "text": v["text"] if ok else None,
            "attachments": [{k: a[k] for k in ("id", "kind", "file_name", "content_type", "size_bytes")}
                            for a in v["attachments"]] if ok else []}


def _user(user_id: str) -> dict:
    """Accept the stored id, or the same id as an integer (1001 and \"u_1001\" are the same person)."""
    key = str(user_id).strip()
    user = USERS.get(key)
    if user is None and key.isdigit():
        user = USERS.get(f"u_{key}")
    if user is None:
        user = next((u for u in USERS.values() if str(u["id"]) == key), None)
    if not user:
        raise HTTPException(status_code=404, detail="No such user.")
    return user


def _counts(user_id) -> dict:
    mine = [v for v in VOUSHES.values() if _same_uid(v["voushee_id"], user_id)]
    counts = {t: sum(1 for v in mine if v["type"] == t) for t in ("public", "network", "restricted")}
    return {**counts, "total": len(mine)}


@app.get("/ops/v1/users", dependencies=[Depends(require_key)])
def list_users(email: str | None = Query(None, max_length=200), q: str | None = Query(None, max_length=200),
               page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    """Search customers. The ops API uses ?email=. `q` is still accepted.

    The mock matches email, name, handle and id so the staff search box keeps working against
    this stand-in. A real Voushify deployment may match the email field only.
    """
    needle = (email if email is not None else q or "").strip().lower()
    items = [u for u in USERS.values()
             if not needle or needle in _canon_uid(u["id"])
             or any(needle in str(u[k]).lower() for k in ("id", "name", "email", "handle"))]
    items.sort(key=lambda u: u["name"].lower())
    return _page([{**_public_user(u), "voush_counts": _counts(u["id"])} for u in items], page, page_size)


@app.get("/ops/v1/users/{user_id}", dependencies=[Depends(require_key)])
def get_user(user_id: str):
    user = _user(user_id)
    return {**_public_user(user), "voush_counts": _counts(user["id"])}


@app.get("/ops/v1/users/{user_id}/voushes", dependencies=[Depends(require_key)])
def user_voushes(user_id: str, ticket_reference: str = Query(..., min_length=1),
                 page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    owner = _user(user_id)
    return _page([_out(v, ticket_reference) for v in VOUSHES.values() if _same_uid(v["voushee_id"], owner["id"])],
                 page, page_size)


@app.get("/ops/v1/voushes/{voush_id}/attachments/{attachment_id}", dependencies=[Depends(require_key)])
def get_attachment(voush_id: str, attachment_id: str, ticket_reference: str | None = None):
    v = VOUSHES.get(voush_id)
    a = next((a for a in (v or {}).get("attachments", []) if a["id"] == attachment_id), None)
    if not v or not a:
        raise HTTPException(status_code=404, detail="No such attachment.")
    if not _allowed(v, ticket_reference):
        raise HTTPException(status_code=403, detail="Staff may not open this attachment.")
    return Response(ATTACHMENT_BYTES, media_type=a["content_type"],
                    headers={"Content-Disposition": f'attachment; filename="{a["file_name"]}"'})


@app.get("/ops/v1/reported-voushes", dependencies=[Depends(require_key)])
def reported(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    items = []
    for v in VOUSHES.values():
        if v["type"] == "public" and v["reported"] and not v.get("report_resolution"):
            u = USERS[v["voushee_id"]]
            items.append({**_out(v, None), "voushee_name": u["name"], "voushee_email": u["email"], "reported_at": v["created_at"]})
    return _page(items, page, page_size)


class ResolveBody(BaseModel):
    action: str  # remove | dismiss. remove takes the voush down. hide is not a live-API action.
    acting_staff_email: str
    note: str | None = None


@app.post("/ops/v1/reported-voushes/{voush_id}/resolve", dependencies=[Depends(require_key)])
def resolve_report(voush_id: str, body: ResolveBody, staff: str = Depends(acting_staff)):
    _same_staff(staff, body.acting_staff_email)
    v = VOUSHES.get(voush_id)
    if not v or v["type"] != "public" or not v["reported"]:
        raise HTTPException(status_code=404, detail="No such reported public voush.")
    if body.action not in ("remove", "dismiss"):
        raise HTTPException(status_code=422, detail="action must be remove or dismiss.")
    action = body.action
    v["hidden"] = action == "remove"
    v["report_resolution"] = {"action": action, "by": staff, "at": _now()}
    return {"id": voush_id, "action": action, "hidden": v["hidden"], "resolved_by": staff,
            "resolved_at": v["report_resolution"]["at"]}


class MergeBody(BaseModel):
    keep_user_id: UserId
    merge_user_id: UserId
    acting_staff_email: str
    reason: str


@app.post("/ops/v1/users/merge", dependencies=[Depends(require_key)])
def merge_users(body: MergeBody, staff: str = Depends(acting_staff)):
    """Fix tool: move everything from merge_user_id onto keep_user_id and close the merged account.
    (What the real Voushify should do: voushes move over; the merged account can no longer sign in.)"""
    _same_staff(staff, body.acting_staff_email)
    if _same_uid(body.keep_user_id, body.merge_user_id):
        raise HTTPException(status_code=422, detail="Pick two different accounts.")
    keep, gone = _user(body.keep_user_id), _user(body.merge_user_id)
    if keep["account_status"] == "merged" or gone["account_status"] == "merged":
        raise HTTPException(status_code=409, detail="One of these accounts was already merged into another.")
    moved = [v["id"] for v in VOUSHES.values() if _same_uid(v["voushee_id"], gone["id"])]
    for vid in moved:
        VOUSHES[vid]["voushee_id"] = keep["id"]
    gone.update(account_status="merged", merged_into=keep["id"], merged_by=staff, merged_at=_now())
    return {"kept": {**_public_user(keep), "voush_counts": _counts(keep["id"])},
            "merged": _public_user(gone), "moved_voush_ids": moved}


class StatusBody(BaseModel):
    account_status: str  # active | suspended
    acting_staff_email: str
    reason: str


@app.post("/ops/v1/users/{user_id}/status", dependencies=[Depends(require_key)])
def set_account_status(user_id: str, body: StatusBody, staff: str = Depends(acting_staff)):
    """Fix tool: suspend or reactivate an account."""
    _same_staff(staff, body.acting_staff_email)
    user = _user(user_id)
    if body.account_status not in ("active", "suspended"):
        raise HTTPException(status_code=422, detail="account_status must be active or suspended.")
    if user["account_status"] == "merged":
        raise HTTPException(status_code=409, detail="This account was merged into another and cannot be changed.")
    before = user["account_status"]
    user["account_status"] = body.account_status
    return {"user": {**_public_user(user), "voush_counts": _counts(user["id"])}, "before": before, "changed_by": staff}


class ActionBody(BaseModel):
    acting_staff_email: str
    reason: str
    plan: str | None = None
    new_email: str | None = None
    amount: float | None = None


def _open_user(user_id: str) -> dict:
    user = _user(user_id)
    if user["account_status"] == "merged":
        raise HTTPException(status_code=409, detail="This account was merged into another and cannot be changed.")
    return user


@app.post("/ops/v1/users/{user_id}/password-reset", dependencies=[Depends(require_key)])
def send_password_reset(user_id: str, body: ActionBody, staff: str = Depends(acting_staff)):
    """Fix tool: email the customer a new password reset link."""
    _same_staff(staff, body.acting_staff_email)
    user = _open_user(user_id)
    user["password_reset_sent_at"] = _now()
    return {"user": _public_user(user), "sent_to": user["email"], "sent_by": staff}


@app.post("/ops/v1/users/{user_id}/email", dependencies=[Depends(require_key)])
def change_email(user_id: str, body: ActionBody, staff: str = Depends(acting_staff)):
    """Fix tool: change the login email (the customer lost access to the old one)."""
    _same_staff(staff, body.acting_staff_email)
    user = _open_user(user_id)
    new = (body.new_email or "").strip().lower()
    if "@" not in new or "." not in new.split("@")[-1]:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if any(u["email"].lower() == new and not _same_uid(u["id"], user["id"]) for u in USERS.values()):
        raise HTTPException(status_code=409, detail="Another Voushify account already uses this email.")
    before = user["email"]
    user["email"] = new
    return {"user": _public_user(user), "before": before, "after": new, "changed_by": staff}


@app.post("/ops/v1/users/{user_id}/plan", dependencies=[Depends(require_key)])
def change_plan(user_id: str, body: ActionBody, staff: str = Depends(acting_staff)):
    """Fix tool: move the customer to another plan."""
    _same_staff(staff, body.acting_staff_email)
    user = _open_user(user_id)
    if body.plan not in PLANS:
        raise HTTPException(status_code=422, detail=f"plan must be one of {', '.join(PLANS)}.")
    before = user["plan"]
    user["plan"] = body.plan
    return {"user": _public_user(user), "before": before, "after": body.plan, "changed_by": staff}


@app.post("/ops/v1/users/{user_id}/verify", dependencies=[Depends(require_key)])
def verify_manually(user_id: str, body: ActionBody, staff: str = Depends(acting_staff)):
    """Fix tool: mark the account verified after staff checked the documents by hand."""
    _same_staff(staff, body.acting_staff_email)
    user = _open_user(user_id)
    if user.get("id_verified") or user.get("verified"):
        raise HTTPException(status_code=409, detail="This account is already verified.")
    user["id_verified"] = True
    user["verified"] = True
    return {"user": _public_user(user), "verified_by": staff}


@app.post("/ops/v1/users/{user_id}/refunds", status_code=201, dependencies=[Depends(require_key)])
def refund(user_id: str, body: ActionBody, staff: str = Depends(acting_staff)):
    """Fix tool: refund the customer (the mock only records it; no money moves)."""
    _same_staff(staff, body.acting_staff_email)
    user = _user(user_id)
    if body.amount is None or not 0 < body.amount <= 500:
        raise HTTPException(status_code=422, detail="Refund amount must be more than 0 and at most 500.")
    r = {"id": f"rf_{len(REFUNDS) + 1}", "user_id": _public_id(user["id"]), "amount": round(body.amount, 2),
         "currency": "USD", "reason": body.reason, "by": staff, "at": _now()}
    REFUNDS.append(r)
    return r


class ConsentBody(BaseModel):
    user_id: UserId
    ticket_reference: str
    acting_staff_email: str
    message: str | None = None


@app.post("/ops/v1/consent-requests", status_code=201, dependencies=[Depends(require_key)])
def create_consent(body: ConsentBody, staff: str = Depends(acting_staff)):
    _same_staff(staff, body.acting_staff_email)
    user = _user(body.user_id)
    cid = "c_" + uuid.uuid4().hex[:12]
    CONSENTS[cid] = {"id": cid, "user_id": user["id"], "ticket_reference": body.ticket_reference,
                     "status": "pending", "requested_by": staff, "created_at": _now(), "answered_at": None,
                     "consent_url": f"https://app.voushify.example/consent/{cid}"}
    return _public_consent(CONSENTS[cid])


@app.get("/ops/v1/consent-requests/{consent_id}", dependencies=[Depends(require_key)])
def get_consent(consent_id: str):
    c = CONSENTS.get(consent_id)
    if not c:
        raise HTTPException(status_code=404, detail="No such consent request.")
    return _public_consent(c)


class CloseConsentBody(BaseModel):
    acting_staff_email: str


@app.post("/ops/v1/consent-requests/{consent_id}/close", dependencies=[Depends(require_key)])
def close_consent(consent_id: str, body: CloseConsentBody, staff: str = Depends(acting_staff)):
    """Stop asking the customer. Used when the ticket that needed consent is resolved."""
    _same_staff(staff, body.acting_staff_email)
    c = CONSENTS.get(consent_id)
    if not c:
        raise HTTPException(status_code=404, detail="No such consent request.")
    if c["status"] == "pending":
        c.update(status="closed", answered_at=_now(), closed_by=staff)
    return _public_consent(c)


@app.get("/ops/v1/metrics/users", dependencies=[Depends(require_key)])
def metrics_users(date_from: _date, date_to: _date):
    """Company figures for the admin Home report (made-up, see mock_voushify/metrics.py)."""
    from mock_voushify.metrics import user_metrics

    if date_to < date_from or (date_to - date_from).days > 400:
        raise HTTPException(status_code=422, detail="date_to must be on or after date_from, at most 400 days apart.")
    return user_metrics(date_from, date_to)


class VerifyBody(BaseModel):
    token: str


@app.post("/ops/v1/handoff/verify", dependencies=[Depends(require_key)])
def verify_handoff(body: VerifyBody):
    h = HANDOFFS.pop(body.token, None)  # single use
    if not h or h["expires"] < time.time():
        raise HTTPException(status_code=401, detail="This sign-in link has expired. Please open Support from Voushify again.")
    u = _user(h["user_id"])
    return {"user_id": _public_id(u["id"]), "email": u["email"], "name": u["name"]}


# ---- mock-only helpers: the customer's side of Voushify -------------------------------------

def _issue_handoff(user_id: str) -> str:
    _user(user_id)
    token = secrets.token_urlsafe(24)
    HANDOFFS[token] = {"user_id": user_id, "expires": time.time() + HANDOFF_TTL_SECONDS}
    return token


@app.post("/ops/v1/_mock/handoff-token")
def mock_handoff_token(user_id: str):
    return {"token": _issue_handoff(user_id), "expires_in": HANDOFF_TTL_SECONDS}


class AnswerBody(BaseModel):
    status: str  # granted | declined | expired


@app.post("/ops/v1/_mock/consent-requests/{consent_id}/answer")
def mock_answer(consent_id: str, body: AnswerBody):
    c = CONSENTS.get(consent_id)
    if not c:
        raise HTTPException(status_code=404, detail="No such consent request.")
    if body.status not in ("granted", "declined", "expired"):
        raise HTTPException(status_code=422, detail="status must be granted, declined or expired.")
    c.update(status=body.status, answered_at=_now())
    return c


@app.get("/mock/login", response_class=HTMLResponse)
def mock_login_page():
    """Pretend Voushify: pick a customer, get sent to the support pages with a handoff token.
    Links are relative, so this works on its own (:8100/mock/login) and inside the backend
    (/mock-voushify/mock/login, see main.py)."""
    links = "".join(f'<li><a href="login/{u["id"]}">{u["name"]} ({u["email"]}, {u["plan"]})</a></li>' for u in USERS.values())
    consents = "".join(
        f'<li>{c["id"]} {c["ticket_reference"]} {c["user_id"]}: <b>{c["status"]}</b> '
        f'<form style="display:inline" method="post" action="consent/{c["id"]}/granted"><button>Grant</button></form> '
        f'<form style="display:inline" method="post" action="consent/{c["id"]}/declined"><button>Decline</button></form></li>'
        for c in CONSENTS.values())
    return ("<!doctype html><meta name=viewport content='width=device-width'><title>MOCK Voushify</title>"
            "<body style='font-family:system-ui;max-width:720px;margin:2rem auto;padding:0 1rem'>"
            f"<h1>MOCK Voushify (test data only)</h1><h2>Sign in as a customer and open Support</h2><ul>{links}</ul>"
            f"<h2>Consent requests (answer as the customer)</h2><ul>{consents or '<li>none</li>'}</ul></body>")


@app.get("/mock/login/{user_id}")
def mock_login(user_id: str):
    target = os.getenv("SUPPORT_APP_URL", "http://localhost:5173").rstrip("/")
    return RedirectResponse(f"{target}/support/handoff?{urlencode({'token': _issue_handoff(user_id)})}")


@app.post("/mock/consent/{consent_id}/{status}")
def mock_consent_form(consent_id: str, status: str, request: Request):
    mock_answer(consent_id, AnswerBody(status=status))
    return RedirectResponse(request.scope.get("root_path", "") + "/mock/login", status_code=303)

"""Customers for staff: list, search and detail, always read live from the Voushify ops API.

We never store customer records. The only local data used here is our own tickets for that customer.
Voush text is not shown on this page: Voushify only releases it within a ticket's context
(see routes/voushes.py), so the detail shows voush counts and links to the customer's tickets.
"""
from fastapi import APIRouter, Depends, Query

from database import transaction
from deps import Staff, require
from routes.voushes import voushify_http_error
from normalize import as_id, user_id_forms
from tickets import TICKET_SQL, ticket_out
from voushify_client import VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/staff", tags=["Customers"])


@router.get("/customers")
def list_customers(q: str | None = Query(None, max_length=200), page: int = Query(1, ge=1),
                   page_size: int = Query(20, ge=1, le=100), _: Staff = Depends(require("viewTickets")),
                   client: VoushifyClient = Depends(get_voushify)):
    try:
        data = client.list_users(q, page, page_size)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    # Live user ids are integers. Older rows may still say u_1001. Compare every form.
    forms: list[str] = []
    seen: set[str] = set()
    for u in data["items"]:
        if u.get("id") is not None:
            u["id"] = as_id(u.get("id"))
        for form in user_id_forms(u.get("id")):
            if form not in seen:
                seen.add(form)
                forms.append(form)
    counts: dict[str, dict] = {}
    if forms:
        with transaction() as conn:
            for r in conn.execute(
                    "SELECT customer_user_id AS uid, count(*) AS total, "
                    "count(*) FILTER (WHERE status <> 'resolved') AS open "
                    "FROM tickets WHERE customer_user_id = ANY(%s) GROUP BY customer_user_id", (forms,)):
                bucket = counts.setdefault(as_id(r["uid"]), {"total": 0, "open": 0})
                bucket["total"] += r["total"]
                bucket["open"] += r["open"]
    for u in data["items"]:
        u["ticket_counts"] = counts.get(u.get("id"), {"total": 0, "open": 0})
    return data


@router.get("/customers/{user_id}")
def customer_detail(user_id: str, _: Staff = Depends(require("viewTickets")),
                    client: VoushifyClient = Depends(get_voushify)):
    user_id = as_id(user_id)
    try:
        profile = client.get_user(user_id)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    if isinstance(profile, dict) and profile.get("id") is not None:
        profile["id"] = as_id(profile["id"])
        user_id = profile["id"] or user_id
    with transaction() as conn:
        rows = conn.execute(TICKET_SQL + " WHERE t.customer_user_id = ANY(%s) ORDER BY t.updated_at DESC, t.id DESC LIMIT 200",
                            (user_id_forms(user_id),)).fetchall()
    return {"profile": profile, "tickets": [ticket_out(r, for_staff=True) for r in rows]}

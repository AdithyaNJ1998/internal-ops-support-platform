"""Customer ticket routes (C2 to C8). A customer only ever sees their own tickets.

Staff accounts get 403 here. The plan comes from the signed-in user, never from the client.
"""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from auth import CurrentUser, current_customer
from database import transaction
from permissions import PLAN_RANK
from routes.ticket_categories import plan_allows
from tickets_core import (
    ISSUE_TYPES,
    build_timelines,
    fetch_ticket,
    list_attachments,
    record_activity,
    ticket_dict,
    TICKET_SELECT,
)
from workflow import REOPEN_WINDOW, STATUS_LABELS, can_reopen, is_open, reopen_deadline

router = APIRouter(prefix="/api/tickets", tags=["Customer Tickets"])


def _clean(value: str, message: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(message)
    return stripped


class TicketCreate(BaseModel):
    category: str | None = Field(default=None, max_length=100)
    category_id: int | None = Field(default=None, gt=0)
    issue_type: str | None = Field(default=None, max_length=40)
    subject: str = Field(max_length=255)
    description: str = Field(max_length=10000)
    related_endorsement: str | None = Field(default=None, max_length=500)
    endorsement_access_granted: bool = False
    customer_impact: Literal["low", "medium", "high"] | None = None

    @field_validator("subject")
    @classmethod
    def subject_ok(cls, v: str) -> str:
        return _clean(v, "Add a short subject.")

    @field_validator("description")
    @classmethod
    def description_ok(cls, v: str) -> str:
        return _clean(v, "Describe the issue.")


class TicketReply(BaseModel):
    body: str = Field(max_length=10000)

    @field_validator("body")
    @classmethod
    def body_ok(cls, v: str) -> str:
        return _clean(v, "Message must not be blank.")


class Rating(BaseModel):
    rating: Literal["up", "down"]


class Reopen(BaseModel):
    reason: str = Field(max_length=5000)

    @field_validator("reason")
    @classmethod
    def reason_ok(cls, v: str) -> str:
        return _clean(v, "Tell us what is still not working.")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def customer_detail(conn, row: dict) -> dict:
    atts = list_attachments(conn, [row["numeric_id"]], customer_view=True)[row["numeric_id"]]
    timeline = build_timelines(conn, [row], customer_view=True)[row["numeric_id"]]
    out = ticket_dict(row, atts)
    deadline = reopen_deadline(row["resolved_at"]) if row["resolved_at"] else None
    out["messages"] = timeline
    out["reopen_deadline"] = deadline
    out["can_reopen"] = can_reopen(row["status"], row["resolved_at"], now_utc())
    return out


@router.post("", status_code=201)
def create_ticket(body: TicketCreate, user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        # The plan is read from the database for the signed-in user, never from the request.
        plan = conn.execute("SELECT plan_tier::text AS plan FROM users WHERE id = %s", (user.id,)).fetchone()["plan"]
        if PLAN_RANK[plan] < PLAN_RANK["basic"]:
            raise HTTPException(status_code=403, detail="Support is a Pro feature.")
        if body.category_id:
            cat = conn.execute(
                "SELECT id, name, minimum_plan_tier::text AS tier, maximum_plan_tier::text AS max_tier, issue_types FROM ticket_categories WHERE id = %s AND is_active",
                (body.category_id,),
            ).fetchone()
        elif body.category:
            cat = conn.execute(
                "SELECT id, name, minimum_plan_tier::text AS tier, maximum_plan_tier::text AS max_tier, issue_types FROM ticket_categories "
                "WHERE (lower(name) = lower(%s) OR slug = lower(%s)) AND is_active",
                (body.category.strip(), body.category.strip()),
            ).fetchone()
        else:
            cat = None
        if not cat:
            raise HTTPException(status_code=422, detail="Choose a valid category.")
        if not plan_allows(plan, cat["tier"], cat["max_tier"]):
            raise HTTPException(status_code=403, detail=f'Your plan cannot raise "{cat["name"]}" tickets.')
        issue_types = cat["issue_types"] or []
        issue_type = None
        if issue_types:
            if body.issue_type not in issue_types or body.issue_type not in ISSUE_TYPES:
                raise HTTPException(status_code=422, detail="Choose a valid issue type.")
            issue_type = body.issue_type
        row = conn.execute(
            """
            INSERT INTO tickets (customer_id, category_id, subject, description, issue_type, related_endorsement,
                                 endorsement_access_granted, customer_impact)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, ticket_number
            """,
            (user.id, cat["id"], body.subject, body.description, issue_type,
             (body.related_endorsement or "").strip() or None, body.endorsement_access_granted, body.customer_impact),
        ).fetchone()
        conn.execute(
            "INSERT INTO ticket_messages (ticket_id, sender_id, body, is_internal) VALUES (%s, %s, %s, FALSE)",
            (row["id"], user.id, body.description),
        )
        record_activity(conn, row["id"], user.id, "ticket_created", new={"channel": "Help form"})
        return customer_detail(conn, fetch_ticket(conn, row["ticket_number"]))


@router.get("")
def list_my_tickets(
    status: str | None = Query(default=None),
    include_timeline: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(current_customer),
):
    if status is not None and status not in STATUS_LABELS:
        raise HTTPException(status_code=422, detail="Unknown status.")
    where = "WHERE t.customer_id = %s"
    params: list = [user.id]
    if status:
        where += " AND t.status = %s"
        params.append(status)
    with transaction() as conn:
        total = conn.execute(f"SELECT count(*) AS n FROM tickets t {where}", params).fetchone()["n"]
        rows = conn.execute(
            TICKET_SELECT + f" {where} ORDER BY t.created_at DESC, t.id DESC LIMIT %s OFFSET %s", params + [limit, offset]
        ).fetchall()
        ids = [r["numeric_id"] for r in rows]
        atts = list_attachments(conn, ids, customer_view=True)
        timelines = build_timelines(conn, rows, customer_view=True) if include_timeline else {}
        items = []
        for r in rows:
            item = ticket_dict(r, atts[r["numeric_id"]])
            if include_timeline:
                item["messages"] = timelines[r["numeric_id"]]
            item["can_reopen"] = can_reopen(r["status"], r["resolved_at"], now_utc())
            items.append(item)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/summary")
def my_ticket_summary(user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        r = conn.execute(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE status IN ('new','in_progress','waiting_on_customer')) AS open,
                   count(*) FILTER (WHERE status = 'resolved') AS resolved,
                   count(*) FILTER (WHERE status = 'closed') AS closed
            FROM tickets WHERE customer_id = %s
            """,
            (user.id,),
        ).fetchone()
    return dict(r)


@router.get("/{ref}")
def get_my_ticket(ref: str, user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        return customer_detail(conn, fetch_ticket(conn, ref, customer_id=user.id))


@router.get("/{ref}/messages")
def list_my_messages(ref: str, user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id)
        timeline = build_timelines(conn, [row], customer_view=True)[row["numeric_id"]]
    return {"items": [m for m in timeline if m["kind"] == "public"]}


@router.get("/{ref}/activity")
def list_my_activity(ref: str, user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id)
        timeline = build_timelines(conn, [row], customer_view=True)[row["numeric_id"]]
    return {"items": [m for m in timeline if m["kind"] == "event"]}


@router.post("/{ref}/messages", status_code=201)
def reply_to_ticket(ref: str, body: TicketReply, user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id, lock=True)
        if not is_open(row["status"]):
            raise HTTPException(status_code=409, detail="This ticket is finished. Submit a new request if you still need help.")
        conn.execute(
            "INSERT INTO ticket_messages (ticket_id, sender_id, body, is_internal) VALUES (%s, %s, %s, FALSE)",
            (row["numeric_id"], user.id, body.body),
        )
        if row["status"] == "waiting_on_customer":
            conn.execute("UPDATE tickets SET status = 'in_progress', updated_at = now() WHERE id = %s", (row["numeric_id"],))
            record_activity(
                conn, row["numeric_id"], user.id, "status_changed",
                old={"status": "waiting_on_customer"}, new={"status": "in_progress", "reason": "customer_reply"},
            )
        else:
            conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (row["numeric_id"],))
        return customer_detail(conn, fetch_ticket(conn, ref, customer_id=user.id))


@router.post("/{ref}/rating")
def rate_ticket(ref: str, body: Rating, user: CurrentUser = Depends(current_customer)):
    """Thumbs up or down on a finished ticket. Allowed once."""
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id, lock=True)
        if is_open(row["status"]):
            raise HTTPException(status_code=409, detail="This ticket is still open.")
        if row["rating"]:
            raise HTTPException(status_code=409, detail="You already rated this ticket.")
        conn.execute(
            "UPDATE tickets SET csat_rating = %s, csat_at = now(), updated_at = now() WHERE id = %s",
            (body.rating, row["numeric_id"]),
        )
        record_activity(conn, row["numeric_id"], user.id, "csat_rated", new={"rating": body.rating})
        return customer_detail(conn, fetch_ticket(conn, ref, customer_id=user.id))


@router.post("/{ref}/reopen")
def reopen_ticket(ref: str, body: Reopen, user: CurrentUser = Depends(current_customer)):
    """Back to In progress with the same owner, within 7 days of the ticket being resolved."""
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id, lock=True)
        if is_open(row["status"]):
            raise HTTPException(status_code=409, detail="This ticket is still open.")
        now = conn.execute("SELECT now() AS n").fetchone()["n"]
        if not can_reopen(row["status"], row["resolved_at"], now):
            raise HTTPException(
                status_code=409,
                detail=f"This ticket was resolved more than {REOPEN_WINDOW.days} days ago. Submit a new request instead.",
            )
        conn.execute(
            """
            UPDATE tickets SET status = 'in_progress', resolved_at = NULL, closed_at = NULL,
                   csat_rating = NULL, csat_at = NULL, reopen_count = reopen_count + 1, updated_at = now()
            WHERE id = %s
            """,
            (row["numeric_id"],),
        )
        conn.execute(
            "INSERT INTO ticket_messages (ticket_id, sender_id, body, is_internal) VALUES (%s, %s, %s, FALSE)",
            (row["numeric_id"], user.id, body.reason),
        )
        record_activity(conn, row["numeric_id"], user.id, "ticket_reopened", old={"status": row["status"]}, new={"status": "in_progress"})
        record_activity(conn, row["numeric_id"], user.id, "status_changed", old={"status": row["status"]}, new={"status": "in_progress"})
        return customer_detail(conn, fetch_ticket(conn, ref, customer_id=user.id))

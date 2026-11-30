"""Staff ticket APIs: queue and search, detail, status, ownership, replies and internal notes."""
import logging
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import mailer
from database import transaction
from deps import Staff, require
from config import report_tz_name, settings
from permissions import can_assign_to, owner_roles, permissions_for
from tickets import (MANUAL_STATUSES, STATUSES, TICKET_SQL, TOPICS, REFERENCE_RE, add_event, assignment_history, attachment_file,
                     attachments, escalation_block, get_ticket, load_ticket, set_status, ticket_out, timeline)
from voushify_client import VoushifyClient, VoushifyError, get_voushify

# Whole queue, not one page: highest ticket number first (VS-1042 before VS-1001).
TICKET_ORDER = " ORDER BY NULLIF(substring(t.reference from '[0-9]+$'), '')::bigint DESC NULLS LAST, t.id DESC"

router = APIRouter(prefix="/api/staff", tags=["Staff tickets"])
logger = logging.getLogger("voushify.tickets")


def latest_request_for(conn, ticket_id):
    from routes.approvals import latest_request_for as latest
    return latest(conn, ticket_id)


def access(staff: Staff, t: dict) -> dict:
    """What this staff member may do on this ticket (the dashboard shows the same).

    Every ticket is assigned automatically (Nov 3: "Take ownership" is gone). The owner works on it;
    staff who can assign (managers and up) can work on any ticket. Taking an unowned ticket by hand is
    only offered when automatic assignment is switched off (AUTO_ASSIGN=false)."""
    owns = t["owner_id"] == staff.id
    can_work = staff.can("reply") and (owns or staff.can("assign"))
    handles = staff.role in owner_roles()
    blocked = None if owns else escalation_block(t, staff.id, staff.permissions)
    can_take = handles and staff.can("reply") and t["owner_id"] is None and not blocked and not settings.auto_assign
    if can_work:
        mode, msg = "act", None
    elif blocked and handles:
        mode, msg = "view", "You " + blocked
    elif can_take:
        mode, msg = "take", "Take this ticket to reply or change the status."
    elif handles and staff.can("reply"):
        mode, msg = "view", (f"Assigned to {t.get('owner_name')}. Only the owner or a manager can work on it."
                             if t["owner_id"] else "Waiting to be assigned automatically.")
    else:
        mode, msg = "view", "Your role can view tickets but not work on them."
    resolved = t["status"] == "resolved"
    return {"mode": mode, "message": msg, "can_reply": can_work, "can_resolve": can_work and staff.can("resolve"),
            "can_assign": staff.can("assign") or staff.role == "admin",
            "can_take": can_take,
            "can_reopen": resolved and staff.can("reopenTickets"),
            "can_approve": staff.can("approveActions"), "can_request_consent": can_work}


def _require_act(staff: Staff, t: dict) -> None:
    if not access(staff, t)["can_reply"]:
        raise HTTPException(status_code=403, detail=access(staff, t)["message"] or "Your role cannot do this.")


@router.get("/tickets")
def list_tickets(
    staff: Staff = Depends(require("viewTickets")),
    status: str | None = Query(None, description="open, in_progress, waiting_on_user, resolved; comma separated"),
    reference: str | None = None,
    customer: str | None = Query(None, description="matches customer name, email or Voushify user id"),
    date_from: date | None = None,
    date_to: date | None = None,
    range: str | None = Query(
    None,
    pattern="^(today|week|month|quarter|year)$"
    ),
    owner: str | None = Query(None, description="a staff id, 'me' or 'none'"),
    topic: str | None = Query(None, description="category key(s), comma separated"),
    group: str | None = Query(None, description="category group, e.g. 'Payment and billing'"),
    source: str | None = Query(None, description="customer or reported_voush"),
    escalated: bool | None = Query(None, description="true: only tickets escalated after 3 reopens"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    where, params = [], []

    if not staff.can_view_resolved():
        where.append("t.status <> 'resolved'")

    status_index = None

    if status:
        status_index = len(where)
        wanted = [s.strip() for s in status.split(",") if s.strip()]
        if any(s not in STATUSES for s in wanted):
            raise HTTPException(status_code=422, detail="Unknown status.")
        where.append("t.status = ANY(%s)")
        params.append(wanted)
    if reference:
        ref = reference.strip().upper()
        m = REFERENCE_RE.search(ref) or REFERENCE_RE.search("VS-" + ref)
        where.append("t.reference ILIKE %s")
        params.append(f"%{('VS-' + m.group(1)) if m else ref}%")
    if customer:
        where.append("(t.customer_name ILIKE %s OR t.customer_email ILIKE %s OR t.customer_user_id = %s)")
        params += [f"%{customer.strip()}%", f"%{customer.strip()}%", customer.strip()]
    tz = report_tz_name()
    # Date filters are whole days in REPORT_TIMEZONE, not the database session time zone.
    if date_from:
        where.append("(t.created_at AT TIME ZONE %s)::date >= %s")
        params.extend((tz, date_from))
    if date_to:
        where.append("(t.created_at AT TIME ZONE %s)::date <= %s")
        params.extend((tz, date_to))

    if range:
        where.append(
            "t.created_at >= (date_trunc(%s, now() AT TIME ZONE %s) AT TIME ZONE %s)"
        )
        params.extend((OVERVIEW_RANGES[range], tz, tz))

    if owner == "none":
        where.append("t.owner_id IS NULL")
    elif owner == "me":
        where.append("t.owner_id = %s")
        params.append(staff.id)
    elif owner:
        where.append("t.owner_id = %s")
        params.append(int(owner) if owner.isdigit() else -1)
    if topic:
        wanted = [k.strip() for k in topic.split(",") if k.strip()]
        if any(k not in TOPICS for k in wanted):
            raise HTTPException(status_code=422, detail="Unknown topic.")
        where.append("t.topic = ANY(%s)")
        params.append(wanted)
    if group:
        where.append("t.topic IN (SELECT key FROM ticket_categories WHERE group_label = %s)")
        params.append(group)
    if source:
        where.append("t.source = %s")
        params.append(source)
    if escalated is not None:
        where.append("t.escalated = %s")
        params.append(escalated)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    count_where = [
    condition for i, condition in enumerate(where)
    if i != status_index
    ]
    count_params = params[1:] if status else params
    count_clause = (" WHERE " + " AND ".join(count_where)) if count_where else ""
    reported_sync_error = None
    try:  # new reported voushes show up as tickets (at most once a minute)
        import reported_tickets
        reported_tickets.sync()
    except VoushifyError as exc:
        # The queue still loads. Callers must show this instead of an empty "Reported voushes" tab.
        reported_sync_error = exc.detail or "Could not sync reported voushes from Voushify."
    except Exception:  # noqa: BLE001 - the list must load even when Voushify is down
        logger.exception("Could not sync reported voushes")
        reported_sync_error = "Could not sync reported voushes from Voushify."
    with transaction() as conn:
        total = conn.execute(
            "SELECT count(*) AS n FROM tickets t" + clause,
            params
        ).fetchone()["n"]

        rows = conn.execute(
            TICKET_SQL + clause + TICKET_ORDER + " LIMIT %s OFFSET %s",
            [*params, limit, offset]
        ).fetchall()

        counts = {
            r["status"]: r["n"]
            for r in conn.execute(
                "SELECT t.status, count(*) AS n FROM tickets t"
                + count_clause
                + " GROUP BY t.status",
                count_params
            )
        }
    return {"items": [ticket_out(r, for_staff=True) for r in rows], "total": total, "limit": limit, "offset": offset,
            "counts": {s: counts.get(s, 0) for s in STATUSES},
            "reported_sync_error": reported_sync_error}


@router.get("/tickets/{reference}")
def ticket_detail(reference: str, staff: Staff = Depends(require("viewTickets"))):
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference)["id"])
        consent = conn.execute("SELECT status, created_at, checked_at FROM consent_requests WHERE ticket_id = %s "
                               "ORDER BY created_at DESC LIMIT 1", (t["id"],)).fetchone()
        return {**ticket_out(t, for_staff=True), "timeline": timeline(conn, t["id"], include_internal=True),
                "attachments": attachments(conn, t["id"]), "access": access(staff, t),
                "assignment_history": assignment_history(conn, t["id"]),
                "approval": latest_request_for(conn, t["id"]),
                "consent": ({"status": consent["status"], "requested_at": consent["created_at"].isoformat()}
                            if consent else None)}


class StatusBody(BaseModel):
    status: str
    # Resolving needs a short note on what was done or decided (Nov 3: "the agent has to log it" and the
    # person who raised the ticket learns what happened). Customers get it as a reply and by email; on a
    # reported-voush ticket it is an internal note.
    note: str | None = Field(default=None, max_length=5000)


def _close_open_consents(conn, ticket: dict, staff: Staff, client: VoushifyClient) -> None:
    """Resolving a ticket ends consent requests that are still waiting for an answer."""
    rows = conn.execute(
        "UPDATE consent_requests SET status = 'closed', checked_at = now() "
        "WHERE ticket_id = %s AND status = 'pending' RETURNING voushify_consent_id",
        (ticket["id"],)).fetchall()
    if not rows:
        return
    add_event(conn, ticket["id"], "consent_closed", "pending", "closed", staff.id)
    for row in rows:
        try:
            client.close_consent_request(row["voushify_consent_id"], staff_email=staff.email)
        except VoushifyError:
            # The local request is already closed. A Voushify miss must not undo the resolve.
            pass


@router.post("/tickets/{reference}/status")
def change_status(reference: str, body: StatusBody, background: BackgroundTasks,
                  staff: Staff = Depends(require("reply", "resolve")),
                  client: VoushifyClient = Depends(get_voushify)):
    if body.status not in MANUAL_STATUSES:
        raise HTTPException(status_code=422, detail="Status must be open, in_progress, waiting_on_user or resolved. "
                                                    "Request sent, accepted, declined and completed are set by the approval flow.")
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference, lock=True)["id"])
        if t["status"] == "resolved" and body.status != "resolved" and not staff.can("reopenTickets"):
            raise HTTPException(status_code=403, detail="Only a manager can reopen a resolved ticket.")
        _require_act(staff, t)
        if body.status == "resolved" and not staff.can("resolve"):
            raise HTTPException(status_code=403, detail="Your role cannot resolve tickets.")
        note = (body.note or "").strip()
        resolving = body.status == "resolved" and t["status"] != "resolved"
        public = t.get("source") != "reported_voush"
        if resolving:
            if len(note) < 3:
                raise HTTPException(status_code=422, detail="Say what was done or decided before resolving "
                                                            "(the customer gets this).")
            conn.execute("INSERT INTO ticket_messages (ticket_id, author_type, staff_id, visibility, body) "
                         "VALUES (%s,'ops',%s,%s,%s)", (t["id"], staff.id, "public" if public else "internal",
                                                       note if public else f"Decision: {note}"))
        set_status(conn, t, body.status, staff.id)
        if resolving:
            _close_open_consents(conn, t, staff, client)
        out = ticket_out(load_ticket(conn, t["id"]), for_staff=True)
    if resolving and public and t["customer_email"]:
        background.add_task(mailer.send_ticket_resolved, t["customer_email"], t["customer_name"], t["reference"],
                            t["subject"], note)
    return out


class TopicBody(BaseModel):
    topic: str = Field(min_length=1, max_length=64)


@router.post("/tickets/{reference}/topic")
def change_topic(reference: str, body: TopicBody, staff: Staff = Depends(require("viewTickets"))):
    """Move a ticket to another category. The owner (or a manager) and anyone who can edit categories may do it."""
    import categories

    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference, lock=True)["id"])
        if not (access(staff, t)["can_reply"] or staff.can("manageCategories")):
            raise HTTPException(status_code=403, detail="Your role cannot change this ticket's category.")
        known = {c["key"]: c for c in categories.load_all(conn)}
        chosen = known.get(body.topic)
        if not chosen or not chosen["is_active"]:
            raise HTTPException(status_code=422, detail="Choose an active category.")
        if body.topic == t["topic"]:
            return ticket_out(t, for_staff=True)
        conn.execute("UPDATE tickets SET topic = %s, updated_at = now() WHERE id = %s", (body.topic, t["id"]))
        add_event(conn, t["id"], "topic_changed", t["topic"], body.topic, staff.id)
        return ticket_out(load_ticket(conn, t["id"]), for_staff=True)


class AssignBody(BaseModel):
    owner_id: int | None


def _assign(conn, t: dict, owner_id: int | None, actor: Staff) -> None:
    if owner_id == t["owner_id"]:
        return
    if owner_id is None:
        raise HTTPException(status_code=422,
                            detail="This ticket already has an owner and cannot be unassigned. Reassign it to someone else instead.")
    new_name = None
    if owner_id is not None:
        o = conn.execute("SELECT name, role FROM staff WHERE id=%s AND is_active", (owner_id,)).fetchone()
        if not o:
            raise HTTPException(
                status_code=422,
                detail="Tickets can only be assigned to active staff."
            )

        is_admin_self = owner_id == actor.id and actor.role == "admin"

        if o["role"] not in owner_roles() and not is_admin_self:
            raise HTTPException(
                status_code=422,
                detail="Tickets can only go to staff whose role gets tickets."
            )
        if not can_assign_to(actor.id, actor.role, owner_id, o["role"]):
            raise HTTPException(status_code=403,
                                detail=f"You can only assign tickets to yourself or to staff below your role; {o['name']} is not.")
        why = escalation_block(t, owner_id, permissions_for(o["role"]))
        if why:
            who = "You" if owner_id == actor.id else o["name"]
            raise HTTPException(status_code=422, detail=f"{who} {why}")
        new_name = o["name"]
    conn.execute("UPDATE tickets SET owner_id=%s, updated_at=now() WHERE id=%s", (owner_id, t["id"]))
    conn.execute("UPDATE staff SET last_assigned_at = now() WHERE id = %s", (owner_id,))
    add_event(conn, t["id"], "owner_changed", t.get("owner_name"), new_name, actor.id)
    if owner_id is not None and t["status"] == "open":
        set_status(conn, t, "in_progress", actor.id)


@router.post("/tickets/{reference}/assign")
def assign(reference: str, body: AssignBody, staff: Staff = Depends(require("viewTickets"))):
    if not staff.can("assign"):
        if staff.role != "admin" or body.owner_id != staff.id:
            raise HTTPException(
                status_code=403,
                detail="Your role cannot perform this assignment."
            )
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference, lock=True)["id"])
        _assign(conn, t, body.owner_id, staff)
        return ticket_out(load_ticket(conn, t["id"]), for_staff=True)


@router.post("/tickets/{reference}/take")
def take(reference: str, staff: Staff = Depends(require("reply"))):
    """Only used when AUTO_ASSIGN=false (automatic assignment off). With it on, tickets are never taken by hand."""
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference, lock=True)["id"])
        if staff.role not in owner_roles():
            raise HTTPException(status_code=403, detail="Your role does not get tickets.")
        if t["owner_id"] not in (None, staff.id) and not staff.can("assign"):
            raise HTTPException(status_code=409, detail=f"{t['owner_name']} already owns this ticket.")
        _assign(conn, t, staff.id, staff)
        return ticket_out(load_ticket(conn, t["id"]), for_staff=True)


class MessageBody(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    internal: bool = False


@router.post("/tickets/{reference}/messages", status_code=201)
def post_message(reference: str, body: MessageBody, background: BackgroundTasks,
                 staff: Staff = Depends(require("reply"))):
    with transaction() as conn:
        t = load_ticket(conn, get_ticket(conn, reference, lock=True)["id"])
        _require_act(staff, t)
        if not body.internal and t.get("source") == "reported_voush":
            raise HTTPException(status_code=422, detail="This ticket was made from a reported voush, so there is no "
                                                        "customer to reply to. Add an internal note instead.")
        text = body.body.strip()
        conn.execute("INSERT INTO ticket_messages (ticket_id, author_type, staff_id, visibility, body) "
                     "VALUES (%s,'ops',%s,%s,%s)", (t["id"], staff.id, "internal" if body.internal else "public", text))
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (t["id"],))
        if not body.internal and t["status"] == "open":
            set_status(conn, t, "in_progress", staff.id)
    if not body.internal:
        background.add_task(mailer.send_staff_reply, t["customer_email"], t["customer_name"], t["reference"],
                            t["subject"], text)
    with transaction() as conn:
        return {"timeline": timeline(conn, t["id"], include_internal=True)}


@router.get("/tickets/{reference}/attachments/{attachment_id}")
def staff_attachment(reference: str, attachment_id: int, _: Staff = Depends(require("viewTickets"))):
    with transaction() as conn:
        t = get_ticket(conn, reference)
        return attachment_file(conn, t["id"], attachment_id)


OVERVIEW_RANGES = {"today": "day", "week": "week", "month": "month", "quarter": "quarter", "year": "year"}


@router.get("/overview")
def overview(range: str = Query("month", pattern="^(today|week|month|quarter|year)$"),
             _: Staff = Depends(require("managerOverview", "viewHome"))):
    # Period figures count from the start of the selected period in REPORT_TIMEZONE (week starts Monday).
    # total_month / resolved_month keep their old names. period_total / period_resolved are the same numbers.
    unit = OVERVIEW_RANGES[range]
    tz = report_tz_name()
    with transaction() as conn:
        start = conn.execute("SELECT date_trunc(%s, now() AT TIME ZONE %s) AT TIME ZONE %s AS s",
                             (unit, tz, tz)).fetchone()["s"]
        by_status = {r["status"]: r["n"] for r in conn.execute("SELECT status, count(*) AS n FROM tickets GROUP BY status")}
        by_topic = {r["topic"]: r["n"] for r in conn.execute(
            "SELECT topic, count(*) AS n FROM tickets WHERE status <> 'resolved' GROUP BY topic")}
        owners = conn.execute(
            "SELECT s.id, s.name, s.role, count(t.id) FILTER (WHERE t.status <> 'resolved') AS open_count, "
            "count(t.id) FILTER (WHERE t.status = 'waiting_on_user') AS waiting_count "
            "FROM staff s LEFT JOIN tickets t ON t.owner_id = s.id WHERE s.is_active AND s.role = ANY(%s) "
            "GROUP BY s.id ORDER BY open_count DESC, s.name", (owner_roles(),)).fetchall()
        period_by_topic = {
            r["topic"]: r["n"]
            for r in conn.execute(
                "SELECT topic, count(*) AS n FROM tickets "
                "WHERE status <> 'resolved' AND created_at >= %s "
                "GROUP BY topic",
                (start,)
            )
        }
        owner_status = conn.execute(
            "SELECT t.owner_id, "
            "COALESCE(s.name, 'Unassigned') AS owner_name, "
            "t.status, count(*) AS n "
            "FROM tickets t "
            "LEFT JOIN staff s ON s.id = t.owner_id "
            "WHERE t.created_at >= %s "
            "GROUP BY t.owner_id, s.name, t.status "
            "ORDER BY t.owner_id NULLS LAST, t.status",
            (start,)
        ).fetchall()
        misc = conn.execute(
            "SELECT count(*) FILTER (WHERE owner_id IS NULL AND status <> 'resolved') AS unassigned, "
            "count(*) FILTER (WHERE reopen_count > 0) AS reopened, count(*) AS total, "
            "count(*) FILTER (WHERE created_at >= now() - interval '7 days') AS created_7d, "
            "count(*) FILTER (WHERE resolved_at >= now() - interval '7 days') AS resolved_7d, "
            "round(avg(extract(epoch FROM resolved_at - created_at) / 3600) FILTER (WHERE resolved_at IS NOT NULL)::numeric, 1) "
            "AS avg_resolve_hours FROM tickets").fetchone()
        month = conn.execute(
            "SELECT count(*) FILTER (WHERE created_at >= %(start)s) AS total_month, "
            "count(*) FILTER (WHERE status <> 'resolved') AS open, "
            "count(*) FILTER (WHERE status = 'waiting_on_user') AS waiting, "
            "count(*) FILTER (WHERE status = 'resolved' AND resolved_at >= %(start)s) AS resolved_month, "
            "count(*) FILTER (WHERE resolved_at IS NOT NULL OR reopen_count > 0) AS ever_resolved FROM tickets", {"start": start}).fetchone()
        period_metrics = conn.execute(
            "SELECT "
            "count(*) FILTER (WHERE status <> 'resolved') AS unresolved, "
            "count(*) FILTER (WHERE status = 'resolved') AS resolved, "
            "count(*) FILTER (WHERE status = 'in_progress') AS in_progress, "
            "count(*) FILTER (WHERE status = 'waiting_on_user') AS waiting, "
            "count(*) FILTER (WHERE reopen_count > 0) AS reopened, "
            "count(*) FILTER (WHERE resolved_at IS NOT NULL OR reopen_count > 0) AS ever_resolved, "
            "round(avg(extract(epoch FROM resolved_at - created_at) / 3600) "
            "FILTER (WHERE status = 'resolved' AND resolved_at IS NOT NULL)::numeric, 1) "
            "AS avg_resolve_hours "
            "FROM tickets WHERE created_at >= %s",
            (start,)
        ).fetchone()
        oldest = conn.execute(
            "SELECT reference, topic, created_at FROM tickets WHERE status <> 'resolved' ORDER BY created_at LIMIT 1").fetchone()
        # Needs attention: unassigned for a day or more, waiting on the customer for two days or more,
        # or open for three days or more. Oldest first.
        attention = conn.execute(
            "SELECT t.reference, t.subject, t.topic, t.status, t.owner_id, s.name AS owner_name, t.created_at, t.updated_at, "
            "CASE WHEN t.owner_id IS NULL AND t.created_at <= now() - interval '24 hours' THEN 'unassigned' "
            "     WHEN t.status = 'waiting_on_user' AND t.updated_at <= now() - interval '48 hours' THEN 'waiting' "
            "     ELSE 'old' END AS reason "
            "FROM tickets t LEFT JOIN staff s ON s.id = t.owner_id WHERE t.status <> 'resolved' AND ("
            "(t.owner_id IS NULL AND t.created_at <= now() - interval '24 hours') OR "
            "(t.status = 'waiting_on_user' AND t.updated_at <= now() - interval '48 hours') OR "
            "t.created_at <= now() - interval '72 hours') ORDER BY t.created_at LIMIT 10").fetchall()
        # Resolved by: who last moved each currently resolved ticket to Resolved (the owner if no staff did).
        resolved_by = conn.execute(
            "WITH r AS (SELECT t.id, t.created_at, t.resolved_at, COALESCE((SELECT e.staff_id FROM ticket_events e "
            "  WHERE e.ticket_id = t.id AND e.kind = 'status_changed' AND e.new_value = 'resolved' AND e.staff_id IS NOT NULL "
            "  ORDER BY e.created_at DESC, e.id DESC LIMIT 1), t.owner_id) AS staff_id "
            "  FROM tickets t WHERE t.status = 'resolved' AND t.resolved_at IS NOT NULL) "
            "SELECT s.id, s.name, s.role, count(*) AS resolved_all, "
            "count(*) FILTER (WHERE r.resolved_at >= %s) AS resolved_month, "
            "round(avg(extract(epoch FROM r.resolved_at - r.created_at) / 3600)::numeric, 1) AS avg_resolve_hours "
            "FROM r JOIN staff s ON s.id = r.staff_id GROUP BY s.id ORDER BY resolved_all DESC, resolved_month DESC, s.name", (start,)).fetchall()
    for r in resolved_by:
        r["avg_resolve_hours"] = float(r["avg_resolve_hours"]) if r["avg_resolve_hours"] is not None else None
        r["period_resolved"] = r["resolved_month"]
    month = dict(month)
    month["period_total"] = month["total_month"]
    month["period_resolved"] = month["resolved_month"]
    return {"by_status": {s: by_status.get(s, 0) for s in STATUSES}, "by_topic": {k: by_topic.get(k, 0) for k in TOPICS},
            "owners": owners, "owner_status": owner_status, **{k: (float(v) if k == "avg_resolve_hours" and v is not None else v) for k, v in misc.items()},
            **month, "oldest_open": oldest, "needs_attention": attention, "resolved_by": resolved_by,
            "period_metrics": period_metrics,
            "period_by_topic": period_by_topic,
            "report_timezone": tz,
            "range": range, "range_start": start}

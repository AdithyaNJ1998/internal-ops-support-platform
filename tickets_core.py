"""Shared ticket reads and the activity log, used by the customer and the staff routes."""
import re
from datetime import datetime

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from workflow import PRIORITY_LABELS, STATUS_LABELS

REF_RE = re.compile(r"^OPS-\d{1,12}$")

TICKET_SELECT = """
SELECT t.id AS numeric_id, t.ticket_number AS id, t.customer_id, t.category_id, c.name AS category,
       t.issue_type, t.priority, t.subject, t.description, t.related_endorsement, t.channel, t.status,
       t.assigned_to AS owner_id, ou.display_name AS owner_name,
       t.created_at, t.updated_at, t.resolved_at, t.closed_at, t.resolution_summary,
       t.endorsement_access_granted, t.csat_rating AS rating, t.reopen_count,
       cu.display_name AS customer_name, cu.email AS customer_email,
       cu.plan_tier::text AS customer_plan, cu.plan_since AS customer_plan_since,
       cu.trust_score AS customer_trust_score, cu.endorsements_received, cu.endorsements_pending
FROM tickets t
JOIN ticket_categories c ON c.id = t.category_id
JOIN users cu ON cu.id = t.customer_id
LEFT JOIN users ou ON ou.id = t.assigned_to
"""

# Events a customer may see in their timeline. Everything else is staff only.
CUSTOMER_VISIBLE_ACTIONS = ("status_changed", "ticket_resolved", "ticket_closed", "ticket_reopened")

ISSUE_TYPES = ("Change", "Update", "Technical issue")


def not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Ticket not found.")


def fetch_ticket(conn, ref: str, *, customer_id: int | None = None, lock: bool = False) -> dict:
    """One ticket by its reference (OPS-1042). A customer id limits the lookup to their own."""
    if not REF_RE.match(ref or ""):
        raise not_found()
    sql = TICKET_SELECT + " WHERE t.ticket_number = %s"
    params: list = [ref]
    if customer_id is not None:
        sql += " AND t.customer_id = %s"
        params.append(customer_id)
    if lock:
        sql += " FOR UPDATE OF t"
    row = conn.execute(sql, params).fetchone()
    if not row:
        raise not_found()
    return row


def record_activity(conn, ticket_id: int, actor_id: int | None, action: str, old: dict | None = None, new: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO ticket_activity (ticket_id, actor_id, action, old_value, new_value) VALUES (%s, %s, %s, %s, %s)",
        (ticket_id, actor_id, action, Jsonb(old) if old is not None else None, Jsonb(new) if new is not None else None),
    )


def render_event(action: str, old: dict | None, new: dict | None, ref: str, actor_name: str | None, actor_is_staff: bool) -> str:
    old = old or {}
    new = new or {}
    if action == "ticket_created":
        return f"Ticket {ref} created from {new.get('channel', 'Help form')}."
    if action == "ticket_assigned":
        owner = new.get("owner_name", "someone")
        if new.get("plain"):
            return f"Assigned to {owner}."
        if new.get("by_self"):
            verb = f"Reassigned from {old['owner_name']} to" if old.get("owner_name") else "Assigned to"
            return f"{verb} {owner} (took ownership)."
        verb = f"Reassigned from {old['owner_name']} to" if old.get("owner_name") else "Assigned to"
        return f"{verb} {owner} by {actor_name or 'a manager'}."
    if action == "status_changed":
        label = STATUS_LABELS.get(new.get("status", ""), "updated")
        if new.get("reason") == "customer_reply":
            return f"Customer replied. Status changed to {label}."
        return f"Status changed to {label}."
    if action == "priority_changed":
        return f"Priority changed to {PRIORITY_LABELS.get(new.get('priority', ''), 'updated')}."
    if action == "ticket_resolved":
        return "Status changed to Resolved."
    if action == "ticket_closed":
        return "Status changed to Closed."
    if action == "ticket_reopened":
        return "Reopened by customer."
    if action == "csat_rated":
        return f"Customer rated the resolution {'thumbs up' if new.get('rating') == 'up' else 'thumbs down'}."
    if action == "fix_tool_run":
        return f"Demo action logged: {new.get('tool_name', 'tool')}. Nothing was changed on any account."
    if action == "attachment_added":
        return f"Attachment added: {new.get('filename', 'file')}."
    if action == "ticket_merged":
        return f"Moved here from the account {new.get('from_email', 'a duplicate')} when two accounts were merged."
    return action.replace("_", " ").capitalize() + "."


def build_timelines(conn, tickets: list[dict], *, customer_view: bool) -> dict[int, list[dict]]:
    """Public messages, private notes and activity events merged in time order, per ticket.

    A customer view never includes private notes or events that are not meant for them.
    Takes many tickets so a list screen needs two queries, not two per ticket.
    """
    if not tickets:
        return {}
    ids = [t["numeric_id"] for t in tickets]
    refs = {t["numeric_id"]: t["id"] for t in tickets}
    msg_sql = (
        "SELECT m.id, m.ticket_id, m.body, m.is_internal, m.created_at, u.display_name AS author, u.is_staff "
        "FROM ticket_messages m JOIN users u ON u.id = m.sender_id WHERE m.ticket_id = ANY(%s)"
    )
    if customer_view:
        msg_sql += " AND NOT m.is_internal"
    items: dict[int, list[tuple[datetime, int, int, dict]]] = {i: [] for i in ids}
    for m in conn.execute(msg_sql, (ids,)).fetchall():
        items[m["ticket_id"]].append((
            m["created_at"], 0, m["id"],
            {
                "id": f"m{m['id']}",
                "kind": "internal" if m["is_internal"] else "public",
                "author_name": m["author"] or "Unknown",
                "author_role": "employee" if m["is_staff"] else "customer",
                "body": m["body"],
                "at": m["created_at"],
                "visible_to_customer": not m["is_internal"],
            },
        ))
    ev_sql = (
        "SELECT a.id, a.ticket_id, a.action, a.old_value, a.new_value, a.created_at, u.display_name AS actor, u.is_staff "
        "FROM ticket_activity a LEFT JOIN users u ON u.id = a.actor_id WHERE a.ticket_id = ANY(%s)"
    )
    params: list = [ids]
    if customer_view:
        ev_sql += " AND a.action = ANY(%s)"
        params.append(list(CUSTOMER_VISIBLE_ACTIONS))
    for a in conn.execute(ev_sql, params).fetchall():
        staff_actor = bool(a["is_staff"])
        items[a["ticket_id"]].append((
            a["created_at"], 1, a["id"],
            {
                "id": f"e{a['id']}",
                "kind": "event",
                "author_name": a["actor"] if staff_actor else "System",
                "author_role": "employee" if staff_actor else "system",
                "body": render_event(a["action"], a["old_value"], a["new_value"], refs[a["ticket_id"]], a["actor"], staff_actor),
                "at": a["created_at"],
                "visible_to_customer": a["action"] in CUSTOMER_VISIBLE_ACTIONS,
            },
        ))
    out: dict[int, list[dict]] = {}
    for tid, lst in items.items():
        lst.sort(key=lambda x: (x[0], x[1], x[2]))
        out[tid] = [i[3] for i in lst]
    return out


def build_timeline(conn, ticket: dict, *, customer_view: bool) -> list[dict]:
    return build_timelines(conn, [ticket], customer_view=customer_view)[ticket["numeric_id"]]


def list_attachments(conn, ticket_ids: list[int], *, customer_view: bool) -> dict[int, list[dict]]:
    sql = (
        "SELECT id, ticket_id, original_filename AS filename, mime_type, size_bytes, created_at, visible_to_customer "
        "FROM ticket_attachments WHERE ticket_id = ANY(%s)"
    )
    if customer_view:
        sql += " AND visible_to_customer"
    sql += " ORDER BY id"
    out: dict[int, list[dict]] = {i: [] for i in ticket_ids}
    if not ticket_ids:
        return out
    for a in conn.execute(sql, (ticket_ids,)).fetchall():
        out[a["ticket_id"]].append(a)
    return out


def ticket_dict(row: dict, attachments: list[dict] | None = None) -> dict:
    """The fields both the customer and the staff views share."""
    atts = attachments or []
    return {
        "id": row["id"],
        "customer_id": row["customer_id"],
        "category": row["category"],
        "category_id": row["category_id"],
        "issue_type": row["issue_type"] or "",
        "priority": row["priority"],
        "subject": row["subject"],
        "description": row["description"] or "",
        "related_endorsement": row["related_endorsement"] or "",
        "channel": row["channel"],
        "status": row["status"],
        "owner_id": row["owner_id"],
        "owner_name": row["owner_name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "resolved_at": row["resolved_at"],
        "closed_at": row["closed_at"],
        "endorsement_access_granted": row["endorsement_access_granted"],
        "rating": row["rating"],
        "reopen_count": row["reopen_count"],
        "attachments": [
            {"id": a["id"], "filename": a["filename"], "mime_type": a["mime_type"], "size_bytes": a["size_bytes"], "created_at": a["created_at"], "visible_to_customer": a["visible_to_customer"]}
            for a in atts
        ],
    }

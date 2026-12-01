"""Ticket rules shared by the staff, customer and inbound email routes."""
import logging
import re
import uuid
from pathlib import Path

import psycopg
from fastapi import HTTPException, UploadFile

from config import settings
from normalize import user_id_forms

logger = logging.getLogger("voushify.tickets")

from categories import TOPICS  # noqa: E402,F401  (key -> label, from the ticket_categories table)

# Only these topics may ever show voush content. Billing, account/login, verification and
# other (IT-type) tickets never show any voush text, consent or not. This stays in code on purpose:
# admins can add and rename categories, but cannot make a new one show voush content.
VOUSH_TOPICS = ("voush_requests", "sharing_reports")
STATUSES = {"open": "Open", "in_progress": "In progress", "waiting_on_user": "Waiting on user",
            "request_sent": "Request sent", "accepted": "Accepted", "declined": "Declined", "completed": "Completed",
            "resolved": "Resolved"}
# Staff pick these by hand. The other four come from the approval flow (routes/approvals.py):
# request_sent = a manager was asked to approve a sensitive action, accepted / declined = their answer,
# completed = the approved change was carried out. None of them is "resolved".
MANUAL_STATUSES = ("open", "in_progress", "waiting_on_user", "resolved")
APPROVAL_STATUSES = ("request_sent", "accepted", "declined", "completed")
# Where a ticket came from: a customer (web or email) or a reported voush (created automatically).
SOURCES = ("customer", "reported_voush")
REFERENCE_RE = re.compile(r"\bVS-(\d{3,})\b", re.IGNORECASE)

# A reopened ticket goes back to the queue for someone new; on this many reopens it is also escalated
# (only staff who can assign tickets, i.e. managers and up by default, may own it then).
ESCALATE_AT_REOPENS = 3

TICKET_SQL = """
SELECT t.*, s.name AS owner_name, s.email AS owner_email,
       ARRAY(SELECT p.staff_id FROM ticket_past_owners p WHERE p.ticket_id = t.id ORDER BY p.released_at) AS past_owner_ids,
       ARRAY(SELECT ps.name FROM ticket_past_owners p JOIN staff ps ON ps.id = p.staff_id
             WHERE p.ticket_id = t.id ORDER BY p.released_at) AS past_owner_names
FROM tickets t LEFT JOIN staff s ON s.id = t.owner_id
"""


def reopen_label(count: int) -> str | None:
    if count <= 0:
        return None
    return {1: "Reopened once", 2: "Reopened twice"}.get(count, "Reopened more than twice")


def _iso(v):
    return v.isoformat() if v is not None else None


def ticket_out(t: dict, *, for_staff: bool) -> dict:
    status = t["status"]
    if not for_staff and status in APPROVAL_STATUSES:
        status = "in_progress"  # customers just see that we are working on it
    out = {
        "id": t["id"], "reference": t["reference"], "topic": t["topic"], "topic_label": TOPICS.get(t["topic"], t["topic"]),
        "subject": t["subject"], "description": t["description"], "status": status,
        "status_label": STATUSES[status], "reopen_count": t["reopen_count"],
        "reopen_label": reopen_label(t["reopen_count"]), "created_at": _iso(t["created_at"]),
        "updated_at": _iso(t["updated_at"]), "resolved_at": _iso(t["resolved_at"]),
        "voush_topic": t["topic"] in VOUSH_TOPICS,
        "rating": {1: "up", -1: "down"}.get(t.get("rating")), "rating_comment": t.get("rating_comment"),
        "rated_at": _iso(t.get("rated_at")),
    }
    if for_staff:
        out.update(customer_user_id=t["customer_user_id"], customer_email=t["customer_email"],
                   customer_name=t["customer_name"], owner_id=t["owner_id"], owner_name=t.get("owner_name"),
                   escalated=bool(t.get("escalated")), escalated_at=_iso(t.get("escalated_at")),
                   previous_owners=list(t.get("past_owner_names") or []), source=t.get("source") or "customer")
    return out


def get_ticket(conn: psycopg.Connection, reference: str, *, customer_user_id: str | None = None,
               lock: bool = False) -> dict:
    sql = "SELECT * FROM tickets WHERE upper(reference) = upper(%s)"
    params: list = [reference]
    if customer_user_id is not None:  # customers never see the tickets made from reported voushes
        # 1001 and u_1001 are the same Voushify user (live API integer, older mock text).
        sql += " AND customer_user_id = ANY(%s) AND source = 'customer'"
        params.append(user_id_forms(customer_user_id))
    if lock:
        sql += " FOR UPDATE"
    row = conn.execute(sql, params).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return row


def load_ticket(conn: psycopg.Connection, ticket_id: int) -> dict:
    return conn.execute(TICKET_SQL + " WHERE t.id = %s", (ticket_id,)).fetchone()


def add_event(conn, ticket_id: int, kind: str, old=None, new=None, staff_id: int | None = None) -> None:
    conn.execute("INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value) VALUES (%s,%s,%s,%s,%s)",
                 (ticket_id, staff_id, kind, old, new))


def set_status(conn, ticket: dict, new: str, staff_id: int | None) -> None:
    """staff_id None means the customer (web or email) or the system did it."""
    old = ticket["status"]
    if new == old:
        return
    if old == "resolved":  # moving out of resolved is a reopen
        by_customer = staff_id is None
        if by_customer:
            new = "open"  # it goes back to the queue (see release_to_queue)
        conn.execute("UPDATE tickets SET status=%s, resolved_at=NULL, reopen_count=reopen_count+1, updated_at=now(), "
                     "rating=NULL, rating_comment=NULL, rated_at=NULL WHERE id=%s", (new, ticket["id"]))
        add_event(conn, ticket["id"], "reopened", old, new, staff_id)
        ticket["reopen_count"] = ticket.get("reopen_count", 0) + 1
        ticket["status"] = new
        if by_customer:
            release_to_queue(conn, ticket)
            auto_assign(conn, ticket)  # assigns a new owner while keeping the ticket open
        return
    else:
        conn.execute("UPDATE tickets SET status=%s, resolved_at=CASE WHEN %s='resolved' THEN now() ELSE NULL END, "
                     "updated_at=now() WHERE id=%s", (new, new, ticket["id"]))
        add_event(conn, ticket["id"], "status_changed", old, new, staff_id)
    ticket["status"] = new


def release_to_queue(conn, ticket: dict) -> None:
    """Reda's rule for a ticket the customer reopened: it must not go back to the same person, so the
    owner is removed and remembered (they cannot take it again), and on the ESCALATE_AT_REOPENS-th reopen
    it is escalated to a manager."""
    if ticket.get("owner_id"):
        name = conn.execute("SELECT name FROM staff WHERE id = %s", (ticket["owner_id"],)).fetchone()
        conn.execute("INSERT INTO ticket_past_owners (ticket_id, staff_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                     (ticket["id"], ticket["owner_id"]))
        conn.execute("UPDATE tickets SET owner_id = NULL WHERE id = %s", (ticket["id"],))
        add_event(conn, ticket["id"], "owner_changed", name["name"] if name else None, None, None)
        ticket["owner_id"] = None
    if ticket["reopen_count"] >= ESCALATE_AT_REOPENS and not ticket.get("escalated"):
        conn.execute("UPDATE tickets SET escalated = true, escalated_at = now() WHERE id = %s", (ticket["id"],))
        add_event(conn, ticket["id"], "escalated", None, f"Reopened {ticket['reopen_count']} times", None)
        ticket["escalated"] = True


def auto_assign(conn, ticket: dict) -> str | None:
    """Give an unowned ticket to someone automatically (when settings.auto_assign is on).

    Who: active staff whose role can take tickets but not assign them (agents, by default), or for an
    escalated ticket, staff whose role can assign (managers and up). Never someone who already had the
    ticket before it was reopened. Fewest open tickets first; on a tie, whoever got a ticket longest ago.
    If every agent already had it, a manager gets it. If nobody fits, it stays unassigned in the queue.
    Skills first (Nov 3 agent types): when the ticket's category has suggested fix tools, staff whose role
    can use one of them are picked before staff who can't (a billing ticket goes to a billing agent before
    an IT agent). Returns the new owner's name."""
    if not settings.auto_assign or ticket.get("owner_id"):
        return None
    import permissions

    matrix = permissions.load_matrix()
    can_take = [r for r in permissions.owner_roles() if r in matrix]
    if ticket.get("escalated"):
        roles = [r for r in can_take if "assign" in matrix[r]]
    else:
        roles = [r for r in can_take if "assign" not in matrix[r]] or can_take
    past = [r["staff_id"] for r in conn.execute("SELECT staff_id FROM ticket_past_owners WHERE ticket_id = %s",
                                                (ticket["id"],))]
    def first_free(role_list):
        return conn.execute(
            "SELECT s.id, s.name FROM staff s WHERE s.is_active AND s.role = ANY(%s) AND NOT (s.id = ANY(%s)) "
            "ORDER BY (SELECT count(*) FROM tickets t WHERE t.owner_id = s.id AND t.status <> 'resolved'), "
            "s.last_assigned_at NULLS FIRST, s.id LIMIT 1", (role_list, past)).fetchone()

    from routes.ticket_fix_tools import TOOLS

    needed = {t["permission"] for t in TOOLS if ticket.get("topic") in t["topics"]}
    skilled = [r for r in roles if needed & set(matrix[r])] if needed else []
    pick = first_free(skilled) if skilled else None
    if not pick:
        pick = first_free(roles)
    if not pick and not ticket.get("escalated"):
        pick = first_free(can_take)  # every agent already had it: hand it to a manager instead
    if not pick:
        return None
    conn.execute("UPDATE tickets SET owner_id = %s, updated_at = now() WHERE id = %s", (pick["id"], ticket["id"]))
    conn.execute("UPDATE staff SET last_assigned_at = now() WHERE id = %s", (pick["id"],))
    add_event(conn, ticket["id"], "owner_changed", None, pick["name"], None)
    ticket["owner_id"] = pick["id"]
    # Manual assignment moves an open ticket to In progress. Automatic assignment does the same,
    # so a ticket someone already has is not left sitting in Open.
    if ticket.get("status") == "open":
        set_status(conn, ticket, "in_progress", None)
    return pick["name"]


def auto_resolve_stale(conn) -> list[str]:
    """Reda: a ticket waiting on the customer for settings.auto_resolve_days with no reply is resolved
    by itself (a customer reply moves it back to in progress, so those never count). Returns references."""
    days = settings.auto_resolve_days
    if days <= 0:
        return []
    rows = conn.execute(
        "SELECT t.* FROM tickets t WHERE t.status = 'waiting_on_user' AND COALESCE("
        "(SELECT max(e.created_at) FROM ticket_events e WHERE e.ticket_id = t.id AND e.kind = 'status_changed' "
        "AND e.new_value = 'waiting_on_user'), t.updated_at) <= now() - make_interval(days => %s) "
        "ORDER BY t.id FOR UPDATE SKIP LOCKED", (days,)).fetchall()
    for t in rows:
        t = dict(t)
        set_status(conn, t, "resolved", None)
        add_event(conn, t["id"], "auto_resolved", None, f"No reply from the customer for {days} days", None)
        close_pending_consents(conn, t, staff_id=None, staff_email=acting_staff_email(conn, t))
    return [t["reference"] for t in rows]


def acting_staff_email(conn, ticket: dict) -> str:
    """Email to send as X-Acting-Staff-Email when the system, not a person, changes Voushify.

    Prefer the ticket owner. Otherwise a @staff-domain address, because the live API rejects
    anything else.
    """
    owner_id = ticket.get("owner_id")
    if owner_id:
        row = conn.execute("SELECT email FROM staff WHERE id = %s", (owner_id,)).fetchone()
        if row and str(row["email"]).lower().endswith("@" + settings.staff_email_domain):
            return row["email"]
    fallback = (settings.mail_from or "").strip()
    if fallback.lower().endswith("@" + settings.staff_email_domain):
        return fallback
    return f"ops@{settings.staff_email_domain}"


def close_pending_consents(conn, ticket: dict, *, staff_id: int | None, staff_email: str | None,
                           client=None) -> None:
    """Resolving a ticket ends consent requests that are still waiting, here and in Voushify.

    POST /consent-requests/{id}/close. A Voushify miss does not undo the resolve: the local
    request is already closed.
    """
    rows = conn.execute(
        "UPDATE consent_requests SET status = 'closed', checked_at = now() "
        "WHERE ticket_id = %s AND status = 'pending' RETURNING voushify_consent_id",
        (ticket["id"],)).fetchall()
    if not rows:
        return
    add_event(conn, ticket["id"], "consent_closed", "pending", "closed", staff_id)
    if not staff_email:
        return
    from voushify_client import VoushifyError, get_voushify

    client = client or get_voushify()
    for row in rows:
        try:
            client.close_consent_request(row["voushify_consent_id"], staff_email=staff_email)
        except VoushifyError:
            logger.warning("Could not close Voushify consent %s", row["voushify_consent_id"], exc_info=True)


def assign_waiting(conn) -> int:
    """Give every open ticket that has no owner to someone (oldest first), so nothing waits in an
    "unassigned" pile. Runs when the backend starts and whenever staff are added, changed or switched off.
    Returns how many tickets got an owner."""
    if not settings.auto_assign:
        return 0
    done = 0
    for t in conn.execute("SELECT * FROM tickets WHERE owner_id IS NULL AND status <> 'resolved' "
                          "ORDER BY created_at, id").fetchall():
        if auto_assign(conn, dict(t)):
            done += 1
    return done


def assignment_history(conn, ticket_id: int) -> list[dict]:
    """Everyone who owned this ticket, oldest first: who, from when, until when (None = has it now),
    and how they got it (auto, took it, or assigned by someone)."""
    rows = conn.execute(
        "SELECT e.old_value, e.new_value, e.created_at, s.name AS actor FROM ticket_events e "
        "LEFT JOIN staff s ON s.id = e.staff_id WHERE e.ticket_id = %s AND e.kind = 'owner_changed' "
        "ORDER BY e.created_at, e.id", (ticket_id,)).fetchall()
    out: list[dict] = []
    for r in rows:
        if out and out[-1]["until"] is None:
            out[-1]["until"] = _iso(r["created_at"])
            if not r["new_value"]:
                out[-1]["ended"] = "reopened"
        if r["new_value"]:
            how = "auto" if r["actor"] is None else "took it" if r["actor"] == r["new_value"] else f"assigned by {r['actor']}"
            out.append({"owner": r["new_value"], "since": _iso(r["created_at"]), "until": None, "how": how, "ended": None})
    for i, h in enumerate(out[:-1]):
        if h["ended"] is None:
            h["ended"] = "reassigned"
    return out


def escalation_block(t: dict, staff_id: int, role_perms: list[str]) -> str | None:
    """Why this staff member may not own this ticket (None when they may)."""
    if staff_id in (t.get("past_owner_ids") or []):
        return "already worked on this ticket before the customer reopened it. A reopened ticket goes to someone else."
    if t.get("escalated") and "assign" not in role_perms:
        return f"cannot own it: it was reopened {t['reopen_count']} times and is escalated to a manager."
    return None


def customer_message(conn, ticket: dict, body: str, via: str = "web") -> None:
    """A message from the customer (web or email). Reopens a resolved ticket and pulls a
    waiting ticket back to in progress."""
    conn.execute("INSERT INTO ticket_messages (ticket_id, author_type, visibility, via, body) VALUES (%s,'user','public',%s,%s)",
                 (ticket["id"], via, body))
    if ticket["status"] == "resolved":
        set_status(conn, ticket, "open", None)
    elif ticket["status"] == "waiting_on_user":
        set_status(conn, ticket, "in_progress", None)
    else:
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (ticket["id"],))


def timeline(conn, ticket_id: int, *, include_internal: bool) -> list[dict]:
    msgs = conn.execute(
        "SELECT m.id, m.author_type, m.visibility, m.via, m.body, m.created_at, s.name AS staff_name "
        "FROM ticket_messages m LEFT JOIN staff s ON s.id = m.staff_id WHERE m.ticket_id = %s "
        + ("" if include_internal else "AND m.visibility = 'public' ") + "ORDER BY m.created_at, m.id", (ticket_id,)).fetchall()
    items = []
    for m in msgs:
        author = ("Voushify Support" if not include_internal else (m["staff_name"] or "Staff")) \
            if m["author_type"] == "ops" else "You" if not include_internal else "Customer"
        items.append({"type": "message", "id": m["id"], "author_type": m["author_type"], "author": author,
                      "visibility": m["visibility"], "via": m["via"], "body": m["body"], "created_at": _iso(m["created_at"])})
    if include_internal:
        for e in conn.execute(
                "SELECT e.id, e.kind, e.old_value, e.new_value, e.created_at, s.name AS staff_name FROM ticket_events e "
                "LEFT JOIN staff s ON s.id = e.staff_id WHERE e.ticket_id = %s ORDER BY e.created_at, e.id", (ticket_id,)).fetchall():
            # Staff events name the person. Automatic ones say System. The customer says Customer.
            if e["staff_name"]:
                actor = e["staff_name"]
            elif e["kind"] in ("auto_resolved", "auto_created", "escalated", "owner_changed"):
                actor = "System"
            else:
                actor = "Customer"
            items.append({"type": "event", "id": e["id"], "kind": e["kind"], "old_value": e["old_value"],
                          "new_value": e["new_value"], "actor": actor,
                          "created_at": _iso(e["created_at"])})
        items.sort(key=lambda i: (i["created_at"], i["type"] != "event"))
    return items


# ---- images (private disk; served only through authenticated routes) ----------------------

IMAGE_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF87a": "image/gif",
               b"GIF89a": "image/gif"}


def _sniff(data: bytes) -> str | None:
    for magic, mime in IMAGE_TYPES.items():
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def upload_dir() -> Path:
    p = Path(settings.upload_dir).resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_images(conn, ticket_id: int, files: list[UploadFile]) -> None:
    files = [f for f in files if f is not None and (f.filename or "")]
    if not files:
        return
    existing = conn.execute("SELECT count(*) AS n FROM ticket_attachments WHERE ticket_id = %s", (ticket_id,)).fetchone()["n"]
    if existing + len(files) > settings.max_images_per_ticket:
        raise HTTPException(status_code=422, detail=f"A ticket can have at most {settings.max_images_per_ticket} images.")
    for f in files:
        data = f.file.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="Each image must be 5 MB or smaller.")
        mime = _sniff(data)
        if not mime:
            raise HTTPException(status_code=422, detail="Only PNG, JPEG, GIF or WebP images can be attached.")
        key = f"{uuid.uuid4().hex}.{mime.split('/')[1]}"
        (upload_dir() / key).write_bytes(data)
        name = Path(f.filename or "image").name[:200]
        conn.execute("INSERT INTO ticket_attachments (ticket_id, storage_key, filename, content_type, size_bytes) "
                     "VALUES (%s,%s,%s,%s,%s)", (ticket_id, key, name, mime, len(data)))


def attachments(conn, ticket_id: int) -> list[dict]:
    rows = conn.execute("SELECT id, filename, content_type, size_bytes, created_at FROM ticket_attachments "
                        "WHERE ticket_id = %s ORDER BY id", (ticket_id,)).fetchall()
    return [{**r, "created_at": _iso(r["created_at"])} for r in rows]


def attachment_file(conn, ticket_id: int, attachment_id: int):
    from fastapi.responses import FileResponse

    row = conn.execute("SELECT * FROM ticket_attachments WHERE id = %s AND ticket_id = %s", (attachment_id, ticket_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    path = upload_dir() / row["storage_key"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Attachment file is missing.")
    return FileResponse(path, media_type=row["content_type"], filename=row["filename"],
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

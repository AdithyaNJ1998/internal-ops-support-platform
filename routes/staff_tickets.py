"""Staff ticket routes (S1 to S10): the queue, one ticket, and every action on it.

The ownership rule lives in `act_on_ticket` and is used by every write route:
agents act only on tickets they own, managers on any open ticket, closed tickets are view only,
and after Resolved only Close is allowed. Every write adds a ticket_activity row in the same
transaction as the change.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from auth import CurrentUser, require_permission
from database import transaction
from tickets_core import (
    TICKET_SELECT,
    build_timelines,
    fetch_ticket,
    list_attachments,
    record_activity,
    ticket_dict,
)
from endorsements import endorsement_list, endorsement_summary
from workflow import (
    PRIORITIES,
    STAFF_SETTABLE_STATUSES,
    STATUS_LABELS,
    Access,
    compute_access,
    is_open,
)

router = APIRouter(prefix="/api/staff", tags=["Staff Tickets"])

FIX_TOOLS = {
    "resend-endorsement-link": "Resend endorsement link",
    "recalculate-score": "Recalculate Trust Score",
    "hide-endorsement": "Hide or remove a endorsement",
    "refund": "Issue a refund",
    "change-plan": "Change plan",
    "change-email": "Change login email",
    "merge-accounts": "Merge two accounts",
    "freeze-account": "Freeze account",
    "block-user": "Block user",
}
TABS = ("unassigned", "mine", "all", "resolved")


def _text(v: str, message: str) -> str:
    s = v.strip()
    if not s:
        raise ValueError(message)
    return s


class AssignBody(BaseModel):
    owner_id: int = Field(gt=0)


class StatusBody(BaseModel):
    status: str


class PriorityBody(BaseModel):
    priority: str


class MessageBody(BaseModel):
    body: str = Field(max_length=10000)
    kind: Literal["public", "internal"] = "public"

    @field_validator("body")
    @classmethod
    def ok(cls, v: str) -> str:
        return _text(v, "Message must not be blank.")


class ResolveBody(BaseModel):
    resolution: str = Field(max_length=10000)

    @field_validator("resolution")
    @classmethod
    def ok(cls, v: str) -> str:
        return _text(v, "Write what you changed before resolving.")


def forbidden(message: str = "Your role cannot do this.") -> HTTPException:
    return HTTPException(status_code=403, detail=message)


def access_for(user: CurrentUser, row: dict) -> Access:
    return compute_access(user.id, user.permissions, row, row["owner_name"])


def fix_tool_access(user: CurrentUser, row: dict) -> Access:
    access = access_for(user, row)
    if access.mode != "act":
        return access
    if not user.can("resolve"):
        return Access("view", "Your role cannot use fix tools.")
    if not is_open(row["status"]):
        return Access("view", "Fix tools can only be used on open tickets.")
    return access


def act_on_ticket(conn, ref: str, user: CurrentUser, permission: str, *, must_be_open: bool = True) -> dict:
    """Loads and locks the ticket, then enforces the ownership rule. Returns the row or raises."""
    row = fetch_ticket(conn, ref, lock=True)
    if not user.can(permission):
        raise forbidden()
    access = access_for(user, row)
    if access.mode != "act":
        raise forbidden(access.message)
    if must_be_open and not is_open(row["status"]):
        raise HTTPException(status_code=409, detail="This ticket is already finished.")
    return row


def customer_block(row: dict) -> dict:
    return {
        "id": row["customer_id"],
        "name": row["customer_name"],
        "email": row["customer_email"],
        "plan": row["customer_plan"],
        "plan_since": row["customer_plan_since"],
        "trust_score": row["customer_trust_score"],
        "endorsements": endorsement_summary(row["endorsements_received"], row["endorsements_pending"]),
    }


def staff_row(user: CurrentUser, row: dict, attachments: list[dict] | None = None) -> dict:
    out = ticket_dict(row, attachments)
    out["customer"] = customer_block(row)
    out["access"] = access_for(user, row).as_dict()
    return out


def staff_detail(conn, user: CurrentUser, row: dict) -> dict:
    tid = row["numeric_id"]
    out = staff_row(user, row, list_attachments(conn, [tid], customer_view=False)[tid])
    out["messages"] = build_timelines(conn, [row], customer_view=False)[tid]
    out["fix_tool_access"] = fix_tool_access(user, row).as_dict()
    out["resolution_summary"] = row["resolution_summary"]
    allowed = user.can("viewPrivateEndorsements") or row["endorsement_access_granted"]
    out["endorsements"] = endorsement_list(conn, row["customer_id"], allowed_private=allowed)
    counts = conn.execute(
        "SELECT count(*) FILTER (WHERE status IN ('new','in_progress','waiting_on_customer')) AS open, "
        "count(*) FILTER (WHERE status IN ('resolved','closed')) AS finished FROM tickets WHERE customer_id = %s",
        (row["customer_id"],),
    ).fetchone()
    out["customer_ticket_counts"] = {"open": counts["open"], "closed": counts["finished"]}
    return out


@router.get("/employees")
def assignable_employees(_: CurrentUser = Depends(require_permission("viewTickets"))):
    """Active Agents and Managers: who a ticket can be assigned to."""
    with transaction() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.display_name AS name, u.email, r.name AS role
            FROM users u
            JOIN internal_team_members tm ON tm.user_id = u.id AND tm.is_active
            JOIN internal_roles r ON r.id = tm.role_id AND r.is_active
            WHERE u.is_active AND u.is_staff AND r.name IN ('agent', 'manager')
            ORDER BY (r.name = 'manager'), u.display_name
            """
        ).fetchall()
    labels = {"agent": "Agent", "manager": "Manager"}
    return {"items": [{**r, "role_label": labels[r["role"]], "active": True} for r in rows]}


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("/tickets")
def queue(
    q: str | None = Query(default=None, max_length=200),
    status: str | None = None,
    priority: str | None = None,
    type: str | None = Query(default=None, max_length=100),
    owner: str | None = None,
    tab: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(require_permission("viewTickets")),
):
    if status and status not in STATUS_LABELS:
        raise HTTPException(status_code=422, detail="Unknown status.")
    if priority and priority not in PRIORITIES:
        raise HTTPException(status_code=422, detail="Unknown priority.")
    if tab and tab not in TABS:
        raise HTTPException(status_code=422, detail="Unknown tab.")
    conds: list[str] = []
    params: list = []
    if status:
        conds.append("t.status = %s")
        params.append(status)
    if priority:
        conds.append("t.priority = %s")
        params.append(priority)
    if type:
        conds.append("c.name = %s")
        params.append(type)
    if owner:
        if owner == "none":
            conds.append("t.assigned_to IS NULL")
        elif owner.isdigit():
            conds.append("t.assigned_to = %s")
            params.append(int(owner))
        else:
            raise HTTPException(status_code=422, detail="Owner must be a user id or none.")
    if q and q.strip():
        like = _like(q.strip())
        conds.append(
            "(t.ticket_number ILIKE %s OR t.subject ILIKE %s OR c.name ILIKE %s OR coalesce(t.issue_type, '') ILIKE %s "
            "OR coalesce(cu.display_name, '') ILIKE %s OR cu.email ILIKE %s)"
        )
        params += [like] * 6
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    open_sql = "t.status IN ('new','in_progress','waiting_on_customer')"
    tab_sql = {
        "unassigned": f"{open_sql} AND t.assigned_to IS NULL",
        "mine": f"{open_sql} AND t.assigned_to = %s",
        "all": open_sql,
        "resolved": "t.status IN ('resolved','closed')",
    }
    with transaction() as conn:
        # Tab counts follow the search and filters but not the tab, like the tab buttons do.
        base = (
            "FROM tickets t JOIN ticket_categories c ON c.id = t.category_id JOIN users cu ON cu.id = t.customer_id "
            f"{where}"
        )
        counts = conn.execute(
            f"""
            SELECT count(*) FILTER (WHERE {tab_sql['unassigned']}) AS unassigned,
                   count(*) FILTER (WHERE {tab_sql['mine']}) AS mine,
                   count(*) FILTER (WHERE {tab_sql['all']}) AS "all",
                   count(*) FILTER (WHERE {tab_sql['resolved']}) AS resolved,
                   count(*) AS total
            {base}
            """,
            [user.id] + params,
        ).fetchone()
        list_where = where
        list_params = list(params)
        if tab:
            list_where = (where + " AND " if where else "WHERE ") + tab_sql[tab]
            if tab == "mine":
                list_params.append(user.id)
        order = "t.created_at ASC, t.id ASC" if tab == "unassigned" else "t.created_at DESC, t.id DESC"
        rows = conn.execute(
            TICKET_SELECT + f" {list_where} ORDER BY {order} LIMIT %s OFFSET %s", list_params + [limit, offset]
        ).fetchall()
        total = counts["total"] if not tab else counts[tab]
        atts = list_attachments(conn, [r["numeric_id"] for r in rows], customer_view=False)
        items = [staff_row(user, r, atts[r["numeric_id"]]) for r in rows]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "counts": {k: counts[k] for k in ("unassigned", "mine", "all", "resolved")},
    }


@router.get("/tickets/{ref}")
def ticket_detail(ref: str, user: CurrentUser = Depends(require_permission("viewTickets"))):
    with transaction() as conn:
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/assign")
def assign(ref: str, body: AssignBody, user: CurrentUser = Depends(require_permission("viewTickets"))):
    """Take a ticket (agents, for themselves) or assign and reassign it (managers)."""
    with transaction() as conn:
        row = fetch_ticket(conn, ref, lock=True)
        if not user.can("assign") and not user.can("takeOwnership"):
            raise forbidden()
        if not is_open(row["status"]):
            raise HTTPException(status_code=409, detail="Finished tickets cannot be reassigned.")
        target = conn.execute(
            """
            SELECT u.id, u.display_name AS name FROM users u
            JOIN internal_team_members tm ON tm.user_id = u.id AND tm.is_active
            JOIN internal_roles r ON r.id = tm.role_id AND r.is_active
            WHERE u.id = %s AND u.is_active AND u.is_staff AND r.name IN ('agent', 'manager')
            """,
            (body.owner_id,),
        ).fetchone()
        if not target:
            raise HTTPException(status_code=422, detail="Unknown employee.")
        taking_own = user.can("takeOwnership") and body.owner_id == user.id
        if not user.can("assign"):
            if not taking_own:
                if row["owner_id"]:
                    raise forbidden(f"Owned by {row['owner_name']}")
                raise forbidden("You can only take ownership for yourself.")
            if row["owner_id"] is not None:
                # Someone got there first. The row lock above means exactly one request wins.
                raise HTTPException(status_code=409, detail=f"{row['owner_name']} already owns this ticket.")
        if row["owner_id"] == body.owner_id:
            return staff_detail(conn, user, row)
        updated = conn.execute(
            """
            UPDATE tickets
            SET assigned_to = %s, updated_at = now(),
                status = CASE WHEN status = 'new' THEN 'in_progress' ELSE status END
            WHERE id = %s AND assigned_to IS NOT DISTINCT FROM %s AND status IN ('new','in_progress','waiting_on_customer')
            """,
            (body.owner_id, row["numeric_id"], row["owner_id"]),
        )
        if updated.rowcount != 1:
            raise HTTPException(status_code=409, detail="This ticket just changed. Refresh and try again.")
        old = {"owner_id": row["owner_id"], "owner_name": row["owner_name"]} if row["owner_id"] else None
        record_activity(
            conn, row["numeric_id"], user.id, "ticket_assigned", old=old,
            new={"owner_id": body.owner_id, "owner_name": target["name"], "by_self": body.owner_id == user.id},
        )
        if row["status"] == "new":
            record_activity(conn, row["numeric_id"], user.id, "status_changed", old={"status": "new"}, new={"status": "in_progress"})
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/status")
def set_status(ref: str, body: StatusBody, user: CurrentUser = Depends(require_permission("viewTickets"))):
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "resolve")
        if body.status not in STAFF_SETTABLE_STATUSES:
            raise HTTPException(status_code=422, detail="Use Resolve or Close for that status.")
        if row["status"] != body.status:
            conn.execute("UPDATE tickets SET status = %s, updated_at = now() WHERE id = %s", (body.status, row["numeric_id"]))
            record_activity(conn, row["numeric_id"], user.id, "status_changed", old={"status": row["status"]}, new={"status": body.status})
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/priority")
def set_priority(ref: str, body: PriorityBody, user: CurrentUser = Depends(require_permission("viewTickets"))):
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "resolve")
        if body.priority not in PRIORITIES:
            raise HTTPException(status_code=422, detail="Priority must be low, medium, high or urgent.")
        if row["priority"] != body.priority:
            conn.execute("UPDATE tickets SET priority = %s, updated_at = now() WHERE id = %s", (body.priority, row["numeric_id"]))
            record_activity(conn, row["numeric_id"], user.id, "priority_changed", old={"priority": row["priority"]}, new={"priority": body.priority})
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/messages", status_code=201)
def add_message(ref: str, body: MessageBody, user: CurrentUser = Depends(require_permission("viewTickets"))):
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "reply")
        conn.execute(
            "INSERT INTO ticket_messages (ticket_id, sender_id, body, is_internal) VALUES (%s, %s, %s, %s)",
            (row["numeric_id"], user.id, body.body, body.kind == "internal"),
        )
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (row["numeric_id"],))
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/resolve")
def resolve(ref: str, body: ResolveBody, user: CurrentUser = Depends(require_permission("viewTickets"))):
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "resolve")
        conn.execute(
            "UPDATE tickets SET status = 'resolved', resolved_at = now(), resolution_summary = %s, updated_at = now() WHERE id = %s",
            (body.resolution, row["numeric_id"]),
        )
        conn.execute(
            "INSERT INTO ticket_messages (ticket_id, sender_id, body, is_internal) VALUES (%s, %s, %s, FALSE)",
            (row["numeric_id"], user.id, body.resolution),
        )
        record_activity(conn, row["numeric_id"], user.id, "ticket_resolved", old={"status": row["status"]}, new={"status": "resolved"})
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/close")
def close(ref: str, user: CurrentUser = Depends(require_permission("viewTickets"))):
    """Closing is a manual step. It is only allowed from Resolved, and nothing closes tickets by itself."""
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "resolve", must_be_open=False)
        if row["status"] != "resolved":
            raise HTTPException(status_code=409, detail="Only resolved tickets can be closed.")
        conn.execute("UPDATE tickets SET status = 'closed', closed_at = now(), updated_at = now() WHERE id = %s", (row["numeric_id"],))
        record_activity(conn, row["numeric_id"], user.id, "ticket_closed", old={"status": "resolved"}, new={"status": "closed"})
        return staff_detail(conn, user, fetch_ticket(conn, ref))


@router.post("/tickets/{ref}/fix-tools/{tool_id}")
def run_fix_tool(ref: str, tool_id: str, user: CurrentUser = Depends(require_permission("viewTickets"))):
    """Demo only: writes one activity row. Nothing is changed on any account."""
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "resolve")
        name = FIX_TOOLS.get(tool_id)
        if not name:
            raise HTTPException(status_code=404, detail="Unknown fix tool.")
        record_activity(conn, row["numeric_id"], user.id, "fix_tool_run", new={"tool_id": tool_id, "tool_name": name, "demo": True})
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (row["numeric_id"],))
        return staff_detail(conn, user, fetch_ticket(conn, ref))

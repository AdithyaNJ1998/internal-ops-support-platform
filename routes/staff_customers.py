"""Customers tab (X1), plan changes and account merging.

Staff see public endorsements always. Network and restricted endorsements stay hidden here unless the role
has viewPrivateEndorsements (the per-ticket consent rule applies on the ticket detail route).
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from audit import write_audit
from auth import CurrentUser, require_permission
from database import transaction
from permissions import PLAN_VALUES
from tickets_core import record_activity
from endorsements import endorsement_list, endorsement_summary

router = APIRouter(prefix="/api/staff/customers", tags=["Customers"])

PLAN_LABELS = {"free": "Free", "basic": "Basic", "pro": "Pro", "premium": "Premium"}

CUSTOMER_COLUMNS = """
u.id, u.display_name AS name, u.email, u.plan_tier::text AS plan, u.plan_since, u.trust_score,
u.endorsements_received, u.endorsements_pending, u.is_active, u.merged_into, u.subscription_status::text AS subscription_status
"""


class PlanBody(BaseModel):
    plan: str


class MergeBody(BaseModel):
    into_id: int = Field(gt=0)


def customer_dict(r: dict, open_tickets: int | None = None) -> dict:
    out = {
        "id": r["id"], "name": r["name"], "email": r["email"], "plan": r["plan"], "plan_since": r["plan_since"],
        "trust_score": r["trust_score"], "endorsements": endorsement_summary(r["endorsements_received"], r["endorsements_pending"]),
        "endorsements_received": r["endorsements_received"], "endorsements_pending": r["endorsements_pending"],
        "is_active": r["is_active"], "merged_into": r["merged_into"],
    }
    if open_tickets is not None:
        out["open_tickets"] = open_tickets
    return out


def get_customer(conn, customer_id: int, *, lock: bool = False) -> dict:
    row = conn.execute(
        f"SELECT {CUSTOMER_COLUMNS} FROM users u WHERE u.id = %s AND NOT u.is_staff" + (" FOR UPDATE OF u" if lock else ""),
        (customer_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return row


@router.get("")
def list_customers(
    q: str | None = Query(default=None, max_length=200),
    include_inactive: bool = False,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    _: CurrentUser = Depends(require_permission("viewCustomers")),
):
    where = "WHERE NOT u.is_staff"
    params: list = []
    if not include_inactive:
        where += " AND u.is_active"
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where += " AND (u.email ILIKE %s OR coalesce(u.display_name, '') ILIKE %s)"
        params += [like, like]
    with transaction() as conn:
        total = conn.execute(f"SELECT count(*) AS n FROM users u {where}", params).fetchone()["n"]
        rows = conn.execute(
            f"""
            SELECT {CUSTOMER_COLUMNS},
                   (SELECT count(*) FROM tickets t WHERE t.customer_id = u.id
                      AND t.status IN ('new','in_progress','waiting_on_customer')) AS open_tickets
            FROM users u {where} ORDER BY u.display_name, u.id LIMIT %s OFFSET %s
            """,
            params + [limit, offset],
        ).fetchall()
    return {"items": [customer_dict(r, r["open_tickets"]) for r in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/{customer_id}")
def customer_detail(customer_id: int, user: CurrentUser = Depends(require_permission("viewCustomers"))):
    with transaction() as conn:
        row = get_customer(conn, customer_id)
        endorsements = endorsement_list(conn, customer_id, allowed_private=user.can("viewPrivateEndorsements"))
        tickets = conn.execute(
            """
            SELECT t.ticket_number AS id, t.subject, t.status, t.created_at, c.name AS category
            FROM tickets t JOIN ticket_categories c ON c.id = t.category_id
            WHERE t.customer_id = %s ORDER BY t.created_at DESC, t.id DESC
            """,
            (customer_id,),
        ).fetchall()
    out = customer_dict(row)
    out["endorsement_list"] = endorsements
    out["tickets"] = tickets
    out["can_change_plan"] = user.can("changePlans")
    out["can_merge"] = user.can("mergeAccounts")
    return out


@router.post("/{customer_id}/plan")
def change_plan(customer_id: int, body: PlanBody, user: CurrentUser = Depends(require_permission("changePlans"))):
    """Upgrade or downgrade a customer. Records the change and the date the plan started."""
    plan = body.plan.strip().lower()
    if plan not in PLAN_VALUES:
        raise HTTPException(status_code=422, detail="Plan must be free, basic, pro or premium.")
    with transaction() as conn:
        row = get_customer(conn, customer_id, lock=True)
        if not row["is_active"]:
            raise HTTPException(status_code=409, detail="This account is not active.")
        if row["plan"] != plan:
            conn.execute(
                "UPDATE users SET plan_tier = %s, plan_since = now(), "
                "subscription_status = %s::subscription_status WHERE id = %s",
                (plan, "none" if plan == "free" else "active", customer_id),
            )
            word = "Upgraded" if PLAN_VALUES.index(plan) > PLAN_VALUES.index(row["plan"]) else "Downgraded"
            write_audit(
                conn, user.id, "plan_changed",
                f"{word} {row['name']} from {PLAN_LABELS[row['plan']]} to {PLAN_LABELS[plan]}.",
                target_type="user", target_id=customer_id, old={"plan": row["plan"]}, new={"plan": plan},
            )
        return customer_dict(get_customer(conn, customer_id))


@router.post("/{duplicate_id}/merge")
def merge_accounts(duplicate_id: int, body: MergeBody, user: CurrentUser = Depends(require_permission("mergeAccounts"))):
    """Move every ticket, message, attachment owner and endorsement from a duplicate account to another one.

    The duplicate is deactivated (not deleted) and points at the account it was merged into.
    """
    if duplicate_id == body.into_id:
        raise HTTPException(status_code=422, detail="Choose a different account to merge into.")
    with transaction() as conn:
        # Lock both rows in id order so two merges cannot deadlock.
        for uid in sorted((duplicate_id, body.into_id)):
            get_customer(conn, uid, lock=True)
        dup = get_customer(conn, duplicate_id)
        target = get_customer(conn, body.into_id)
        if not dup["is_active"] or dup["merged_into"]:
            raise HTTPException(status_code=409, detail="The duplicate account is already inactive or merged.")
        if not target["is_active"]:
            raise HTTPException(status_code=409, detail="The account to merge into is not active.")
        tickets = conn.execute("SELECT id FROM tickets WHERE customer_id = %s", (duplicate_id,)).fetchall()
        conn.execute("UPDATE tickets SET customer_id = %s, updated_at = now() WHERE customer_id = %s", (body.into_id, duplicate_id))
        for t in tickets:
            record_activity(conn, t["id"], user.id, "ticket_merged", new={"from_email": dup["email"], "into_email": target["email"]})
        conn.execute("UPDATE ticket_messages SET sender_id = %s WHERE sender_id = %s", (body.into_id, duplicate_id))
        conn.execute("UPDATE ticket_attachments SET uploaded_by = %s WHERE uploaded_by = %s", (body.into_id, duplicate_id))
        conn.execute("UPDATE endorsements SET user_id = %s WHERE user_id = %s", (body.into_id, duplicate_id))
        conn.execute(
            "UPDATE users SET endorsements_received = endorsements_received + %s, endorsements_pending = endorsements_pending + %s WHERE id = %s",
            (dup["endorsements_received"], dup["endorsements_pending"], body.into_id),
        )
        conn.execute(
            "UPDATE users SET is_active = FALSE, merged_into = %s, endorsements_received = 0, endorsements_pending = 0, "
            "hashed_password = NULL WHERE id = %s",
            (body.into_id, duplicate_id),
        )
        write_audit(
            conn, user.id, "accounts_merged",
            f"Merged {dup['email']} into {target['email']} ({len(tickets)} ticket(s) moved).",
            target_type="user", target_id=duplicate_id,
            old={"duplicate_id": duplicate_id, "email": dup["email"]},
            new={"into_id": body.into_id, "email": target["email"], "tickets_moved": len(tickets)},
        )
        return {"moved_tickets": len(tickets), "into": customer_dict(get_customer(conn, body.into_id))}

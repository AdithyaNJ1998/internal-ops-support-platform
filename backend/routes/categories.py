"""Ticket categories: everyone on staff can read the list; 'manageCategories' (Manager, Admin and
Super Admin by default) can add, edit, hide and reorder. Categories are never deleted, so old tickets
keep their label. Hiding one moves its tickets to Others; restoring it moves those tickets back."""
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import categories
from database import transaction
from deps import Staff, require
from tickets import VOUSH_TOPICS, add_event

router = APIRouter(prefix="/api", tags=["Categories"])


def _out(conn) -> list[dict]:
    counts = {r["topic"]: r for r in conn.execute(
        "SELECT topic, count(*) AS total, count(*) FILTER (WHERE status <> 'resolved') AS open FROM tickets GROUP BY topic")}
    rows = conn.execute(f"SELECT {categories.COLUMNS}, updated_at FROM ticket_categories ORDER BY sort_order, label").fetchall()
    return [{**r, "updated_at": r["updated_at"].isoformat(),
             "ticket_count": counts[r["key"]]["total"] if r["key"] in counts else 0,
             "open_count": counts[r["key"]]["open"] if r["key"] in counts else 0} for r in rows]


@router.get("/staff/categories")
def list_categories(_: Staff = Depends(require("viewTickets", "manageCategories"))):
    """Every category, hidden ones too, with how many tickets use it."""
    with transaction() as conn:
        return _out(conn)


def _clean(text: str | None) -> str | None:
    return " ".join(text.split()) if text is not None else None


def _slug(label: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    if not s or not s[0].isalpha():
        s = "c_" + s
    return s[:32].rstrip("_")


PlanKey = Literal["basic", "pro", "premium", "student"]


class CreateCategory(BaseModel):
    label: str = Field(min_length=2, max_length=80)
    group_label: str = Field("Other", min_length=2, max_length=60)
    description: str = Field("", max_length=300)
    is_active: bool = True
    visible_plans: list[PlanKey] = Field(
        default_factory=lambda: ["basic", "pro", "premium", "student"]
    )


@router.post("/admin/categories", status_code=201)
def create_category(body: CreateCategory, actor: Staff = Depends(require("manageCategories"))):
    label, group = _clean(body.label), _clean(body.group_label)
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM ticket_categories WHERE lower(label) = lower(%s)", (label,)).fetchone():
            raise HTTPException(status_code=409, detail=f'A category called "{label}" already exists.')
        base = _slug(label)
        key, n = base, 2
        while conn.execute("SELECT 1 FROM ticket_categories WHERE key = %s", (key,)).fetchone():
            key, n = f"{base}_{n}", n + 1
        # New categories go to the end of their group (or the end of the list for a new group).
        last = conn.execute("SELECT max(sort_order) AS m FROM ticket_categories WHERE group_label = %s", (group,)).fetchone()["m"]
        if last is None:
            last = conn.execute("SELECT coalesce(max(sort_order), 0) AS m FROM ticket_categories").fetchone()["m"]
        conn.execute("UPDATE ticket_categories SET sort_order = sort_order + 1 WHERE sort_order > %s", (last,))
        conn.execute(
            "INSERT INTO ticket_categories "
            "(key, label, description, group_label, sort_order, "
            "is_active, updated_by, visible_plans) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                key,
                label,
                _clean(body.description) or "",
                group,
                last + 1,
                body.is_active,
                actor.id,
                list(dict.fromkeys(body.visible_plans)),
            ),
        )
        categories.invalidate()
        return next(c for c in _out(conn) if c["key"] == key)


class UpdateCategory(BaseModel):
    label: str | None = Field(None, min_length=2, max_length=80)
    group_label: str | None = Field(None, min_length=2, max_length=60)
    description: str | None = Field(None, max_length=300)
    is_active: bool | None = None
    visible_plans: list[PlanKey] | None = None


@router.patch("/admin/categories/{key}")
def update_category(key: str, body: UpdateCategory, actor: Staff = Depends(require("manageCategories"))):
    with transaction() as conn:
        cur = conn.execute("SELECT * FROM ticket_categories WHERE key = %s FOR UPDATE", (key,)).fetchone()
        if not cur:
            raise HTTPException(status_code=404, detail="Category not found.")
                # Protect the permanent fallback category.
        if key == "uncategorized":
            if body.is_active is False:
                raise HTTPException(
                    status_code=422,
                    detail="The Others category cannot be deleted."
                )

            if body.label is not None and _clean(body.label) != "Others":
                raise HTTPException(
                    status_code=422,
                    detail="The Others category cannot be renamed."
                )

            if body.visible_plans is not None and set(body.visible_plans) != {
                "basic", "pro", "premium", "student"
            }:
                raise HTTPException(
                    status_code=422,
                    detail="The Others category must be available to all customer plans."
                )
        label = _clean(body.label) if body.label is not None else cur["label"]
        if label.lower() != cur["label"].lower() and conn.execute(
                "SELECT 1 FROM ticket_categories WHERE lower(label) = lower(%s) AND key <> %s", (label, key)).fetchone():
            raise HTTPException(status_code=409, detail=f'A category called "{label}" already exists.')
        active = cur["is_active"] if body.is_active is None else body.is_active
        if not active and cur["is_active"] and conn.execute(
                "SELECT count(*) AS n FROM ticket_categories WHERE is_active AND key <> %s", (key,)).fetchone()["n"] == 0:
            raise HTTPException(status_code=422, detail="Keep at least one category visible, or customers cannot submit tickets.")
        visible_plans = (
            list(dict.fromkeys(body.visible_plans))
            if body.visible_plans is not None
            else cur["visible_plans"]
        )

        conn.execute(
            "UPDATE ticket_categories SET "
            "label=%s, group_label=%s, description=%s, "
            "is_active=%s, updated_by=%s, visible_plans=%s, "
            "updated_at=now() WHERE key=%s",
            (
                label,
                _clean(body.group_label) if body.group_label is not None else cur["group_label"],
                _clean(body.description) if body.description is not None else cur["description"],
                active,
                actor.id,
                visible_plans,
                key,
            ),
        )
        # Hiding a category moves its tickets to Others and records the move, so restoring
        # the category can put those tickets back. Voush topics stay put: moving them would
        # drop voush access, which is tied to the topic key.
        if cur["is_active"] and not active and key not in VOUSH_TOPICS:
            moved = conn.execute(
                "UPDATE tickets SET topic = 'uncategorized', updated_at = now() WHERE topic = %s RETURNING id",
                (key,)).fetchall()
            for row in moved:
                add_event(conn, row["id"], "topic_changed", key, "uncategorized", actor.id)
        elif (not cur["is_active"]) and active and key not in VOUSH_TOPICS:
            moved_back = conn.execute(
                "SELECT t.id FROM tickets t WHERE t.topic = 'uncategorized' AND "
                "(SELECT e.old_value FROM ticket_events e WHERE e.ticket_id = t.id AND e.kind = 'topic_changed' "
                " ORDER BY e.created_at DESC, e.id DESC LIMIT 1) = %s AND "
                "(SELECT e.new_value FROM ticket_events e WHERE e.ticket_id = t.id AND e.kind = 'topic_changed' "
                " ORDER BY e.created_at DESC, e.id DESC LIMIT 1) = 'uncategorized'",
                (key,)).fetchall()
            for row in moved_back:
                conn.execute("UPDATE tickets SET topic = %s, updated_at = now() WHERE id = %s", (key, row["id"]))
                add_event(conn, row["id"], "topic_changed", "uncategorized", key, actor.id)
        categories.invalidate()
        return next(c for c in _out(conn) if c["key"] == key)


class Order(BaseModel):
    keys: list[str] = Field(min_length=1)


@router.put("/admin/categories/order")
def reorder(body: Order, actor: Staff = Depends(require("manageCategories"))):
    """Set the display order: send every category key once, in the new order."""
    with transaction() as conn:
        have = {r["key"] for r in conn.execute("SELECT key FROM ticket_categories")}
        if len(body.keys) != len(set(body.keys)) or set(body.keys) != have:
            raise HTTPException(status_code=422, detail="Send every category key exactly once.")
        for i, k in enumerate(body.keys):
            conn.execute("UPDATE ticket_categories SET sort_order=%s, updated_by=%s, updated_at=now() WHERE key=%s",
                         ((i + 1) * 10, actor.id, k))
        categories.invalidate()
        return _out(conn)

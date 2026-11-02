"""Ticket categories (C1) and category management.

Reading the list needs a signed-in user and uses the plan on that user's account, never a value
from the client. Creating, editing and deactivating categories is for Admin and above.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from auth import CurrentUser, get_current_user, require_min_role
from database import transaction
from permissions import PLAN_RANK, PLAN_VALUES
from tickets_core import ISSUE_TYPES

router = APIRouter(prefix="/api/ticket-categories", tags=["Ticket Categories"])

COLUMNS = "id, name, slug, description, is_active, sort_order, minimum_plan_tier::text AS minimum_plan_tier, maximum_plan_tier::text AS maximum_plan_tier, issue_types, is_placeholder"


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
    description: Optional[str] = None
    sort_order: int = Field(default=0, ge=0)
    minimum_plan_tier: str = "pro"
    maximum_plan_tier: Optional[str] = None
    issue_types: list[str] = []
    is_placeholder: bool = False


class CategoryUpdate(CategoryCreate):
    is_active: bool = True


def plan_allows(plan: str, minimum: str, maximum: str | None) -> bool:
    """Whether a plan may use a category: at or above the minimum and not above the maximum."""
    return PLAN_RANK[plan] >= PLAN_RANK[minimum] and (maximum is None or PLAN_RANK[plan] <= PLAN_RANK[maximum])


def validate_plan(plan: str) -> None:
    if plan not in PLAN_VALUES:
        raise HTTPException(status_code=422, detail="Invalid plan tier.")


def validate_tiers(category: "CategoryCreate") -> None:
    validate_plan(category.minimum_plan_tier)
    if category.maximum_plan_tier is not None:
        validate_plan(category.maximum_plan_tier)
        if PLAN_RANK[category.maximum_plan_tier] < PLAN_RANK[category.minimum_plan_tier]:
            raise HTTPException(status_code=422, detail="The maximum plan cannot be below the minimum plan.")


def validate_issue_types(types: list[str]) -> None:
    if any(t not in ISSUE_TYPES for t in types):
        raise HTTPException(status_code=422, detail=f"Issue types must be among: {', '.join(ISSUE_TYPES)}.")


@router.get("")
def list_eligible_categories(user: CurrentUser = Depends(get_current_user)):
    """Categories the signed-in customer's plan may raise. Staff see every active category."""
    with transaction() as conn:
        plan = "premium"
        if not user.is_staff:
            plan = conn.execute("SELECT plan_tier::text AS p FROM users WHERE id = %s", (user.id,)).fetchone()["p"]
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM ticket_categories WHERE is_active ORDER BY sort_order, name"
        ).fetchall()
    # Free has no support access at all, whatever tier a category asks for.
    if not user.is_staff and PLAN_RANK[plan] < PLAN_RANK["basic"]:
        return []
    return [
        {
            "id": r["id"], "name": r["name"], "slug": r["slug"], "description": r["description"],
            "minimum_plan_tier": r["minimum_plan_tier"], "maximum_plan_tier": r["maximum_plan_tier"], "sort_order": r["sort_order"],
            "issue_types": r["issue_types"], "is_placeholder": r["is_placeholder"],
        }
        for r in rows
        if plan_allows(plan, r["minimum_plan_tier"], r["maximum_plan_tier"])
    ]


@router.get("/all")
def list_all_categories(_: CurrentUser = Depends(require_min_role("admin"))):
    with transaction() as conn:
        return conn.execute(f"SELECT {COLUMNS} FROM ticket_categories ORDER BY sort_order, id").fetchall()


@router.get("/{category_id}")
def get_category(category_id: int, _: CurrentUser = Depends(require_min_role("admin"))):
    with transaction() as conn:
        row = conn.execute(f"SELECT {COLUMNS} FROM ticket_categories WHERE id = %s", (category_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Category not found.")
    return row


@router.post("", status_code=201)
def create_category(category: CategoryCreate, _: CurrentUser = Depends(require_min_role("admin"))):
    validate_tiers(category)
    validate_issue_types(category.issue_types)
    try:
        with transaction() as conn:
            return conn.execute(
                f"""
                INSERT INTO ticket_categories (name, slug, description, sort_order, minimum_plan_tier, maximum_plan_tier, issue_types, is_placeholder)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING {COLUMNS}
                """,
                (category.name, category.slug, category.description, category.sort_order,
                 category.minimum_plan_tier, category.maximum_plan_tier, category.issue_types, category.is_placeholder),
            ).fetchone()
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="Category slug already exists.")


@router.put("/{category_id}")
def update_category(category_id: int, category: CategoryUpdate, _: CurrentUser = Depends(require_min_role("admin"))):
    validate_tiers(category)
    validate_issue_types(category.issue_types)
    try:
        with transaction() as conn:
            row = conn.execute(
                f"""
                UPDATE ticket_categories SET name = %s, slug = %s, description = %s, sort_order = %s,
                       minimum_plan_tier = %s, maximum_plan_tier = %s, issue_types = %s, is_placeholder = %s, is_active = %s, updated_at = now()
                WHERE id = %s RETURNING {COLUMNS}
                """,
                (category.name, category.slug, category.description, category.sort_order, category.minimum_plan_tier, category.maximum_plan_tier,
                 category.issue_types, category.is_placeholder, category.is_active, category_id),
            ).fetchone()
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="Category slug already exists.")
    if not row:
        raise HTTPException(status_code=404, detail="Category not found.")
    return row


@router.delete("/{category_id}")
def deactivate_category(category_id: int, _: CurrentUser = Depends(require_min_role("admin"))):
    """Soft delete: tickets keep pointing at the category."""
    with transaction() as conn:
        row = conn.execute(
            "UPDATE ticket_categories SET is_active = FALSE, updated_at = now() WHERE id = %s RETURNING id", (category_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Category not found.")
    return {"message": "Category deactivated successfully", "category_id": category_id}

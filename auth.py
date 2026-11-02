"""Who is calling. Staff and customers are told apart from the database, never from the client."""
from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException

from config import settings
from database import transaction
from permissions import ROLE_LABELS, ROLE_RANK, permissions_for_role
from security import decode_access_token

USER_SQL = """
SELECT u.id, u.email, u.display_name, u.handle, u.is_staff, u.plan_tier::text AS plan_tier,
       u.plan_since, u.trust_score, r.name AS role
FROM users u
LEFT JOIN internal_team_members tm ON tm.user_id = u.id AND tm.is_active
LEFT JOIN internal_roles r ON r.id = tm.role_id AND r.is_active
WHERE u.id = %s AND u.is_active
"""


@dataclass
class CurrentUser:
    id: int
    email: str
    name: str
    is_staff: bool
    role: str | None  # agent, manager, admin, superadmin, or None for customers
    plan: str | None
    plan_since: object = None
    permissions: list[str] = field(default_factory=list)

    @property
    def role_label(self) -> str:
        return ROLE_LABELS[self.role] if self.role else "Customer"

    @property
    def rank(self) -> int:
        return ROLE_RANK.get(self.role or "", 0)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role or "customer",
            "role_label": self.role_label,
            "is_staff": self.is_staff,
            "permissions": list(self.permissions),
            "plan": None if self.is_staff else self.plan,
            "plan_since": None if self.is_staff or self.plan_since is None else self.plan_since.isoformat(),
        }


def load_user(user_id: int) -> CurrentUser | None:
    with transaction() as conn:
        row = conn.execute(USER_SQL, (user_id,)).fetchone()
        if not row:
            return None
        perms: list[str] = []
        if row["is_staff"] and row["role"]:
            perms = permissions_for_role(conn, row["role"])
    return CurrentUser(
        id=row["id"],
        email=row["email"],
        name=row["display_name"] or row["handle"] or row["email"],
        is_staff=row["is_staff"],
        role=row["role"] if row["is_staff"] else None,
        plan=row["plan_tier"],
        plan_since=row["plan_since"],
        permissions=perms,
    )


def get_current_user(
    authorization: str | None = Header(default=None),
    x_dev_user_id: int | None = Header(default=None),
) -> CurrentUser:
    user_id: int | None = None
    if authorization and authorization.lower().startswith("bearer "):
        user_id = decode_access_token(authorization[7:].strip())
        if user_id is None:
            raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    elif x_dev_user_id is not None and settings.dev_header_allowed:
        user_id = x_dev_user_id
    else:
        raise HTTPException(status_code=401, detail="Please sign in.")
    user = load_user(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="This account does not exist or is not active.")
    if user.is_staff and user.role is None:
        raise HTTPException(status_code=403, detail="This staff account has no active team role.")
    return user


def current_customer(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.is_staff:
        raise HTTPException(status_code=403, detail="Team accounts cannot use customer routes. Use the Ops area.")
    return user


def current_staff(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_staff:
        raise HTTPException(status_code=403, detail="Customer accounts cannot use team routes.")
    return user


def require_permission(*needed: str):
    """A dependency that lets a team member through only when their role has every permission."""

    def dependency(user: CurrentUser = Depends(current_staff)) -> CurrentUser:
        missing = [p for p in needed if not user.can(p)]
        if missing:
            raise HTTPException(status_code=403, detail="Your role cannot do this.")
        return user

    return dependency


def require_min_role(role: str):
    """For routes without a matching permission (category writes: admin and above)."""

    def dependency(user: CurrentUser = Depends(current_staff)) -> CurrentUser:
        if user.rank < ROLE_RANK[role]:
            raise HTTPException(status_code=403, detail="Your role cannot do this.")
        return user

    return dependency

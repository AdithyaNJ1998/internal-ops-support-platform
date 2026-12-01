"""Who is calling: a staff member (staff token) or a customer (customer token from the handoff)."""
from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException

from database import transaction
from normalize import as_id
from permissions import owner_roles, permissions_for, role_label, rank
from security import decode_token


@dataclass
class Staff:
    id: int
    email: str
    name: str
    role: str
    permissions: list[str] = field(default_factory=list)

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    def can_view_resolved(self) -> bool:
        return self.can("viewTickets") and rank(self.role) >= rank("manager")

    def as_dict(self) -> dict:
        return {"id": self.id, "email": self.email, "name": self.name, "role": self.role,
                "role_label": role_label(self.role), "permissions": list(self.permissions),
                "handles_tickets": self.role in owner_roles(),"can_view_resolved": self.can_view_resolved()
                }


@dataclass
class Customer:
    user_id: str  # Voushify user id
    email: str
    name: str

    def as_dict(self) -> dict:
        return {"user_id": self.user_id, "email": self.email, "name": self.name}


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Please sign in.")
    return authorization[7:].strip()


def load_staff(staff_id: int) -> Staff | None:
    with transaction() as conn:
        row = conn.execute("SELECT id, email, name, role FROM staff WHERE id = %s AND is_active", (staff_id,)).fetchone()
    if not row:
        return None
    return Staff(row["id"], row["email"], row["name"], row["role"], permissions_for(row["role"]))


def current_staff(authorization: str | None = Header(default=None)) -> Staff:
    data = decode_token(_bearer(authorization), "staff")
    if not data:
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    staff = load_staff(int(data["sub"]))
    if staff is None:
        raise HTTPException(status_code=401, detail="This account does not exist or is not active.")
    return staff


def require(*needed: str):
    """Let a staff member through only when their role has at least one of the permissions."""

    def dependency(staff: Staff = Depends(current_staff)) -> Staff:
        if not any(staff.can(p) for p in needed):
            raise HTTPException(status_code=403, detail="Your role cannot do this.")
        return staff

    return dependency


def require_all(*needed: str):
    """Let a staff member through only when their role has every one of the permissions."""

    def dependency(staff: Staff = Depends(current_staff)) -> Staff:
        if not all(staff.can(p) for p in needed):
            raise HTTPException(status_code=403, detail="Your role cannot do this.")
        return staff

    return dependency


def current_customer(authorization: str | None = Header(default=None)) -> Customer:
    data = decode_token(_bearer(authorization), "customer")
    if not data:
        raise HTTPException(status_code=401, detail="Your support session has expired. Please open Support from Voushify again.")
    return Customer(user_id=as_id(data["sub"]), email=data.get("email", ""), name=data.get("name", ""))

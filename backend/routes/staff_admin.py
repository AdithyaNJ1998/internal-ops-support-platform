"""Staff and role management.

Roles are rows in the `roles` table (built-in: Agent 10 < Manager 20 < Admin 30 < Super Admin 40, plus
predefined custom roles like Finance and any role a Super Admin adds). With 'manageRoles' a staff member
may manage only roles and accounts strictly below their own rank, and may only grant permissions they have.
"""
import re

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from config import settings
from database import transaction
from deps import Staff, current_staff, require
import permissions

from permissions import (BUILTIN_ROLES, LOCKED_ROLE, all_permissions, below, can_assign_to,
                         owner_roles, permission_info, rank, role_keys, role_label, roles as all_roles)
from routes.auth import staff_domain_ok
from security import hash_password
from tickets import add_event, assign_waiting

router = APIRouter(prefix="/api", tags=["Staff management"])

STAFF_COLS = "id, email, name, role, is_active, created_at"


def _out(r: dict) -> dict:
    return {**r, "role_label": role_label(r["role"]), "created_at": r["created_at"].isoformat()}


def _role_out(key: str, matrix: dict) -> dict:
    r = all_roles()[key]
    return {"role": key, "label": r["label"], "description": r["description"], "rank": r["rank"],
            "handles_tickets": r["handles_tickets"], "builtin": r["is_builtin"], "permissions": matrix.get(key, [])}


@router.get("/roles")
def roles(_: Staff = Depends(require("viewTickets", "manageRoles"))):
    matrix = permissions.load_matrix()
    return [_role_out(r, matrix) for r in role_keys()]


def _can_manage(staff: Staff, role: str) -> bool:
    return staff.can("manageRoles") and below(staff.role, role)


def _matrix_out(staff: Staff) -> dict:
    """Super Admin sees every column (its own locked); everyone else only the roles below them."""
    matrix = permissions.load_matrix()
    shown = [r for r in role_keys() if staff.role == LOCKED_ROLE or below(staff.role, r)] if staff.can("manageRoles") else []
    roles = [{**_role_out(r, matrix), "locked": r == LOCKED_ROLE, "editable": _can_manage(staff, r),
              "staff_count": 0} for r in shown]
    if roles:
        with transaction() as conn:
            counts = {c["role"]: c["n"] for c in conn.execute(
                "SELECT role, count(*) AS n FROM staff WHERE is_active GROUP BY role").fetchall()}
        for r in roles:
            r["staff_count"] = counts.get(r["role"], 0)
    return {"permissions": all_permissions(),
            "permission_info": permission_info(),
            "locked_role": LOCKED_ROLE, "can_edit": any(r["editable"] for r in roles),
            "grantable": list(staff.permissions), "rank": rank(staff.role), "roles": roles}


@router.get("/staff/role-permissions")
def get_role_permissions(staff: Staff = Depends(current_staff)):
    """The role -> permission matrix, limited to the roles the caller may manage."""
    return _matrix_out(staff)


class RolePermissionsUpdate(BaseModel):
    roles: dict[str, list[str]]


def _check_grant(actor: Staff, role: str, perms: set[str], before: set[str]) -> None:
    known = all_permissions()
    bad = perms - set(known)
    if bad:
        raise HTTPException(status_code=422, detail=f"Unknown permission: {sorted(bad)[0]}.")
    missing = [p for p in known if p in perms - before and not actor.can(p)]
    if missing:
        raise HTTPException(status_code=422, detail=f"You cannot give {role_label(role)} a permission your role "
                                                    f"does not have ({missing[0]}).")


def _save_perms(conn, role: str, perms: set[str], actor_id: int) -> None:
    conn.execute("DELETE FROM role_permissions WHERE role = %s AND NOT (permission = ANY(%s))", (role, list(perms)))
    for p in perms:
        conn.execute("INSERT INTO role_permissions (role, permission, updated_by) VALUES (%s, %s, %s) "
                     "ON CONFLICT DO NOTHING", (role, p, actor_id))


@router.put("/staff/role-permissions")
def put_role_permissions(body: RolePermissionsUpdate, actor: Staff = Depends(current_staff)):
    """Change permissions of roles below the caller's rank. Super Admin always keeps every permission."""
    if not actor.can("manageRoles"):
        raise HTTPException(status_code=403, detail="Your role cannot change what roles can do.")
    unknown_roles = set(body.roles) - set(role_keys())
    if unknown_roles:
        raise HTTPException(status_code=422, detail=f"Unknown role: {sorted(unknown_roles)[0]}.")
    for role, perms in body.roles.items():
        bad = set(perms) - set(all_permissions())
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown permission: {sorted(bad)[0]}.")
    if LOCKED_ROLE in body.roles and set(body.roles[LOCKED_ROLE]) != set(all_permissions()):
        raise HTTPException(status_code=422, detail="Super Admin always keeps every permission.")
    matrix = permissions.load_matrix()
    changes: dict[str, set[str]] = {}
    for role, perms in body.roles.items():
        if set(perms) == set(matrix[role]):
            continue  # unchanged roles are ignored, whoever sends them
        if not below(actor.role, role):
            raise HTTPException(status_code=403, detail=f"You can only change roles below your own ({role_label(role)} is not).")
        _check_grant(actor, role, set(perms), set(matrix[role]))
        changes[role] = set(perms)
    with transaction() as conn:
        for role, perms in changes.items():
            _save_perms(conn, role, perms, actor.id)
    permissions.invalidate()
    return _matrix_out(actor)


# ---- custom roles (Nov 3: predefined roles; 15 Nov: only Super Admin adds or deletes them) ----

DEFAULT_NEW_RANK = 20  # same level as Manager and the predefined Finance / Senior developer


class NewRole(BaseModel):
    label: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=300)
    rank: int | None = Field(default=None, ge=1, le=99)
    handles_tickets: bool = False
    copy_from: str | None = None          # start with this role's permissions
    permissions: list[str] | None = None  # or give the list


def _slug(label: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_")
    if not key or not key[0].isalpha():
        key = "role_" + key
    return key[:40]


def _superadmin_only(actor: Staff, what: str) -> None:
    if actor.role != LOCKED_ROLE:
        raise HTTPException(status_code=403, detail=f"Only a Super Admin can {what}.")


@router.post("/admin/roles", status_code=201)
def create_role(body: NewRole, actor: Staff = Depends(require("manageRoles"))):
    """A new role (Super Admin only, 15 Nov), with the permissions ticked on the checklist. rank sets its level
    (10 Agent, 20 Manager, 30 Admin); default 20, so Admins can still give it to staff."""
    _superadmin_only(actor, "add roles")
    my_rank = rank(actor.role)
    new_rank = body.rank if body.rank is not None else DEFAULT_NEW_RANK
    if new_rank >= my_rank:
        raise HTTPException(status_code=403, detail="A new role must rank below your own role.")
    matrix = permissions.load_matrix()
    if body.copy_from and body.copy_from not in matrix:
        raise HTTPException(status_code=422, detail="Unknown role to copy from.")
    perms = set(body.permissions if body.permissions is not None else matrix.get(body.copy_from or "", []))
    _check_grant(actor, body.label, perms, set())
    key = _slug(body.label)
    try:
        with transaction() as conn:
            conn.execute("INSERT INTO roles (key, label, description, rank, handles_tickets, updated_by) "
                         "VALUES (%s,%s,%s,%s,%s,%s)", (key, body.label.strip(), body.description.strip(), new_rank,
                                                        body.handles_tickets, actor.id))
            _save_perms(conn, key, perms, actor.id)
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="A role with this name already exists.")
    permissions.invalidate()
    return _role_out(key, permissions.load_matrix())


class UpdateRole(BaseModel):
    label: str | None = Field(default=None, min_length=2, max_length=60)
    description: str | None = Field(default=None, max_length=300)
    rank: int | None = Field(default=None, ge=1, le=99)
    handles_tickets: bool | None = None


@router.patch("/admin/roles/{key}")
def update_role(key: str, body: UpdateRole, actor: Staff = Depends(require("manageRoles"))):
    if key not in all_roles():
        raise HTTPException(status_code=404, detail="No such role.")
    if not below(actor.role, key):
        raise HTTPException(status_code=403, detail=f"You can only change roles below your own ({role_label(key)} is not).")
    if key in BUILTIN_ROLES and body.rank is not None and body.rank != rank(key):
        raise HTTPException(status_code=422, detail="Built-in roles keep their rank.")
    if body.rank is not None and body.rank >= rank(actor.role):
        raise HTTPException(status_code=403, detail="A role must rank below your own role.")
    sets, params = [], []
    for col in ("label", "description", "rank", "handles_tickets"):
        val = getattr(body, col)
        if val is not None:
            sets.append(f"{col} = %s")
            params.append(val.strip() if isinstance(val, str) else val)
    try:
        with transaction() as conn:
            if sets:
                conn.execute(f"UPDATE roles SET {', '.join(sets)}, updated_by = %s, updated_at = now() WHERE key = %s",
                             (*params, actor.id, key))
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="A role with this name already exists.")
    permissions.invalidate()
    if body.handles_tickets is not None:  # tickets follow the switch straight away
        with transaction() as conn:
            if body.handles_tickets is False:
                _free_tickets_of_role(conn, key, actor)
            assign_waiting(conn)
    return _role_out(key, permissions.load_matrix())


@router.delete("/admin/roles/{key}", status_code=204)
def delete_role(key: str, actor: Staff = Depends(require("manageRoles"))):
    _superadmin_only(actor, "delete roles")
    if key not in all_roles():
        raise HTTPException(status_code=404, detail="No such role.")
    if key in BUILTIN_ROLES:
        raise HTTPException(status_code=422, detail="Built-in roles cannot be deleted.")
    if not below(actor.role, key):
        raise HTTPException(status_code=403, detail=f"You can only delete roles below your own ({role_label(key)} is not).")
    with transaction() as conn:
        n = conn.execute("SELECT count(*) AS n FROM staff WHERE role = %s", (key,)).fetchone()["n"]
        if n:
            raise HTTPException(status_code=409, detail=f"{n} staff account(s) still have this role. Move them to another role first.")
        conn.execute("DELETE FROM roles WHERE key = %s", (key,))
    permissions.invalidate()


def _free_tickets_of_role(conn, role: str, actor: Staff) -> None:
    """Staff of a role that no longer gets tickets hand their open tickets back (they are reassigned)."""
    rows = conn.execute("UPDATE tickets t SET owner_id = NULL, updated_at = now() FROM staff s "
                        "WHERE t.owner_id = s.id AND s.role = %s AND t.status <> 'resolved' "
                        "RETURNING t.id, s.name", (role,)).fetchall()
    for t in rows:
        add_event(conn, t["id"], "owner_changed", t["name"], None, actor.id)

@router.get("/staff/assignees")
def assignees(actor: Staff = Depends(require("viewTickets"))):
    """Return staff eligible for manual ticket assignment."""

    with transaction() as conn:
        rows = conn.execute(
            f"SELECT {STAFF_COLS} FROM staff "
            "WHERE is_active AND (role = ANY(%s) OR id = %s) "
            "ORDER BY name",
            (owner_roles(), actor.id)
        ).fetchall()

    if actor.role == "admin" and not actor.can("assign"):
        return [_out(r) for r in rows if r["id"] == actor.id]

    return [
        _out(r) for r in rows
        if can_assign_to(actor.id, actor.role, r["id"], r["role"])
    ]

@router.get("/admin/staff")
def list_staff(actor: Staff = Depends(require("manageRoles"))):
    """Accounts below the caller's rank (editable), plus the caller's own row (read-only)."""
    with transaction() as conn:
        rows = conn.execute(f"SELECT {STAFF_COLS} FROM staff ORDER BY is_active DESC, name").fetchall()
    return [{**_out(r), "can_manage": below(actor.role, r["role"]) and r["id"] != actor.id}
            for r in rows if r["id"] == actor.id or below(actor.role, r["role"])]


@router.get("/admin/assignable-roles")
def assignable_roles(actor: Staff = Depends(require("manageRoles"))):
    """Roles the caller may give to an account: strictly below their own rank."""
    return [{"role": r, "label": role_label(r)} for r in role_keys() if below(actor.role, r)]


def _check_role_change(actor: Staff, role: str | None, target_role: str | None = None) -> None:
    if role is not None and role not in role_keys():
        raise HTTPException(status_code=422, detail="Unknown role.")
    if target_role is not None and not below(actor.role, target_role):
        raise HTTPException(status_code=403, detail=f"You can only manage staff below your own role "
                                                    f"({role_label(target_role)} is not).")
    if role is not None and not below(actor.role, role):
        raise HTTPException(status_code=403, detail=f"You can only give roles below your own "
                                                    f"({role_label(role)} is not).")


class CreateStaff(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=120)
    role: str
    password: str = Field(min_length=10, max_length=200)


@router.post("/admin/staff", status_code=201)
def create_staff(body: CreateStaff, actor: Staff = Depends(require("manageRoles"))):
    if not staff_domain_ok(body.email):
        raise HTTPException(status_code=422, detail=f"Staff emails must end in @{settings.staff_email_domain}.")
    _check_role_change(actor, body.role)
    try:
        with transaction() as conn:
            row = conn.execute(f"INSERT INTO staff (email, name, role, password_hash) VALUES (lower(%s),%s,%s,%s) "
                               f"RETURNING {STAFF_COLS}", (body.email.strip(), body.name.strip(), body.role,
                                                          hash_password(body.password))).fetchone()
            assign_waiting(conn)  # a new agent can pick up anything still waiting
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="A staff account with this email already exists.")
    return _out(row)


class UpdateStaff(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    password: str | None = Field(default=None, min_length=10, max_length=200)


@router.patch("/admin/staff/{staff_id}")
def update_staff(staff_id: int, body: UpdateStaff, actor: Staff = Depends(require("manageRoles"))):
    with transaction() as conn:
        target = conn.execute("SELECT * FROM staff WHERE id = %s FOR UPDATE", (staff_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Staff member not found.")
        if staff_id == actor.id and (body.is_active is False or (body.role and body.role != actor.role)):
            raise HTTPException(status_code=400, detail="You cannot change your own role or deactivate yourself.")
        _check_role_change(actor, body.role, target["role"])
        sets, params = [], []
        for col in ("role", "is_active", "name"):
            val = getattr(body, col)
            if val is not None:
                sets.append(f"{col} = %s")
                params.append(val)
        if body.password:
            sets.append("password_hash = %s")
            params.append(hash_password(body.password))
        if sets:
            conn.execute(f"UPDATE staff SET {', '.join(sets)}, updated_at = now() WHERE id = %s", (*params, staff_id))
        # Someone who can no longer own tickets gives them back to the queue.
        new_role = body.role or target["role"]
        active = target["is_active"] if body.is_active is None else body.is_active
        if not active or new_role not in owner_roles():
            freed = conn.execute("UPDATE tickets SET owner_id = NULL, updated_at = now() "
                                 "WHERE owner_id = %s AND status <> 'resolved' RETURNING id", (staff_id,)).fetchall()
            for t in freed:
                add_event(conn, t["id"], "owner_changed", target["name"], None, actor.id)
        assign_waiting(conn)  # freed tickets (or a newly active agent) get matched up straight away
        row = conn.execute(f"SELECT {STAFF_COLS} FROM staff WHERE id = %s", (staff_id,)).fetchone()
    return _out(row)

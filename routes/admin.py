"""Access management (X2 to X4): employees, the permission matrix and the audit log."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from audit import write_audit
from auth import CurrentUser, require_permission
from database import transaction
from permissions import (
    ADMIN_MANAGEABLE_ROLES,
    ALL_PERMISSIONS,
    LABEL_TO_ROLE,
    PROTECTED,
    ROLE_LABELS,
    permission_matrix,
)

router = APIRouter(prefix="/api/admin", tags=["Access management"])

EMPLOYEE_SQL = """
SELECT u.id, u.display_name AS name, u.email, r.name AS role, tm.is_active AS active
FROM internal_team_members tm
JOIN users u ON u.id = tm.user_id
JOIN internal_roles r ON r.id = tm.role_id
"""


class EmployeePatch(BaseModel):
    role: str | None = None
    active: bool | None = None


class MatrixBody(BaseModel):
    matrix: dict[str, list[str]]


def employee_dict(r: dict, me_id: int) -> dict:
    return {
        "id": r["id"], "name": r["name"], "email": r["email"], "role": r["role"],
        "role_label": ROLE_LABELS[r["role"]], "active": r["active"], "is_you": r["id"] == me_id,
    }


def normalise_role(value: str) -> str:
    role = LABEL_TO_ROLE.get(value, value.strip().lower().replace(" ", ""))
    if role not in ROLE_LABELS:
        raise HTTPException(status_code=422, detail="Unknown role.")
    return role


@router.get("/employees")
def list_employees(user: CurrentUser = Depends(require_permission("manageRoles"))):
    with transaction() as conn:
        rows = conn.execute(EMPLOYEE_SQL + " ORDER BY u.display_name, u.id").fetchall()
    return {"items": [employee_dict(r, user.id) for r in rows]}


@router.patch("/employees/{employee_id}")
def update_employee(employee_id: int, body: EmployeePatch, user: CurrentUser = Depends(require_permission("manageRoles"))):
    """Change an employee's role or switch them on or off.

    Nobody edits their own access. An Admin manages Agents and Managers only. A Super Admin
    manages everyone else. Every change goes in the audit log.
    """
    if body.role is None and body.active is None:
        raise HTTPException(status_code=422, detail="Send a role or an active flag.")
    if employee_id == user.id:
        raise HTTPException(status_code=403, detail="You cannot change your own role or access.")
    new_role = normalise_role(body.role) if body.role is not None else None
    is_super = user.can("managePermissions")
    with transaction() as conn:
        target = conn.execute(EMPLOYEE_SQL + " WHERE u.id = %s FOR UPDATE OF tm", (employee_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Employee not found.")
        if not is_super and (target["role"] not in ADMIN_MANAGEABLE_ROLES or (new_role and new_role not in ADMIN_MANAGEABLE_ROLES)):
            raise HTTPException(status_code=403, detail="Only a Super Admin can change that role.")
        if new_role and new_role != target["role"]:
            conn.execute(
                "UPDATE internal_team_members SET role_id = (SELECT id FROM internal_roles WHERE name = %s), updated_at = now() WHERE user_id = %s",
                (new_role, employee_id),
            )
            write_audit(
                conn, user.id, "role_changed",
                f"Changed {target['name']} from {ROLE_LABELS[target['role']]} to {ROLE_LABELS[new_role]}.",
                target_type="user", target_id=employee_id, old={"role": target["role"]}, new={"role": new_role},
            )
        if body.active is not None and body.active != target["active"]:
            conn.execute("UPDATE internal_team_members SET is_active = %s, updated_at = now() WHERE user_id = %s", (body.active, employee_id))
            write_audit(
                conn, user.id, "employee_activated" if body.active else "employee_deactivated",
                f"{'Reactivated' if body.active else 'Deactivated'} {target['name']}.",
                target_type="user", target_id=employee_id, old={"active": target["active"]}, new={"active": body.active},
            )
        row = conn.execute(EMPLOYEE_SQL + " WHERE u.id = %s", (employee_id,)).fetchone()
    return employee_dict(row, user.id)


def matrix_response(matrix: dict[str, list[str]]) -> dict:
    return {
        "roles": [{"role": r, "label": ROLE_LABELS[r], "permissions": sorted(matrix.get(r, []))} for r in ROLE_LABELS],
        "all_permissions": ALL_PERMISSIONS,
    }


@router.get("/permissions")
def get_permissions(user: CurrentUser = Depends(require_permission("manageRoles"))):
    with transaction() as conn:
        out = matrix_response(permission_matrix(conn))
    out["can_edit"] = user.can("managePermissions")
    return out


@router.put("/permissions")
def put_permissions(body: MatrixBody, user: CurrentUser = Depends(require_permission("managePermissions"))):
    """Replace the permission matrix. Only a Super Admin may. Each grant and removal is audited."""
    wanted: dict[str, set[str]] = {}
    for key, perms in body.matrix.items():
        role = normalise_role(key)
        unknown = [p for p in perms if p not in ALL_PERMISSIONS]
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown permission: {unknown[0]}.")
        wanted[role] = set(perms)
    if PROTECTED[1] not in wanted.get(PROTECTED[0], {PROTECTED[1]}):
        raise HTTPException(status_code=422, detail="The Super Admin role always keeps the permission to edit permissions.")
    with transaction() as conn:
        current = permission_matrix(conn)
        # Lock the table's role rows so two edits cannot interleave.
        conn.execute("SELECT id FROM internal_roles FOR UPDATE")
        for role, perms in wanted.items():
            have = set(current.get(role, []))
            for p in sorted(perms - have):
                conn.execute(
                    "INSERT INTO role_permissions (role_id, permission) SELECT id, %s FROM internal_roles WHERE name = %s", (p, role)
                )
                write_audit(conn, user.id, "permission_granted", f'Granted "{p}" to {ROLE_LABELS[role]}.',
                            target_type="role", target_id=role, new={"permission": p})
            for p in sorted(have - perms):
                conn.execute(
                    "DELETE FROM role_permissions WHERE permission = %s AND role_id = (SELECT id FROM internal_roles WHERE name = %s)", (p, role)
                )
                write_audit(conn, user.id, "permission_removed", f'Removed "{p}" from {ROLE_LABELS[role]}.',
                            target_type="role", target_id=role, old={"permission": p})
        out = matrix_response(permission_matrix(conn))
    out["can_edit"] = True
    return out


@router.get("/audit")
def get_audit(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: CurrentUser = Depends(require_permission("manageRoles")),
):
    with transaction() as conn:
        total = conn.execute("SELECT count(*) AS n FROM admin_audit_log").fetchone()["n"]
        rows = conn.execute(
            """
            SELECT a.id, a.created_at AS at, coalesce(u.display_name, 'System') AS actor, a.action, a.summary,
                   a.target_type, a.target_id
            FROM admin_audit_log a LEFT JOIN users u ON u.id = a.actor_id
            ORDER BY a.created_at DESC, a.id DESC LIMIT %s OFFSET %s
            """,
            (limit, offset),
        ).fetchall()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}

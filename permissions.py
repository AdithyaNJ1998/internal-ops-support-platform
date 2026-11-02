"""Roles and the permission matrix.

The matrix lives in the database (table role_permissions) and a Super Admin can edit it.
DEFAULT_PERMISSIONS below is only the seed the database starts from (db/003_seed.sql) and
what the tests compare it with. Names match the frontend `Permission` type.
"""
from typing import Iterable

ROLE_LABELS = {
    "agent": "Agent",
    "manager": "Manager",
    "admin": "Admin",
    "superadmin": "Super Admin",
}
LABEL_TO_ROLE = {v: k for k, v in ROLE_LABELS.items()}
ROLE_RANK = {"agent": 1, "manager": 2, "admin": 3, "superadmin": 4}

ALL_PERMISSIONS = [
    "viewTickets",
    "takeOwnership",
    "assign",
    "reply",
    "resolve",
    "managerOverview",
    "manageRoles",
    "managePermissions",
    "viewPrivateEndorsements",
    "viewHome",
    "viewCustomers",
    "changePlans",
    "mergeAccounts",
]

DEFAULT_PERMISSIONS: dict[str, list[str]] = {
    "agent": ["viewTickets", "takeOwnership", "reply", "resolve", "viewCustomers"],
    "manager": [
        "viewTickets", "takeOwnership", "assign", "reply", "resolve", "managerOverview",
        "viewHome", "viewCustomers", "changePlans", "mergeAccounts",
    ],
    "admin": [
        "viewTickets", "managerOverview", "manageRoles", "viewHome",
        "viewCustomers", "changePlans", "mergeAccounts",
    ],
    "superadmin": list(ALL_PERMISSIONS),
}

# The Super Admin can never lose this one, so the matrix cannot be locked for good.
PROTECTED = ("superadmin", "managePermissions")

# Employees an Admin may manage. A Super Admin manages every role.
ADMIN_MANAGEABLE_ROLES = ("agent", "manager")

PLAN_RANK = {"free": 0, "basic": 1, "pro": 2, "premium": 3}
# The frontend shows Premium as Pro.
PLAN_VALUES = tuple(PLAN_RANK)


def permissions_for_role(conn, role: str) -> list[str]:
    rows = conn.execute(
        "SELECT rp.permission FROM role_permissions rp JOIN internal_roles r ON r.id = rp.role_id "
        "WHERE r.name = %s ORDER BY rp.permission",
        (role,),
    ).fetchall()
    return [r["permission"] for r in rows]


def permission_matrix(conn) -> dict[str, list[str]]:
    matrix: dict[str, list[str]] = {r: [] for r in ROLE_LABELS}
    rows = conn.execute(
        "SELECT r.name AS role, rp.permission FROM role_permissions rp "
        "JOIN internal_roles r ON r.id = rp.role_id ORDER BY rp.permission"
    ).fetchall()
    for r in rows:
        matrix.setdefault(r["role"], []).append(r["permission"])
    return matrix


def has_all(perms: Iterable[str], *needed: str) -> bool:
    have = set(perms)
    return all(n in have for n in needed)

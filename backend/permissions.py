"""Roles and permissions.

Roles live in the `roles` table (db/013): the four built-in ones (agent, manager, admin, superadmin),
the predefined custom ones (Finance, Senior developer) and any role an admin creates on the Staff page.
Each role has a rank (a staff member may only manage roles and accounts strictly below their own rank)
and a "gets tickets" switch (only those roles are auto-assigned tickets).

What each role may do is the role_permissions table. The list of permissions below (PERMISSIONS) is the
only place a permission is defined: to plug in a new action, add one line here and check it in the route
with require("yourPermission"). The Staff page shows it straight away (grouped, with its label); no
database migration is needed. Super Admin always has every permission.

Lookups are cached briefly in this process.
"""
import threading
import time

# key, label (Staff page), group (Staff page section). Order = order on the Staff page.
PERMISSIONS: list[tuple[str, str, str]] = [
    ("viewTickets", "View tickets", "Tickets"),
    ("reply", "Reply and add notes", "Tickets"),
    ("resolve", "Resolve tickets", "Tickets"),
    ("assign", "Assign and reassign tickets", "Tickets"),
    ("reopenTickets", "Reopen resolved tickets", "Tickets"),
    ("viewPrivateVouches", "View private voushes", "Tickets"),
    ("useFixTools", "Account fix tools (password, email, verify, merge)", "Fix tools"),
    ("manageBilling", "Billing tools (change plan, refund)", "Fix tools"),
    ("suspendAccounts", "Suspend or reactivate accounts", "Fix tools"),
    ("moderateVoushes", "Remove or dismiss reported voushes", "Fix tools"),
    ("approveActions", "Approve sensitive actions (billing, refunds, plan, suspend)", "Approvals"),
    ("approvePlanChange", "Approve customer plan upgrade requests", "Approvals"),
    ("viewHome", "Home tab", "Dashboards and reports"),
    ("viewBusinessReport", "Company report on Home (users, revenue) + CSV", "Dashboards and reports"),
    ("managerOverview", "Team overview", "Dashboards and reports"),
    ("viewReports", "Reports tab", "Dashboards and reports"),
    ("exportReports", "Export team performance (CSV)", "Dashboards and reports"),
    ("manageRoles", "Manage staff and roles", "Administration"),
    ("manageCategories", "Edit ticket categories", "Administration"),
]
ALL_PERMISSIONS: tuple[str, ...] = tuple(p for p, _, _ in PERMISSIONS)
PERMISSION_LABELS = {p: label for p, label, _ in PERMISSIONS}

# Fix tools that change money, plans or access. Staff without 'approveActions' can only *request* them;
# a manager approves first (Nov 3 meeting). See routes/ticket_fix_tools.py and routes/approvals.py.
SENSITIVE_HINT = "needs a manager's approval"

# What a fresh database starts with (db/004 + later migrations, last changed by db/013). Kept here for
# reference and for the tests; the live matrix is the role_permissions table, edited on the Staff page.
DEFAULT_MATRIX: dict[str, tuple[str, ...]] = {
    "agent": ("viewTickets", "reply", "resolve", "useFixTools", "manageBilling", "suspendAccounts", "moderateVoushes",
              "viewReports"),
    "manager": ("viewTickets", "reply", "resolve", "assign", "reopenTickets", "useFixTools", "manageBilling",
            "suspendAccounts", "moderateVoushes", "approveActions", "approvePlanChange", "viewHome",
            "managerOverview", "viewReports", "manageCategories"),
    "finance": ("viewTickets", "reply", "manageBilling", "approveActions", "viewHome", "viewBusinessReport",
                "viewReports", "exportReports"),
    "senior_dev": ("viewTickets", "reply", "resolve", "useFixTools", "viewReports"),
    # agent types (db/014): each sees only its own fix tools
    "billing_agent": ("viewTickets", "reply", "resolve", "viewReports", "manageBilling"),
    "trust_agent": ("viewTickets", "reply", "resolve", "viewReports", "moderateVoushes", "suspendAccounts"),
    "it_agent": ("viewTickets", "reply", "resolve", "viewReports", "useFixTools"),
    "admin": ("viewTickets", "approveActions", "viewHome", "viewBusinessReport", "managerOverview", "viewReports",
              "manageRoles", "manageCategories"),
    "superadmin": ALL_PERMISSIONS,
}

# The role whose permissions can never be reduced (so nobody locks everyone out).
LOCKED_ROLE = "superadmin"
BUILTIN_ROLES = ("agent", "manager", "admin", "superadmin")

CACHE_SECONDS = 30.0
_lock = threading.Lock()
_cache: dict | None = None
_loaded_at = 0.0


def _load(conn=None) -> dict:
    """{'roles': {key: row}, 'matrix': {key: [perm, ...]}} from the DB, cached for CACHE_SECONDS."""
    global _cache, _loaded_at
    with _lock:
        if _cache is not None and time.monotonic() - _loaded_at < CACHE_SECONDS:
            return _cache

    def read(c):
        roles = c.execute("SELECT key, label, description, rank, handles_tickets, is_builtin FROM roles "
                          "ORDER BY rank, label").fetchall()
        perms = c.execute("SELECT role, permission FROM role_permissions").fetchall()
        return roles, perms

    if conn is None:
        from database import transaction

        with transaction() as c:
            roles, perms = read(c)
    else:
        roles, perms = read(conn)
    info = [{"key": k, "label": label, "group": group} for k, label, group in PERMISSIONS]
    keys = list(ALL_PERMISSIONS)
    have = {(r["role"], r["permission"]) for r in perms}
    data = {
        "roles": {r["key"]: dict(r) for r in roles},
        "matrix": {r["key"]: [p for p in keys if (r["key"], p) in have] for r in roles},
        "info": info,
        "keys": keys,
    }
    if LOCKED_ROLE in data["matrix"]:
        data["matrix"][LOCKED_ROLE] = list(keys)
    with _lock:
        _cache, _loaded_at = data, time.monotonic()
    return data


def invalidate() -> None:
    global _cache
    with _lock:
        _cache = None


def load_matrix(conn=None) -> dict[str, list[str]]:
    return _load(conn)["matrix"]


def all_permissions(conn=None) -> list[str]:
    """Every permission, in Staff page order."""
    return list(_load(conn)["keys"])


def permission_info(conn=None) -> list[dict]:
    """[{key, label, group}] for the Staff page (the checklist when adding a role, and the table)."""
    return [dict(i) for i in _load(conn)["info"]]


def roles(conn=None) -> dict[str, dict]:
    """Every role, lowest rank first: key -> {key, label, description, rank, handles_tickets, is_builtin}."""
    return _load(conn)["roles"]


def role_keys() -> list[str]:
    return list(roles())


def role_label(role: str) -> str:
    r = roles().get(role)
    return r["label"] if r else role


def rank(role: str) -> int:
    r = roles().get(role)
    return r["rank"] if r else 0


def below(actor_role: str, role: str) -> bool:
    """True when `role` is strictly below `actor_role` (unknown roles count as above everyone)."""
    target = roles().get(role)
    return target is not None and target["rank"] < rank(actor_role)


def permissions_for(role: str) -> list[str]:
    return list(load_matrix().get(role, ()))


def owner_roles() -> list[str]:
    """Roles that get tickets (the role's "Gets tickets" switch on the Staff page)."""
    return [k for k, r in roles().items() if r["handles_tickets"]]


def can_assign_to(actor_id: int, actor_role: str, target_id: int, target_role: str) -> bool:
    """Allow Admin self-assignment while preserving normal assignment restrictions."""
    if actor_id == target_id and actor_role == "admin":
        return True

    if target_role not in owner_roles():
        return False

    return target_id == actor_id or below(actor_role, target_role)
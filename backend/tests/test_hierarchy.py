"""Role hierarchy: Super Admin > Admin > Manager > Agent. Manage only strictly below your own rank."""
import pytest

from permissions import DEFAULT_MATRIX

URL = "/api/staff/role-permissions"
PW = "LongEnough123"


@pytest.fixture(autouse=True)
def manager_manages_roles(db):
    """Since Nov 3 managers do not get 'manageRoles' by default (Admin and Super Admin do). The hierarchy
    rules still apply when it is given to them on the Staff page, so these tests give it."""
    import permissions
    db.execute("INSERT INTO role_permissions (role, permission) VALUES ('manager', 'manageRoles') ON CONFLICT DO NOTHING")
    permissions.invalidate()
    yield
    permissions.invalidate()


def _put(client, h, role, perms):
    return client.put(URL, json={"roles": {role: list(perms)}}, headers=h)


def _id(db, email):
    return db.execute("SELECT id FROM staff WHERE email=%s", (email,)).fetchone()["id"]


def test_visible_columns_by_rank(client, api):
    cols = lambda who: [(r["role"], r["editable"]) for r in client.get(URL, headers=api.staff(who)).json()["roles"]]
    agents = [("agent", True), ("billing_agent", True), ("it_agent", True), ("trust_agent", True)]
    assert cols("sam.superadmin") == [*agents, ("finance", True), ("manager", True), ("senior_dev", True),
                                      ("admin", True), ("superadmin", False)]
    assert cols("alex.admin") == [*agents, ("finance", True), ("manager", True), ("senior_dev", True)]
    assert cols("mia.manager") == agents
    assert cols("ava.agent") == []


@pytest.mark.parametrize("who,role,code", [
    ("mia.manager", "manager", 403), ("mia.manager", "admin", 403), ("mia.manager", "agent", 200),
    ("alex.admin", "admin", 403), ("alex.admin", "manager", 200), ("alex.admin", "agent", 200),
    ("sam.superadmin", "admin", 200), ("ava.agent", "agent", 403),
])
def test_edit_only_below_own_rank(client, api, who, role, code):
    perms = [p for p in DEFAULT_MATRIX[role] if p != "viewTickets"]
    r = _put(client, api.staff(who), role, perms)
    assert r.status_code == code, r.text
    if code == 403:
        assert r.json()["detail"]


def test_unchanged_higher_role_in_body_is_ignored(client, api):
    body = {"roles": {"agent": ["viewTickets"], "manager": [*DEFAULT_MATRIX["manager"], "manageRoles"]}}
    assert client.put(URL, json=body, headers=api.staff("mia.manager")).status_code == 200


def test_cannot_grant_what_you_lack(client, api):
    # admin has no 'reply' by default: cannot add it to manager... manager has it; remove then re-add
    sam, alex = api.staff("sam.superadmin"), api.staff("alex.admin")
    _put(client, sam, "agent", ["viewTickets"])
    r = _put(client, alex, "agent", ["viewTickets", "reply"])
    assert r.status_code == 422 and "reply" in r.json()["detail"]
    assert _put(client, alex, "agent", ["viewTickets", "managerOverview"]).status_code == 200
    # manager cannot give agent viewPrivateVouches (manager lacks it)
    assert _put(client, api.staff("mia.manager"), "agent", ["viewTickets", "viewPrivateVouches"]).status_code == 422
    # removing a permission the editor lacks is fine
    _put(client, sam, "agent", ["viewTickets", "reply"])
    assert _put(client, alex, "agent", ["viewTickets"]).status_code == 200


def test_superadmin_locked(client, api):
    assert _put(client, api.staff("sam.superadmin"), "superadmin", ["viewTickets"]).status_code == 422


def test_staff_list_scoped(client, api):
    roles = lambda who: {s["role"] for s in client.get("/api/admin/staff", headers=api.staff(who)).json() if s["can_manage"]}
    assert roles("sam.superadmin") == {"agent", "manager", "admin"}
    assert roles("alex.admin") == {"agent", "manager"}
    assert roles("mia.manager") == {"agent"}
    assert client.get("/api/admin/staff", headers=api.staff("ava.agent")).status_code == 403
    assignable = lambda who: [r["role"] for r in client.get("/api/admin/assignable-roles", headers=api.staff(who)).json()]
    agents = ["agent", "billing_agent", "it_agent", "trust_agent"]
    assert assignable("mia.manager") == agents
    assert assignable("alex.admin") == [*agents, "finance", "manager", "senior_dev"]
    assert assignable("sam.superadmin") == [*agents, "finance", "manager", "senior_dev", "admin"]


def test_manager_staff_actions(client, api, db):
    h = api.staff("mia.manager")
    new = lambda role: client.post("/api/admin/staff", headers=h, json={"email": f"x.{role}@voushify.com", "name": "X", "role": role, "password": PW})
    assert new("manager").status_code == 403
    r = new("agent")
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.patch(f"/api/admin/staff/{sid}", headers=h, json={"role": "manager"}).status_code == 403
    assert client.patch(f"/api/admin/staff/{sid}", headers=h, json={"is_active": False}).status_code == 200
    assert client.patch(f"/api/admin/staff/{sid}", headers=h, json={"password": "AnotherLong123"}).status_code == 200
    alex = _id(db, "alex.admin@voushify.com")
    assert client.patch(f"/api/admin/staff/{alex}", headers=h, json={"is_active": False}).status_code == 403
    mia = _id(db, "mia.manager@voushify.com")
    assert client.patch(f"/api/admin/staff/{mia}", headers=h, json={"is_active": False}).status_code == 400


def test_admin_staff_actions(client, api, db):
    h = api.staff("alex.admin")
    assert client.post("/api/admin/staff", headers=h, json={"email": "y@voushify.com", "name": "Y", "role": "admin", "password": PW}).status_code == 403
    mia = _id(db, "mia.manager@voushify.com")
    assert client.patch(f"/api/admin/staff/{mia}", headers=h, json={"role": "agent"}).status_code == 200
    sam = _id(db, "sam.superadmin@voushify.com")
    assert client.patch(f"/api/admin/staff/{sam}", headers=h, json={"is_active": False}).status_code == 403


def test_agent_changes_nothing(client, api, db):
    h = api.staff("ava.agent")
    ben = _id(db, "ben.agent@voushify.com")
    assert client.patch(f"/api/admin/staff/{ben}", headers=h, json={"is_active": False}).status_code == 403
    assert client.post("/api/admin/staff", headers=h, json={"email": "z@voushify.com", "name": "Z", "role": "agent", "password": PW}).status_code == 403
    assert _put(client, h, "agent", ["viewTickets"]).status_code == 403

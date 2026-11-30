def test_matrix(client, api):
    roles = {r["role"]: set(r["permissions"]) for r in client.get("/api/roles", headers=api.staff("alex.admin")).json()}
    tools = {"useFixTools", "manageBilling", "suspendAccounts", "moderateVoushes"}
    assert roles["agent"] == {"viewTickets", "reply", "resolve", "viewReports"} | tools
    # Managers can reopen, approve and manage categories.
    # Staff and roles remains Admin and Super Admin only.
    assert roles["manager"] == roles["agent"] | {"assign", "reopenTickets", "approveActions", "managerOverview",
                                             "viewHome", "approvePlanChange", "manageCategories"}
    assert roles["admin"] == {"viewTickets", "managerOverview", "manageRoles", "viewHome", "manageCategories",
                              "viewReports", "viewBusinessReport", "approveActions"}
    assert "takeOwnership" not in roles["superadmin"]
    from permissions import ALL_PERMISSIONS
    assert "viewPrivateVouches" in roles["superadmin"] and len(roles["superadmin"]) == len(ALL_PERMISSIONS)


def test_admin_cannot_reply_or_take(client, api):
    ref = api.new_ticket()
    h = api.staff("alex.admin")
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=h).status_code == 403
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=h, json={"body": "hi"}).status_code == 403
    assert client.get(f"/api/staff/tickets/{ref}", headers=h).json()["access"]["mode"] == "view"


def test_agent_must_take_before_working(client, api):
    ref = api.new_ticket()
    h = api.staff("ava.agent")
    assert client.get(f"/api/staff/tickets/{ref}", headers=h).json()["access"]["mode"] == "take"
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=h, json={"body": "hi"}).status_code == 403
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=h).status_code == 200
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=h, json={"body": "hi"}).status_code == 201
    # another agent cannot steal or work on it
    b = api.staff("ben.agent")
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=b).status_code == 409
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=b, json={"status": "resolved", "note": "Sorted this out for you."}).status_code == 403


def test_agent_cannot_assign_overview_or_manage(client, api):
    h = api.staff("ava.agent")
    ref = api.new_ticket()
    assert client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": 1}).status_code == 403
    assert client.get("/api/staff/overview", headers=h).status_code == 403
    assert client.get("/api/admin/staff", headers=h).status_code == 403


def test_manager_assigns_and_sees_overview(client, api, db):
    ref = api.new_ticket()
    h = api.staff("mia.manager")
    ben = db.execute("SELECT id FROM staff WHERE email='ben.agent@voushify.com'").fetchone()["id"]
    t = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": ben}).json()
    assert t["owner_id"] == ben and t["status"] == "in_progress"
    admin = db.execute("SELECT id FROM staff WHERE role='admin'").fetchone()["id"]
    assert client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": admin}).status_code == 422
    ov = client.get("/api/staff/overview", headers=h).json()
    assert ov["total"] >= 1 and "by_status" in ov
    # Staff and roles is not for managers any more (Nov 3)
    assert client.get("/api/admin/staff", headers=h).status_code == 403


def test_staff_management(client, api, db):
    h = api.staff("alex.admin")
    r = client.post("/api/admin/staff", headers=h, json={"email": "new.person@gmail.com", "name": "N", "role": "agent", "password": "LongEnough123"})
    assert r.status_code == 422
    r = client.post("/api/admin/staff", headers=h, json={"email": "new.person@voushify.com", "name": "New", "role": "agent", "password": "LongEnough123"})
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.patch(f"/api/admin/staff/{sid}", headers=h, json={"role": "manager"}).json()["role"] == "manager"
    assert client.patch(f"/api/admin/staff/{sid}", headers=h, json={"role": "superadmin"}).status_code == 403
    assert client.patch(f"/api/admin/staff/{sid}", headers=h, json={"is_active": False}).json()["is_active"] is False
    me = db.execute("SELECT id FROM staff WHERE role='admin'").fetchone()["id"]
    assert client.patch(f"/api/admin/staff/{me}", headers=h, json={"is_active": False}).status_code == 400
    sa = api.staff("sam.superadmin")
    # nobody can give a role at or above their own, not even Super Admin
    assert client.patch(f"/api/admin/staff/{sid}", headers=sa, json={"role": "superadmin", "is_active": True}).status_code == 403
    assert client.patch(f"/api/admin/staff/{sid}", headers=sa, json={"role": "admin", "is_active": True}).status_code == 200


def test_deactivating_owner_frees_tickets(client, api, db):
    ref = api.new_ticket()
    client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff("ava.agent"))
    ava = db.execute("SELECT id FROM staff WHERE email='ava.agent@voushify.com'").fetchone()["id"]
    client.patch(f"/api/admin/staff/{ava}", headers=api.staff("alex.admin"), json={"is_active": False})
    assert db.execute("SELECT owner_id FROM tickets WHERE reference=%s", (ref,)).fetchone()["owner_id"] is None

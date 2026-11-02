from tests.conftest import ALEX, CHRIS, DAN, JORDAN, MORGAN, OLD_PRIYA, PRIYA, RAVI, SAM, TAYLOR, new_ticket, DEMO_PASSWORD


# ---------- Customers tab and endorsement privacy ----------

def test_customer_list_search_and_permission(api):
    d = api.get(ALEX, "/api/staff/customers").json()
    assert d["total"] == 8
    names = [c["name"] for c in d["items"]]
    assert "Priya S." in names and "Alex Garcia" not in names  # staff are not customers
    assert [c["email"] for c in api.get(ALEX, "/api/staff/customers?q=mei").json()["items"]] == ["mei.l@email.com"]
    assert [c["name"] for c in api.get(ALEX, "/api/staff/customers?q=DAN").json()["items"]] == ["Dan K."]
    row = next(c for c in d["items"] if c["email"] == PRIYA)
    assert row["plan"] == "pro" and row["trust_score"] == 78 and row["open_tickets"] == 2 and row["endorsements"] == "6 received \u00b7 2 pending"
    assert api.get(PRIYA, "/api/staff/customers").status_code == 403


def test_customer_detail_hides_private_endorsements_from_everyone_but_super_admin(api):
    uid = api.user_id(PRIYA)
    for who in (ALEX, MORGAN, JORDAN):
        d = api.get(who, f"/api/staff/customers/{uid}").json()
        by = {v["visibility"]: v for v in d["endorsement_list"]}
        assert by["public"]["from"] == "J. Smith" and not by["public"]["hidden"]
        for vis in ("network", "restricted"):
            assert by[vis]["hidden"] and by[vis]["from"] is None and by[vis]["relationship"] is None
        assert "R. Gomez" not in str(d) and "A. Chen" not in str(d)
    d = api.get(TAYLOR, f"/api/staff/customers/{uid}").json()
    assert {v["from"] for v in d["endorsement_list"]} == {"J. Smith", "R. Gomez", "A. Chen"}
    assert [t["id"] for t in d["tickets"]][0] == "OPS-1042" and len(d["tickets"]) == 4
    assert api.get(ALEX, "/api/staff/customers/99999").status_code == 404
    assert api.get(ALEX, f"/api/staff/customers/{api.user_id(ALEX)}").status_code == 404  # a staff id is not a customer


def test_ticket_consent_reveals_private_endorsements_on_that_ticket_only(api, db):
    assert "R. Gomez" not in str(api.get(ALEX, "/api/staff/tickets/OPS-1042").json()["endorsements"])
    db.execute("UPDATE tickets SET endorsement_access_granted = TRUE WHERE ticket_number = 'OPS-1042'")
    d = api.get(ALEX, "/api/staff/tickets/OPS-1042").json()
    assert {v["from"] for v in d["endorsements"]} == {"J. Smith", "R. Gomez", "A. Chen"}
    # the customer's profile in the Customers tab still hides them for an agent
    assert "R. Gomez" not in str(api.get(ALEX, f"/api/staff/customers/{api.user_id(PRIYA)}").json())
    # and the same grant on another ticket does not open Dan's endorsements
    assert "K. Ito" not in str(api.get(ALEX, "/api/staff/tickets/OPS-1035").json()["endorsements"])
    # super admin sees them without consent
    assert "K. Ito" in str(api.get(TAYLOR, "/api/staff/tickets/OPS-1035").json()["endorsements"])


# ---------- plan change ----------

def test_plan_upgrade_and_downgrade_updates_plan_since_and_audit(api, db):
    uid = api.user_id(RAVI)
    r = api.post(MORGAN, f"/api/staff/customers/{uid}/plan", {"plan": "basic"})
    assert r.status_code == 200 and r.json()["plan"] == "basic" and r.json()["plan_since"]
    row = db.execute("SELECT plan_tier::text AS p, subscription_status::text AS s, plan_since > now() - interval '1 minute' AS fresh FROM users WHERE id = %s", (uid,)).fetchone()
    assert row == {"p": "basic", "s": "active", "fresh": True}
    # the customer's own category list follows the new plan
    assert len(api.get(RAVI, "/api/ticket-categories").json()) == 2
    api.post(TAYLOR, f"/api/staff/customers/{uid}/plan", {"plan": "pro"})
    assert len(api.get(RAVI, "/api/ticket-categories").json()) == 3
    r = api.post(MORGAN, f"/api/staff/customers/{uid}/plan", {"plan": "free"})
    assert r.json()["plan"] == "free"
    assert db.execute("SELECT subscription_status::text AS s FROM users WHERE id = %s", (uid,)).fetchone()["s"] == "none"
    assert api.post(RAVI, "/api/tickets", {"category": "Platform availability", "subject": "x", "description": "help me"}).status_code == 403
    log = [a["summary"] for a in api.get(JORDAN, "/api/admin/audit").json()["items"]]
    assert log[:3] == ["Downgraded Ravi M. from Pro to Free.", "Upgraded Ravi M. from Basic to Pro.", "Upgraded Ravi M. from Free to Basic."]


def test_plan_change_is_permission_checked_and_validated(api, db):
    uid = api.user_id(PRIYA)
    for who in (ALEX, SAM, PRIYA):
        assert api.post(who, f"/api/staff/customers/{uid}/plan", {"plan": "free"}).status_code == 403
    assert db.execute("SELECT plan_tier::text AS p FROM users WHERE id = %s", (uid,)).fetchone()["p"] == "pro"
    assert api.post(MORGAN, f"/api/staff/customers/{uid}/plan", {"plan": "platinum"}).status_code == 422
    assert api.post(MORGAN, f"/api/staff/customers/{api.user_id(ALEX)}/plan", {"plan": "pro"}).status_code == 404
    same = api.post(MORGAN, f"/api/staff/customers/{uid}/plan", {"plan": "pro"})
    assert same.status_code == 200
    assert api.get(JORDAN, "/api/admin/audit").json()["total"] == 0  # no change, no audit line


# ---------- merge ----------

def test_merge_moves_tickets_records_audit_and_deactivates_duplicate(api, db):
    old = api.user_id(OLD_PRIYA)
    t = new_ticket(api, email=OLD_PRIYA, category="Billing", subject="From the old account")
    api.post(OLD_PRIYA, f"/api/tickets/{t['id']}/messages", {"body": "another message"})
    keep = api.user_id(PRIYA)
    r = api.post(MORGAN, f"/api/staff/customers/{old}/merge", {"into_id": keep})
    assert r.status_code == 200, r.text
    assert r.json()["moved_tickets"] == 1 and r.json()["into"]["endorsements"] == "7 received \u00b7 2 pending"
    mine = {x["id"] for x in api.get(PRIYA, "/api/tickets").json()["items"]}
    assert t["id"] in mine and len(mine) == 5
    assert api.get(PRIYA, f"/api/tickets/{t['id']}").status_code == 200
    # messages now belong to the kept account too
    assert db.execute("SELECT count(*) AS n FROM ticket_messages WHERE sender_id = %s", (old,)).fetchone()["n"] == 0
    dup = db.execute("SELECT is_active, merged_into, hashed_password FROM users WHERE id = %s", (old,)).fetchone()
    assert dup == {"is_active": False, "merged_into": keep, "hashed_password": None}
    assert db.execute("SELECT count(*) AS n FROM endorsements WHERE user_id = %s", (old,)).fetchone()["n"] == 0
    # the duplicate cannot sign in or use the API any more
    from fastapi.testclient import TestClient
    from main import app

    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": OLD_PRIYA, "password": DEMO_PASSWORD}).status_code == 401
    assert api.get(OLD_PRIYA, "/api/tickets").status_code == 401
    # staff can see the move on the ticket, the customer cannot
    staff = api.get(ALEX, f"/api/staff/tickets/{t['id']}").json()
    assert any("when two accounts were merged" in m["body"] for m in staff["messages"])
    assert not any("merged" in m["body"] for m in api.get(PRIYA, f"/api/tickets/{t['id']}").json()["messages"])
    log = api.get(JORDAN, "/api/admin/audit").json()["items"][0]
    assert log["action"] == "accounts_merged" and log["actor"] == "Morgan Lee" and "priya.old@email.com into priya@email.com" in log["summary"]
    listed = api.get(ALEX, "/api/staff/customers").json()["items"]
    assert OLD_PRIYA not in [c["email"] for c in listed]
    assert OLD_PRIYA in [c["email"] for c in api.get(ALEX, "/api/staff/customers?include_inactive=true").json()["items"]]


def test_merge_permission_is_manager_and_above_only(api, db):
    old, keep = api.user_id(OLD_PRIYA), api.user_id(PRIYA)
    for who in (ALEX, SAM, CHRIS, PRIYA, DAN):
        assert api.post(who, f"/api/staff/customers/{old}/merge", {"into_id": keep}).status_code == 403, who
    assert db.execute("SELECT is_active FROM users WHERE id = %s", (old,)).fetchone()["is_active"] is True
    assert api.post(JORDAN, f"/api/staff/customers/{old}/merge", {"into_id": keep}).status_code == 200  # Admin is above Manager


def test_merge_validation(api):
    old, keep = api.user_id(OLD_PRIYA), api.user_id(PRIYA)
    assert api.post(MORGAN, f"/api/staff/customers/{old}/merge", {"into_id": old}).status_code == 422
    assert api.post(MORGAN, f"/api/staff/customers/{old}/merge", {"into_id": 99999}).status_code == 404
    assert api.post(MORGAN, f"/api/staff/customers/{old}/merge", {"into_id": api.user_id(ALEX)}).status_code == 404  # staff are not customers
    assert api.post(MORGAN, f"/api/staff/customers/{api.user_id(ALEX)}/merge", {"into_id": keep}).status_code == 404
    assert api.post(MORGAN, f"/api/staff/customers/{old}/merge", {"into_id": keep}).status_code == 200
    again = api.post(MORGAN, f"/api/staff/customers/{old}/merge", {"into_id": keep})
    assert again.status_code == 409
    assert api.post(MORGAN, f"/api/staff/customers/{keep}/merge", {"into_id": old}).status_code == 409  # target inactive


# ---------- employees, permissions, audit ----------

def test_admin_lists_all_employees_agents_cannot(api):
    d = api.get(JORDAN, "/api/admin/employees").json()["items"]
    assert {e["name"]: e["role_label"] for e in d} == {
        "Alex Garcia": "Agent", "Sam Patel": "Agent", "Chris Wong": "Agent", "Morgan Lee": "Manager",
        "Jordan Park": "Admin", "Taylor Reed": "Super Admin",
    }
    assert next(e for e in d if e["name"] == "Jordan Park")["is_you"]
    for who in (ALEX, MORGAN, PRIYA):
        assert api.get(who, "/api/admin/employees").status_code == 403


def test_admin_can_manage_agents_and_managers_only(api, db):
    chris, morgan, jordan, taylor = (api.user_id(x) for x in (CHRIS, MORGAN, JORDAN, TAYLOR))
    r = api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Manager"})
    assert r.status_code == 200 and r.json()["role"] == "manager"
    assert api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Agent"}).json()["role"] == "agent"
    assert api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Admin"}).status_code == 403
    assert api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Super Admin"}).status_code == 403
    assert api.patch(JORDAN, f"/api/admin/employees/{taylor}", {"active": False}).status_code == 403
    assert api.patch(JORDAN, f"/api/admin/employees/{jordan}", {"role": "Agent"}).status_code == 403  # not yourself
    assert api.patch(JORDAN, f"/api/admin/employees/{morgan}", {"active": False}).status_code == 200
    assert api.patch(JORDAN, "/api/admin/employees/99999", {"active": False}).status_code == 404
    assert api.patch(JORDAN, f"/api/admin/employees/{chris}", {}).status_code == 422
    assert api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Wizard"}).status_code == 422
    for who in (ALEX, MORGAN):
        assert api.patch(who, f"/api/admin/employees/{chris}", {"active": False}).status_code == 403


def test_super_admin_manages_everyone_but_not_themselves(api):
    jordan, taylor = api.user_id(JORDAN), api.user_id(TAYLOR)
    assert api.patch(TAYLOR, f"/api/admin/employees/{jordan}", {"role": "Super Admin"}).json()["role_label"] == "Super Admin"
    assert api.patch(TAYLOR, f"/api/admin/employees/{taylor}", {"role": "Agent"}).status_code == 403


def test_deactivated_employee_loses_access_immediately(api):
    chris = api.user_id(CHRIS)
    assert api.get(CHRIS, "/api/staff/tickets").status_code == 200
    api.patch(JORDAN, f"/api/admin/employees/{chris}", {"active": False})
    assert api.get(CHRIS, "/api/staff/tickets").status_code == 403  # token still valid, but no active team role
    assert "Chris Wong" not in [e["name"] for e in api.get(ALEX, "/api/staff/employees").json()["items"]]
    api.patch(JORDAN, f"/api/admin/employees/{chris}", {"active": True})
    assert api.get(CHRIS, "/api/staff/tickets").status_code == 200


def test_role_change_takes_effect_on_next_request(api):
    chris = api.user_id(CHRIS)
    assert api.get(CHRIS, "/api/staff/overview").status_code == 403
    api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Manager"})
    assert api.get(CHRIS, "/api/staff/overview").status_code == 200
    me = api.get(CHRIS, "/api/auth/me").json()
    assert me["role"] == "manager" and "assign" in me["permissions"]


def test_default_permission_matrix_matches_the_frontend_and_the_constant(api):
    from permissions import DEFAULT_PERMISSIONS

    d = api.get(JORDAN, "/api/admin/permissions").json()
    stored = {r["role"]: set(r["permissions"]) for r in d["roles"]}
    assert stored == {k: set(v) for k, v in DEFAULT_PERMISSIONS.items()}
    assert stored["agent"] >= {"viewTickets", "takeOwnership", "reply", "resolve"}
    assert {"assign", "managerOverview", "viewHome"} <= stored["manager"]
    assert stored["admin"] >= {"viewTickets", "managerOverview", "manageRoles", "viewHome"}
    assert not stored["admin"] & {"reply", "resolve", "takeOwnership", "assign"}
    assert set(d["all_permissions"]) == stored["superadmin"]
    assert d["can_edit"] is False
    assert api.get(TAYLOR, "/api/admin/permissions").json()["can_edit"] is True


def matrix_with(api, who, role, perm, granted):
    cur = {r["role"]: r["permissions"] for r in api.get(who, "/api/admin/permissions").json()["roles"]}
    perms = set(cur[role])
    (perms.add if granted else perms.discard)(perm)
    cur[role] = sorted(perms)
    return cur


def test_only_super_admin_edits_matrix_and_it_takes_effect_and_is_audited(api):
    body = {"matrix": matrix_with(api, TAYLOR, "agent", "resolve", False)}
    for who in (JORDAN, MORGAN, ALEX):
        assert api.put(who, "/api/admin/permissions", body).status_code == 403
    assert api.post(ALEX, "/api/staff/tickets/OPS-1042/resolve", {"resolution": "x"}).status_code in (200,)  # still allowed before the edit
    api.get(TAYLOR, "/api/admin/permissions")
    # Edit: take resolve away from agents
    r = api.put(TAYLOR, "/api/admin/permissions", body)
    assert r.status_code == 200
    assert "resolve" not in next(x for x in r.json()["roles"] if x["role"] == "agent")["permissions"]
    assert api.post(ALEX, "/api/staff/tickets/OPS-1040/resolve", {"resolution": "x"}).status_code == 403
    assert api.post(ALEX, "/api/staff/tickets/OPS-1040/messages", {"body": "reply still works", "kind": "public"}).status_code == 201
    log = api.get(TAYLOR, "/api/admin/audit").json()["items"]
    assert log[0]["summary"] == 'Removed "resolve" from Agent.' and log[0]["actor"] == "Taylor Reed"
    # grant it again
    body2 = {"matrix": matrix_with(api, TAYLOR, "agent", "resolve", True)}
    api.put(TAYLOR, "/api/admin/permissions", body2)
    assert api.post(ALEX, "/api/staff/tickets/OPS-1040/resolve", {"resolution": "fixed"}).status_code == 200
    assert api.get(TAYLOR, "/api/admin/audit").json()["items"][0]["summary"] == 'Granted "resolve" to Agent.'


def test_matrix_validation_and_super_admin_cannot_lose_matrix_permission(api):
    cur = {r["role"]: r["permissions"] for r in api.get(TAYLOR, "/api/admin/permissions").json()["roles"]}
    bad = dict(cur, agent=cur["agent"] + ["launchRockets"])
    assert api.put(TAYLOR, "/api/admin/permissions", {"matrix": bad}).status_code == 422
    locked = dict(cur, superadmin=[p for p in cur["superadmin"] if p != "managePermissions"])
    r = api.put(TAYLOR, "/api/admin/permissions", {"matrix": locked})
    assert r.status_code == 422 and "always keeps" in r.json()["detail"]
    assert api.put(TAYLOR, "/api/admin/permissions", {"matrix": {"wizard": []}}).status_code == 422
    # a failed edit changes nothing
    assert {r["role"]: r["permissions"] for r in api.get(TAYLOR, "/api/admin/permissions").json()["roles"]} == cur


def test_audit_log_records_role_active_permission_plan_and_merge(api):
    chris, ravi = api.user_id(CHRIS), api.user_id(RAVI)
    api.patch(JORDAN, f"/api/admin/employees/{chris}", {"role": "Manager"})
    api.patch(JORDAN, f"/api/admin/employees/{chris}", {"active": False})
    api.patch(JORDAN, f"/api/admin/employees/{chris}", {"active": True})
    api.put(TAYLOR, "/api/admin/permissions", {"matrix": matrix_with(api, TAYLOR, "manager", "viewHome", False)})
    api.post(MORGAN, f"/api/staff/customers/{ravi}/plan", {"plan": "pro"})
    api.post(MORGAN, f"/api/staff/customers/{api.user_id(OLD_PRIYA)}/merge", {"into_id": api.user_id(PRIYA)})
    d = api.get(JORDAN, "/api/admin/audit").json()
    assert [a["action"] for a in d["items"]][::-1] == [
        "role_changed", "employee_deactivated", "employee_activated", "permission_removed", "plan_changed", "accounts_merged",
    ]
    assert d["total"] == 6
    assert d["items"][-1]["summary"] == "Changed Chris Wong from Agent to Manager."
    assert api.get(ALEX, "/api/admin/audit").status_code == 403
    assert len(api.get(JORDAN, "/api/admin/audit?limit=2").json()["items"]) == 2

"""Nov 3 meeting: approval flow and new statuses, custom roles, reopen by managers only, category filter,
reported voushes as tickets, company report on Home with CSV, mock Voushify served by the backend."""
from datetime import date

import pytest

from mock_voushify import app as mock


def _take(client, api, ref, who="ava.agent"):
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff(who)).status_code == 200


def _run(client, api, ref, key, values, who):
    return client.post(f"/api/staff/tickets/{ref}/fix-tools/{key}", headers=api.staff(who),
                       json={"values": values, "reason": "Customer asked for it"})


def _detail(client, api, ref, who="mia.manager"):
    return client.get(f"/api/staff/tickets/{ref}", headers=api.staff(who)).json()


# ---- approval flow --------------------------------------------------------------------------

def test_agent_refund_needs_manager_approval(client, api):
    ref = api.new_ticket(topic="billing")
    _take(client, api, ref)
    tools = client.get(f"/api/staff/tickets/{ref}/fix-tools", headers=api.staff("ava.agent")).json()
    refund = next(t for t in tools["suggested"] if t["key"] == "refund")
    assert refund["needs_approval"] is True
    r = _run(client, api, ref, "refund", {"amount": "25"}, "ava.agent")
    assert r.status_code == 200 and r.json()["requested"] is True
    assert mock.REFUNDS == []  # nothing happened yet
    d = _detail(client, api, ref)
    assert d["status"] == "request_sent" and d["status_label"] == "Request sent"
    assert d["approval"]["status"] == "pending" and d["approval"]["tool"] == "refund"
    # a second request on the same ticket waits
    assert _run(client, api, ref, "change_plan", {"plan": "basic"}, "ava.agent").status_code == 409

    lst = client.get("/api/staff/approvals", headers=api.staff("mia.manager")).json()
    assert lst["pending"] == 1
    rid = lst["items"][0]["id"]
    assert client.get("/api/staff/approvals", headers=api.staff("ava.agent")).status_code == 403
    assert client.post(f"/api/staff/approvals/{rid}/approve", headers=api.staff("mia.manager"), json={}).status_code == 200
    assert _detail(client, api, ref)["status"] == "accepted"
    assert mock.REFUNDS == []

    r = client.post(f"/api/staff/tickets/{ref}/approval/run", headers=api.staff("ava.agent"))
    assert r.status_code == 200, r.text
    assert len(mock.REFUNDS) == 1 and mock.REFUNDS[0]["amount"] == 25
    d = _detail(client, api, ref)
    assert d["status"] == "completed" and d["approval"]["status"] == "completed"
    kinds = [e["kind"] for e in d["timeline"] if e["type"] == "event"]
    assert {"approval_requested", "approval_accepted", "approval_completed", "fix_tool_used"} <= set(kinds)
    # the customer just sees "in progress"
    mine = client.get(f"/api/customer/tickets/{ref}", headers=api.customer()).json()
    assert mine["status"] == "in_progress"


def test_decline_and_own_request(client, api, db):
    ref = api.new_ticket(topic="account_login")
    _take(client, api, ref)
    assert _run(client, api, ref, "set_account_status", {}, "ava.agent").json()["requested"] is True
    rid = db.execute("SELECT id FROM action_requests").fetchone()["id"]
    m = api.staff("mia.manager")
    assert client.post(f"/api/staff/approvals/{rid}/decline", headers=m, json={}).status_code == 422  # needs a reason
    assert client.post(f"/api/staff/approvals/{rid}/decline", headers=m, json={"note": "Not spam"}).status_code == 200
    assert _detail(client, api, ref)["status"] == "declined"
    assert mock.USERS["u_1001"]["account_status"] == "active"
    assert client.post(f"/api/staff/tickets/{ref}/approval/run", headers=api.staff("ava.agent")).status_code == 409


def test_manager_runs_sensitive_tool_directly(client, api):
    ref = api.new_ticket(topic="billing_plan")
    r = _run(client, api, ref, "change_plan", {"plan": "basic"}, "mia.manager")
    assert r.status_code == 200 and "requested" not in r.json()
    assert mock.USERS["u_1001"]["plan"] == "basic"


def test_approval_statuses_are_not_manual(client, api):
    ref = api.new_ticket()
    _take(client, api, ref)
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=api.staff("ava.agent"), json={"status": "accepted"})
    assert r.status_code == 422


# ---- reopen, take ownership, category filter ---------------------------------------------------

def test_only_managers_reopen(client, api):
    ref = api.new_ticket()
    _take(client, api, ref)
    a = api.staff("ava.agent")
    client.post(f"/api/staff/tickets/{ref}/status", headers=a, json={"status": "resolved", "note": "Sorted this out for you."})
    assert _detail(client, api, ref, "ava.agent")["access"]["can_reopen"] is False
    assert _detail(client, api, ref, "mia.manager")["access"]["can_reopen"] is True
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=a, json={"status": "open"}).status_code == 403
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=api.staff("mia.manager"),
                       json={"status": "in_progress"}).status_code == 200


def test_take_ownership_permission_is_gone(client, api):
    perms = client.get("/api/auth/me", headers=api.staff("sam.superadmin")).json()["permissions"]
    assert "takeOwnership" not in perms


def test_category_filter(client, api):
    h = api.staff("mia.manager")
    n = lambda q: client.get(f"/api/staff/tickets?{q}", headers=h).json()["total"]
    before = {q: n(q) for q in ("topic=billing", "topic=billing,account_login", "group=Payment and billing")}
    api.new_ticket(topic="billing")
    api.new_ticket(topic="billing_plan")
    api.new_ticket(topic="account_login")
    assert n("topic=billing") == before["topic=billing"] + 1
    assert n("topic=billing,account_login") == before["topic=billing,account_login"] + 2
    assert n("group=Payment and billing") == before["group=Payment and billing"] + 2
    assert client.get("/api/staff/tickets?topic=nope", headers=h).status_code == 422


# ---- custom roles ---------------------------------------------------------------------------

def test_predefined_and_new_roles(client, api):
    alex, sam = api.staff("alex.admin"), api.staff("sam.superadmin")
    roles = {r["role"]: r for r in client.get("/api/roles", headers=alex).json()}
    assert {"finance", "senior_dev"} <= set(roles) and "viewBusinessReport" in roles["finance"]["permissions"]
    # only Super Admin adds roles (15 Nov), ticking what the role can do
    assert client.post("/api/admin/roles", headers=alex, json={"label": "Support lead", "permissions": ["viewTickets"]}).status_code == 403
    r = client.post("/api/admin/roles", headers=sam, json={"label": "Support lead",
                                                          "permissions": ["viewTickets", "viewReports"], "handles_tickets": True})
    assert r.status_code == 201 and r.json()["role"] == "support_lead" and r.json()["rank"] == 20
    assert client.post("/api/admin/roles", headers=sam, json={"label": "Boss", "rank": 40}).status_code == 403
    # staff can get the new role; then it cannot be deleted
    s = client.post("/api/admin/staff", headers=sam, json={"email": "lee.lead@voushify.com", "name": "Lee Lead",
                                                           "role": "support_lead", "password": "LongEnough123"})
    assert s.status_code == 201 and s.json()["role_label"] == "Support lead"
    assert client.delete("/api/admin/roles/support_lead", headers=alex).status_code == 403
    assert client.delete("/api/admin/roles/support_lead", headers=sam).status_code == 409
    assert client.delete("/api/admin/roles/agent", headers=sam).status_code == 422
    # the new role signs in with its permissions; new permissions plug in through the matrix
    me = client.post("/api/auth/login", json={"email": "lee.lead@voushify.com", "password": "LongEnough123"}).json()
    assert set(me["staff"]["permissions"]) == {"viewTickets", "viewReports"}
    m = client.get("/api/staff/role-permissions", headers=sam).json()
    assert {p["key"] for p in m["permission_info"]} == set(m["permissions"])


# ---- reported voushes become tickets ----------------------------------------------------------

def test_reported_voushes_become_tickets(client, api, monkeypatch):
    import reported_tickets
    from config import settings

    monkeypatch.setattr(settings, "reported_voush_tickets", True)
    made = client.post("/api/staff/reported-voushes/sync", headers=api.staff("mia.manager")).json()["created"]
    assert len(made) == 3
    again = client.post("/api/staff/reported-voushes/sync", headers=api.staff("mia.manager")).json()["created"]
    assert again == []
    lst = client.get("/api/staff/tickets?source=reported_voush", headers=api.staff("mia.manager")).json()
    assert lst["total"] == 3 and all(t["topic"] == "sharing_reports" for t in lst["items"])
    # the voushee never sees them
    mine = client.get("/api/customer/tickets", headers=api.customer("u_1001")).json()["items"]
    assert not {t["reference"] for t in mine} & set(made)
    assert client.get(f"/api/customer/tickets/{made[0]}", headers=api.customer("u_1001")).status_code == 404
    # nobody to reply to: internal notes only
    ref = made[0]
    m = api.staff("mia.manager")
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=m, json={"body": "hi"}).status_code == 422
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=m, json={"body": "looks fine", "internal": True}).status_code == 201
    reported_tickets._last_sync = 0.0


# ---- company report on Home -----------------------------------------------------------------

def test_business_report_admins_only(client, api):
    assert client.get("/api/staff/business/summary", headers=api.staff("mia.manager")).status_code == 403
    assert client.get("/api/staff/business/summary", headers=api.staff("ava.agent")).status_code == 403
    r = client.get("/api/staff/business/summary?period=wtd", headers=api.staff("alex.admin"))
    assert r.status_code == 200, r.text
    d = r.json()
    keys = {k["key"]: k for k in d["kpis"]}
    assert {"paying_users", "monthly_run_rate", "active_users", "free_users"} <= set(keys)
    assert keys["monthly_run_rate"]["value"] > 0 and set(d["by_plan"]) == {"free", "basic", "pro", "premium"}
    assert len(d["daily"]) == date.fromisoformat(d["date_to"]).weekday() + 1


@pytest.mark.parametrize("period", ["today", "wtd", "mtd", "last7", "last30"])
def test_business_periods(client, api, period):
    d = client.get(f"/api/staff/business/summary?period={period}", headers=api.staff("sam.superadmin")).json()
    n = (date.fromisoformat(d["date_to"]) - date.fromisoformat(d["date_from"])).days + 1
    assert len(d["daily"]) == n
    assert {"today": 1, "last7": 7, "last30": 30}.get(period, n) == n


def test_business_csv(client, api):
    h = api.staff("alex.admin")
    s = client.get("/api/staff/business/export.csv?period=mtd&kind=summary", headers=h)
    assert s.status_code == 200 and "Paying users" in s.text and "text/csv" in s.headers["content-type"]
    d = client.get("/api/staff/business/export.csv?period=last7&kind=detailed", headers=h)
    lines = d.text.strip().splitlines()
    assert lines[1].startswith("Date,Active users") and len(lines) == 2 + 7


def test_period_ranges():
    from routes.business import period_range
    wed = date(2026, 11, 18)
    assert period_range("wtd", wed)[:2] == (date(2026, 11, 16), wed)
    assert period_range("mtd", wed)[:2] == (date(2026, 11, 1), wed)
    assert period_range("mtd", wed)[2:] == (date(2026, 10, 1), date(2026, 10, 18))
    assert period_range("last7", wed)[2:] == (date(2026, 11, 5), date(2026, 11, 11))


# ---- one backend is enough (no second server on port 8100) -----------------------------------

def test_mock_voushify_served_by_backend(client):
    r = client.get("/mock-voushify/mock/login")
    assert r.status_code == 200 and "Maya Patel" in r.text and 'href="login/u_1001"' in r.text
    r = client.get("/mock-voushify/mock/login/u_1001", follow_redirects=False)
    assert r.status_code == 307 and "/support/handoff?token=" in r.headers["location"]
    token = r.headers["location"].split("token=")[1]
    assert client.post("/api/customer/session", json={"token": token}).status_code == 200

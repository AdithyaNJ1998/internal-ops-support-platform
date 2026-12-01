"""The rest of Reda's 27 Oct asks: thumbs rating, auto-resolve after 5 days, reports + CSV,
Upgrade to Pro approval, and the dev-only test tools."""
import csv
import io

from mock_voushify import app as mock


def _resolve(client, api, ref, who="sam.superadmin"):
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=api.staff(who), json={"status": "resolved", "note": "Sorted this out for you."}).status_code == 200


# ---- rating -------------------------------------------------------------------------------------

def test_rating_only_when_resolved_and_cleared_on_reopen(client, api):
    ref = api.new_ticket()
    url = f"/api/customer/tickets/{ref}/rating"
    assert client.post(url, headers=api.customer(), json={"rating": "up"}).status_code == 409
    _resolve(client, api, ref)
    r = client.post(url, headers=api.customer(), json={"rating": "down", "comment": "Still broken"})
    assert r.status_code == 200 and r.json()["rating"] == "down" and r.json()["rating_comment"] == "Still broken"
    assert client.post(url, headers=api.customer(), json={"rating": "meh"}).status_code == 422
    staff_view = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("sam.superadmin")).json()
    assert staff_view["rating"] == "down" and any(e.get("kind") == "rated" for e in staff_view["timeline"])
    client.post(f"/api/customer/tickets/{ref}/reopen", headers=api.customer())
    assert client.get(f"/api/customer/tickets/{ref}", headers=api.customer()).json()["rating"] is None


def test_other_customer_cannot_rate(client, api):
    ref = api.new_ticket()
    _resolve(client, api, ref)
    assert client.post(f"/api/customer/tickets/{ref}/rating", headers=api.customer("u_1002"), json={"rating": "up"}).status_code == 404


# ---- auto-resolve -------------------------------------------------------------------------------

def test_auto_resolve_after_five_days_waiting(client, api, db):
    from database import transaction
    from tickets import auto_resolve_stale
    old, fresh_ref, replied = api.new_ticket(), api.new_ticket(), api.new_ticket()
    h = api.staff("sam.superadmin")
    for ref in (old, fresh_ref, replied):
        assert client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "waiting_on_user"}).status_code == 200
    db.execute("UPDATE ticket_events SET created_at = now() - interval '6 days' WHERE ticket_id IN "
               "(SELECT id FROM tickets WHERE reference IN (%s, %s))", (old, replied))
    client.post(f"/api/customer/tickets/{replied}/messages", headers=api.customer(), json={"body": "Here you go"})
    with transaction() as conn:
        assert auto_resolve_stale(conn) == [old]
    d = client.get(f"/api/staff/tickets/{old}", headers=h).json()
    assert d["status"] == "resolved" and any(e.get("kind") == "auto_resolved" for e in d["timeline"])
    assert client.get(f"/api/staff/tickets/{fresh_ref}", headers=h).json()["status"] == "waiting_on_user"
    assert client.get(f"/api/staff/tickets/{replied}", headers=h).json()["status"] == "in_progress"


# ---- reports ------------------------------------------------------------------------------------

def test_reports_by_agent_and_category(client, api):
    ref = api.new_ticket(topic="billing")
    _resolve(client, api, ref, "mia.manager")
    client.post(f"/api/customer/tickets/{ref}/rating", headers=api.customer(), json={"rating": "up"})
    d = client.get("/api/staff/reports", headers=api.staff("ava.agent")).json()
    mia = next(a for a in d["by_agent"] if a["name"] == "Mia Manager")
    assert (mia["resolved"], mia["thumbs_up"], mia["satisfaction"]) == (1, 1, 100)
    assert mia["role"] == "manager" and mia["role_label"] == "Manager"
    billing = next(c for c in d["by_category"] if c["key"] == "billing")
    assert billing["created"] >= 1 and (billing["resolved"], billing["thumbs_up"]) == (1, 1)
    assert d["can_export"] is False
    assert client.get("/api/staff/reports?date_from=2026-02-01&date_to=2026-01-01", headers=api.staff("ava.agent")).status_code == 422


def test_reports_role_label_for_agent_types(client, api, db):
    db.execute("UPDATE staff SET role = 'it_agent' WHERE email = 'ava.agent@voushify.com'")
    d = client.get("/api/staff/reports", headers=api.staff("mia.manager")).json()
    ava = next(a for a in d["by_agent"] if a["name"] == "Ava Agent")
    assert ava["role"] == "it_agent" and ava["role_label"] == "IT agent"


def test_reports_permission_and_csv(client, api, db):
    db.execute("DELETE FROM role_permissions WHERE role = 'agent' AND permission = 'viewReports'")
    import permissions
    permissions.invalidate()
    assert client.get("/api/staff/reports", headers=api.staff("ava.agent")).status_code == 403
    assert client.get("/api/staff/reports/export.csv?group=agent", headers=api.staff("mia.manager")).status_code == 403
    for group, col in (("agent", "Staff member"), ("category", "Category")):
        r = client.get(f"/api/staff/reports/export.csv?group={group}", headers=api.staff("sam.superadmin"))
        assert r.status_code == 200 and f"report-by-{group}" in r.headers["content-disposition"]
        header = next(csv.reader(io.StringIO(r.text)))
        assert col in header and "Avg time to resolve" in header
        assert "Avg hours to resolve" not in header


# ---- Upgrade to Pro -----------------------------------------------------------------------------

def test_upgrade_request_approved_changes_plan(client, api):
    c = api.customer("u_1002")  # Leo, basic
    assert client.get("/api/customer/plan", headers=c).json()["can_request_upgrade"] is True
    r = client.post("/api/customer/plan-requests", headers=c, json={"note": "Need network voushes"})
    assert r.status_code == 201 and r.json()["latest_request"]["status"] == "pending"
    assert client.post("/api/customer/plan-requests", headers=c, json={}).status_code == 409
    assert client.get("/api/staff/plan-requests", headers=api.staff("ava.agent")).status_code == 403
    lst = client.get("/api/staff/plan-requests", headers=api.staff("mia.manager")).json()
    assert lst["pending"] == 1 and lst["items"][0]["customer_name"] == "Leo Martins"
    rid = lst["items"][0]["id"]
    ok = client.post(f"/api/staff/plan-requests/{rid}/approve", headers=api.staff("mia.manager"), json={})
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["decided_by"] == "Mia Manager"
    assert mock.USERS["u_1002"]["plan"] == "pro"
    assert client.post(f"/api/staff/plan-requests/{rid}/decline", headers=api.staff("mia.manager"), json={"note": "too late"}).status_code == 409
    me = client.get("/api/customer/plan", headers=c).json()
    assert me["plan"] == "pro" and me["can_request_upgrade"] is False


def test_upgrade_declined_keeps_plan_and_pro_cannot_ask(client, api):
    assert client.post("/api/customer/plan-requests", headers=api.customer("u_1001"), json={}).status_code == 409  # Maya is pro
    client.post("/api/customer/plan-requests", headers=api.customer("u_1004"), json={})
    rid = client.get("/api/staff/plan-requests", headers=api.staff("mia.manager")).json()["items"][0]["id"]
    assert client.post(f"/api/staff/plan-requests/{rid}/decline", headers=api.staff("mia.manager"), json={}).status_code == 422
    r = client.post(f"/api/staff/plan-requests/{rid}/decline", headers=api.staff("mia.manager"), json={"note": "Account suspended"})
    assert r.json()["status"] == "declined" and mock.USERS["u_1004"]["plan"] == "free"
    me = client.get("/api/customer/plan", headers=api.customer("u_1004")).json()
    assert me["latest_request"]["decision_note"] == "Account suspended" and me["can_request_upgrade"] is True


# ---- dev test tools -----------------------------------------------------------------------------

def test_dev_tools_super_admin_only(client, api):
    assert client.get("/api/dev/status", headers=api.staff("mia.manager")).json()["enabled"] is False
    assert client.post("/api/dev/auto-resolve", headers=api.staff("mia.manager")).status_code == 403
    h = api.staff("sam.superadmin")
    assert client.get("/api/dev/status", headers=h).json()["enabled"] is True
    t = client.post("/api/dev/tickets", headers=h, json={"user_id": "u_1003", "topic": "billing",
                                                          "subject": "Test ticket", "description": "Made by the test tools"})
    assert t.status_code == 201 and t.json()["customer_name"] == "Sara Kim"
    ref = t.json()["reference"]
    aged = client.post(f"/api/dev/tickets/{ref}/age", headers=h, json={"days": 10}).json()
    assert aged["created_at"] < t.json()["created_at"]
    pulled = client.get("/api/dev/customers/u_1003", headers=h).json()
    assert pulled["voushify_record"]["email"] == "sara.kim@example.com" and ref in [x["reference"] for x in pulled["tickets"]]
    assert client.post("/api/dev/reset-demo", headers=h, json={"confirm": "yes"}).status_code == 422
    assert client.post("/api/dev/reset-demo", headers=h, json={"confirm": "RESET"}).json()["tickets"] >= 1


def test_dev_tools_off_outside_dev(client, api, monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "env", "production")
    assert client.post("/api/dev/auto-resolve", headers=api.staff("sam.superadmin")).status_code == 404


def test_demo_ticket_pack_covers_every_case(client, api, db):
    """db/012 (the extra demo tickets) loads cleanly, once, and has something for every screen."""
    from pathlib import Path
    pack = (Path(__file__).resolve().parent.parent / "db" / "012_demo_ticket_pack.sql").read_text()
    before = db.execute("SELECT count(*) AS n FROM tickets").fetchone()["n"]
    db.execute(pack)
    db.execute(pack)  # second run does nothing
    n = db.execute("SELECT count(*) AS n FROM tickets").fetchone()["n"] - before
    assert n >= 40
    statuses = {r["status"] for r in db.execute("SELECT DISTINCT status FROM tickets")}
    assert statuses == {"open", "in_progress", "waiting_on_user", "resolved"}
    active = {r["key"] for r in db.execute("SELECT key FROM ticket_categories WHERE is_active")}
    used = {r["topic"] for r in db.execute("SELECT DISTINCT topic FROM tickets")}
    assert active <= used
    row = db.execute("SELECT count(*) FILTER (WHERE rating = 1) AS up, count(*) FILTER (WHERE rating = -1) AS down, "
                     "count(*) FILTER (WHERE escalated) AS esc, count(*) FILTER (WHERE reopen_count = 2) AS twice, "
                     "count(DISTINCT customer_user_id) AS customers, "
                     "count(*) FILTER (WHERE created_at < now() - interval '1 year') AS old FROM tickets").fetchone()
    assert row["up"] > 0 and row["down"] > 0 and row["esc"] == 1 and row["twice"] == 1 and row["customers"] == 9 and row["old"] > 0
    assert db.execute("SELECT count(*) AS n FROM plan_change_requests WHERE status = 'pending'").fetchone()["n"] == 1
    from database import transaction
    from tickets import auto_resolve_stale
    with transaction() as conn:
        assert len(auto_resolve_stale(conn)) == 1  # waiting 6 days; the 4.5-day one stays
    h = api.staff("sam.superadmin")
    rep = client.get("/api/staff/reports", headers=h, params={"date_from": "2025-01-01"}).json()
    assert all("notes" in a and "open_now" in a for a in rep["by_agent"]) and sum(a["open_now"] for a in rep["by_agent"]) > 0
    assert client.get("/api/staff/tickets", headers=h).status_code == 200

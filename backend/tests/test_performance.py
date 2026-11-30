"""Team performance on the Overview page and the Super Admin CSV export."""
import csv
import io


def _resolve(client, api, ref, who):
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=api.staff(who), json={"status": "resolved", "note": "Sorted this out for you."}).status_code == 200


def test_counts_for_this_period(client, api, db):
    ref = api.new_ticket()
    staff = client.get("/api/staff/assignees", headers=api.staff("mia.manager")).json()
    ava = next(s["id"] for s in staff if s["name"] == "Ava Agent")
    assert client.post(f"/api/staff/tickets/{ref}/assign", headers=api.staff("mia.manager"), json={"owner_id": ava}).status_code == 200
    client.post(f"/api/staff/tickets/{ref}/messages", headers=api.staff("ava.agent"), json={"body": "On it"})
    client.post(f"/api/staff/tickets/{ref}/messages", headers=api.staff("ava.agent"), json={"body": "note", "internal": True})
    _resolve(client, api, ref, "ava.agent")
    client.post(f"/api/customer/tickets/{ref}/reopen", headers=api.customer())
    d = client.get("/api/staff/performance?period=day", headers=api.staff("mia.manager")).json()
    a = next(p for p in d["people"] if p["name"] == "Ava Agent")
    # 2 replies: "On it" and the resolution note the customer gets
    assert (a["assigned"], a["resolved"], a["reopened"], a["replies"], a["notes"]) == (1, 1, 1, 2, 1)
    assert a["avg_resolve_hours"] is not None and d["can_export"] is False
    assert {p["role"] for p in d["people"]} <= {"agent", "manager", "superadmin"}


def test_only_overview_roles_see_it(client, api):
    assert client.get("/api/staff/performance", headers=api.staff("ava.agent")).status_code == 403


def test_csv_is_super_admin_only(client, api):
    assert client.get("/api/staff/performance.csv", headers=api.staff("mia.manager")).status_code == 403
    assert client.get("/api/staff/performance?period=week", headers=api.staff("sam.superadmin")).json()["can_export"] is True


def test_csv_has_a_row_per_person_per_period(client, api):
    ref = api.new_ticket()
    _resolve(client, api, ref, "sam.superadmin")
    for period, n in (("day", 30), ("week", 12), ("month", 12), ("quarter", 8), ("year", 3)):
        r = client.get(f"/api/staff/performance.csv?period={period}", headers=api.staff("sam.superadmin"))
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert f"performance-{period}.csv" in r.headers["content-disposition"]
        rows = list(csv.DictReader(io.StringIO(r.text)))
        assert len({x["Period start"] for x in rows}) == n
        assert any(x["Staff member"] == "Sam Superadmin" and x["Tickets resolved"] == "1" for x in rows)
    assert client.get("/api/staff/performance.csv?period=hourly", headers=api.staff("sam.superadmin")).status_code == 422

from tests.conftest import ALEX, JORDAN, MORGAN, PRIYA, TAYLOR


def test_overview_numbers_match_the_data(api, db):
    d = api.get(MORGAN, "/api/staff/overview").json()
    assert d["total_all_time"] == 15
    assert d["open"] == 11 and d["unassigned"] == 3 and d["waiting_on_customer"] == 2
    assert d["by_status"] == {"new": 3, "in_progress": 6, "waiting_on_customer": 2, "resolved": 3, "closed": 1}
    assert d["reopened"] == 1 and d["reopen_rate_pct"] == 25  # 1 of the 4 tickets ever resolved
    assert d["oldest_open"]["id"] == "OPS-1010"
    owners = {o["name"]: o["open"] for o in d["open_by_owner"]}
    assert owners == {"Alex Garcia": 5, "Chris Wong": 0, "Sam Patel": 3, "Morgan Lee": 0}
    types = {t["category"]: t["open"] for t in d["open_by_type"]}
    assert sum(types.values()) == d["open"]
    kinds = {(a["id"], a["kind"]) for a in d["attention"]}
    assert ("OPS-1044", "unassigned") in kinds  # unassigned for 26 hours
    assert d["avg_resolve_hours"] == 36.0  # (24 + 92 + 24 + 4) hours over the 4 resolved demo tickets


def test_overview_and_reports_share_one_average_definition(api, db):
    expected = db.execute(
        "SELECT AVG(EXTRACT(EPOCH FROM (resolved_at - created_at)) / 3600.0) AS h FROM tickets WHERE resolved_at IS NOT NULL"
    ).fetchone()["h"]
    o = api.get(MORGAN, "/api/staff/overview").json()
    r = api.get(MORGAN, "/api/staff/reports").json()
    assert abs(o["avg_resolve_hours"] - float(expected)) < 1e-6
    assert o["avg_resolve_hours"] == r["avg_resolve_hours"]
    assert o["avg_resolve_caption"] == r["avg_resolve_caption"]
    # a new resolution moves both the same way, and closing does not change it
    api.post(ALEX, "/api/staff/tickets/OPS-1042/resolve", {"resolution": "Done."})
    o2 = api.get(MORGAN, "/api/staff/overview").json()["avg_resolve_hours"]
    r2 = api.get(MORGAN, "/api/staff/reports").json()["avg_resolve_hours"]
    assert o2 == r2 and o2 != o["avg_resolve_hours"]
    api.post(ALEX, "/api/staff/tickets/OPS-1042/close")
    assert api.get(MORGAN, "/api/staff/overview").json()["avg_resolve_hours"] == o2


def test_overview_needs_manager_overview_permission(api):
    assert api.get(ALEX, "/api/staff/overview").status_code == 403
    assert api.get(JORDAN, "/api/staff/overview").status_code == 200
    assert api.get(PRIYA, "/api/staff/overview").status_code == 403


def test_reports_by_category_owner_csat_and_days(api, db):
    d = api.get(ALEX, "/api/staff/reports").json()
    assert d["total"] == 15 and d["open"] == 11 and d["resolved"] == 4
    assert {c["name"]: c["total"] for c in d["by_category"]} == {
        "Endorsement / Trust Score": 6, "Billing": 4, "Profile / Network": 5, "Platform availability": 0, "Basic technical issue": 0,
    }
    assert sum(c["total"] for c in d["by_category"]) == d["total"]
    assert {o["name"]: o["total"] for o in d["by_owner"]}["Alex Garcia"] == 7
    assert d["csat"] == {"up": 2, "down": 0, "pct": 100}
    api.post(PRIYA, "/api/tickets/OPS-0987/rating", {"rating": "down"})
    assert api.get(ALEX, "/api/staff/reports").json()["csat"] == {"up": 2, "down": 1, "pct": 67}
    week = api.get(ALEX, "/api/staff/reports?days=7").json()
    assert week["total"] == 12  # OPS-1010, OPS-1015 and OPS-0951 are older than a week
    assert api.get(ALEX, "/api/staff/reports?days=-1").status_code == 422


def test_reports_csv_export(api):
    r = api.get(ALEX, "/api/staff/reports/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert len(lines) == 16 and lines[0].startswith('"Ticket","Created"')
    assert any('"OPS-1042"' in line and '"Alex Garcia"' in line for line in lines)


def test_csv_neutralises_formula_cells(api, db):
    db.execute("UPDATE users SET email = '=cmd@evil.com' WHERE email = %s", (PRIYA,))
    text = api.get(ALEX, "/api/staff/reports/export.csv").text
    assert "'=cmd@evil.com" in text


def test_home_marks_what_is_real_and_what_is_sample(api, db):
    assert api.get(ALEX, "/api/staff/home").status_code == 403
    d = api.get(MORGAN, "/api/staff/home").json()
    m = d["metrics"]
    assert m["total_users"] == {"value": 8, "source": "database"}
    assert m["paid_subscribers"]["value"] == 7 and m["paid_subscribers"]["source"] == "database"
    assert m["monthly_run_rate"]["source"] == "estimate"
    assert m["monthly_run_rate"]["value"] == 6 * 19 + 1 * 9
    assert all(m[k]["source"] == "sample" for k in ("daily_active_users", "endorsement_requests_sent", "avg_minutes_per_visit"))
    assert d["tickets"] == {"open": 11, "unassigned": 3}
    api.post(MORGAN, "/api/staff/customers/%d/plan" % api.user_id("ravi.m@email.com"), {"plan": "pro"})
    assert api.get(MORGAN, "/api/staff/home").json()["metrics"]["paid_subscribers"]["value"] == 8


def test_sales_computed_from_plans_with_sample_parts_flagged(api):
    assert api.get(ALEX, "/api/staff/sales").status_code == 403
    d = api.get(TAYLOR, "/api/staff/sales").json()
    assert {p["plan"]: p["users"] for p in d["plan_mix"]} == {"free": 1, "basic": 1, "pro": 6, "premium": 0}
    assert len(d["monthly_revenue"]) == 6
    assert d["monthly_revenue"][-1]["amount"] == 6 * 19 + 9
    assert d["sources"]["plan_mix"] == "database" and d["sources"]["pipeline"] == "sample" and d["sources"]["monthly_revenue"] == "estimate"

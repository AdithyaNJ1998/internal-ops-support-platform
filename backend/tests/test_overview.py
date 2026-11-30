"""Manager overview figures, computed from the tickets tables."""


def _sid(db, who):
    return db.execute("SELECT id FROM staff WHERE email=%s", (f"{who}@voushify.com",)).fetchone()["id"]


def _resolve(client, api, ref, who, owner_id):
    h = api.staff(who)
    assert client.post(f"/api/staff/tickets/{ref}/assign", headers=api.staff("sam.superadmin"),
                       json={"owner_id": owner_id}).status_code == 200
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."})
    assert r.status_code == 200, r.text


def test_overview_kpis_attention_and_resolved_by(client, api, db):
    db.execute("DELETE FROM tickets")
    ava, mia = _sid(db, "ava.agent"), _sid(db, "mia.manager")
    refs = [api.new_ticket() for _ in range(5)]
    _resolve(client, api, refs[0], "ava.agent", ava)
    _resolve(client, api, refs[1], "ava.agent", ava)
    _resolve(client, api, refs[2], "mia.manager", mia)
    # refs[3]: unassigned for two days; refs[4]: waiting on the customer for three days
    db.execute("UPDATE tickets SET created_at = now() - interval '2 days' WHERE reference=%s", (refs[3],))
    db.execute("UPDATE tickets SET status='waiting_on_user', owner_id=%s, created_at=now() - interval '3 days', "
               "updated_at = now() - interval '3 days' WHERE reference=%s", (ava, refs[4]))
    db.execute("UPDATE tickets SET created_at = resolved_at - interval '10 hours' WHERE reference=%s", (refs[2],))

    ov = client.get("/api/staff/overview", headers=api.staff("mia.manager")).json()
    assert ov["total"] == 5 and ov["open"] == 2 and ov["waiting"] == 1 and ov["unassigned"] == 1
    assert ov["resolved_month"] == 3 and ov["ever_resolved"] == 3
    assert ov["oldest_open"]["reference"] == refs[4]
    reasons = {a["reference"]: a["reason"] for a in ov["needs_attention"]}
    assert reasons == {refs[4]: "waiting", refs[3]: "unassigned"}
    rb = ov["resolved_by"]
    assert [(r["name"], r["resolved_all"], r["resolved_month"]) for r in rb] == [("Ava Agent", 2, 2), ("Mia Manager", 1, 1)]
    assert rb[1]["avg_resolve_hours"] == 10.0


def test_overview_access(client, api):
    assert client.get("/api/staff/overview", headers=api.staff("ava.agent")).status_code == 403
    for who in ("mia.manager", "alex.admin", "sam.superadmin"):
        assert client.get("/api/staff/overview", headers=api.staff(who)).status_code == 200


def test_overview_range_filters_period_figures(client, api, db):
    db.execute("DELETE FROM tickets")
    ava = _sid(db, "ava.agent")
    old, new = api.new_ticket(), api.new_ticket()
    _resolve(client, api, old, "ava.agent", ava)
    _resolve(client, api, new, "ava.agent", ava)
    # `old` was created and resolved 400 days ago: outside every range, still counted in all-time figures.
    db.execute("UPDATE tickets SET created_at = now() - interval '400 days', resolved_at = now() - interval '400 days' "
               "WHERE reference=%s", (old,))
    h = api.staff("mia.manager")
    default = client.get("/api/staff/overview", headers=h).json()
    assert default["range"] == "month"
    for rng in ("today", "week", "month", "quarter", "year"):
        ov = client.get(f"/api/staff/overview?range={rng}", headers=h).json()
        assert ov["range"] == rng
        assert ov["total_month"] == 1 and ov["resolved_month"] == 1 and ov["total"] == 2
        assert [(r["resolved_all"], r["resolved_month"]) for r in ov["resolved_by"]] == [(2, 1)]
    assert client.get("/api/staff/overview?range=decade", headers=h).status_code == 422

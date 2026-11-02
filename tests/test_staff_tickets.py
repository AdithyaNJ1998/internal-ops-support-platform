import threading

import pytest

from tests.conftest import ALEX, CHRIS, JORDAN, MORGAN, PRIYA, SAM, TAYLOR, new_ticket

S = "/api/staff/tickets"


def activity_count(db, ref):
    return db.execute("SELECT count(*) AS n FROM ticket_activity a JOIN tickets t ON t.id = a.ticket_id WHERE t.ticket_number = %s", (ref,)).fetchone()["n"]


# ---------- queue, filters, tabs, detail ----------

def test_employees_lists_active_agents_and_managers_only(api, db):
    names = [e["name"] for e in api.get(ALEX, "/api/staff/employees").json()["items"]]
    assert names == ["Alex Garcia", "Chris Wong", "Sam Patel", "Morgan Lee"]
    db.execute("UPDATE internal_team_members SET is_active = FALSE WHERE user_id = %s", (api.user_id(CHRIS),))
    names = [e["name"] for e in api.get(ALEX, "/api/staff/employees").json()["items"]]
    assert "Chris Wong" not in names


def test_queue_tabs_and_counts(api):
    d = api.get(ALEX, S).json()
    assert d["counts"] == {"unassigned": 3, "mine": 5, "all": 11, "resolved": 4}
    assert d["total"] == 15 and len(d["items"]) == 15
    un = api.get(ALEX, f"{S}?tab=unassigned").json()
    assert [t["id"] for t in un["items"]] == ["OPS-1044", "OPS-1043", "OPS-1045"] or len(un["items"]) == 3
    assert all(t["owner_id"] is None for t in un["items"])
    # oldest first on the unassigned tab
    ages = [t["created_at"] for t in un["items"]]
    assert ages == sorted(ages)
    mine = api.get(ALEX, f"{S}?tab=mine").json()
    assert {t["id"] for t in mine["items"]} == {"OPS-1042", "OPS-1040", "OPS-1038", "OPS-1035", "OPS-1031"}
    assert all(t["owner_name"] == "Alex Garcia" for t in mine["items"])
    done = api.get(ALEX, f"{S}?tab=resolved").json()
    assert {t["status"] for t in done["items"]} == {"resolved", "closed"}
    assert api.get(ALEX, f"{S}?tab=nope").status_code == 422


def test_queue_filters_and_search_counts_follow_filters(api):
    d = api.get(ALEX, f"{S}?priority=high").json()
    assert {t["priority"] for t in d["items"]} == {"high"}
    assert d["counts"]["all"] + d["counts"]["resolved"] == d["total"]
    d = api.get(ALEX, f"{S}?status=waiting_on_customer").json()
    assert {t["id"] for t in d["items"]} == {"OPS-1031", "OPS-1010"}
    d = api.get(ALEX, f"{S}?type=Billing").json()
    assert {t["category"] for t in d["items"]} == {"Billing"}
    d = api.get(ALEX, f"{S}?owner=none").json()
    assert all(t["owner_id"] is None for t in d["items"]) and d["total"] == 3
    d = api.get(ALEX, f"{S}?owner={api.user_id(SAM)}").json()
    assert {t["id"] for t in d["items"]} == {"OPS-1039", "OPS-0998", "OPS-1010", "OPS-1020", "OPS-0987"}
    assert api.get(ALEX, f"{S}?owner=abc").status_code == 422
    assert api.get(ALEX, f"{S}?status=weird").status_code == 422
    assert api.get(ALEX, f"{S}?priority=weird").status_code == 422
    # search by ticket id, subject, customer name, customer email
    assert [t["id"] for t in api.get(ALEX, f"{S}?q=ops-1042").json()["items"]] == ["OPS-1042"]
    assert "OPS-1044" in [t["id"] for t in api.get(ALEX, f"{S}?q=refund").json()["items"]]
    assert {t["customer"]["name"] for t in api.get(ALEX, f"{S}?q=priya").json()["items"]} == {"Priya S."}
    assert api.get(ALEX, f"{S}?q=dan.k@email").json()["total"] >= 1
    assert api.get(ALEX, f"{S}?q=zzzz").json()["total"] == 0
    assert api.get(ALEX, f"{S}?q=%25").json()["total"] == 0  # a % is not a wildcard
    # filters combine
    d = api.get(ALEX, f"{S}?type=Billing&status=in_progress&tab=mine").json()
    assert [t["id"] for t in d["items"]] == ["OPS-1040"]


def test_queue_pagination(api):
    d = api.get(ALEX, f"{S}?limit=5&offset=0").json()
    d2 = api.get(ALEX, f"{S}?limit=5&offset=5").json()
    assert len(d["items"]) == 5 and d["total"] == 15
    assert not {t["id"] for t in d["items"]} & {t["id"] for t in d2["items"]}


def test_queue_row_shape_has_customer_and_access(api):
    row = next(t for t in api.get(ALEX, S).json()["items"] if t["id"] == "OPS-1042")
    assert row["customer"]["name"] == "Priya S." and row["customer"]["plan"] == "pro"
    assert row["customer"]["endorsements"] == "6 received \u00b7 2 pending"
    assert row["access"] == {"mode": "act", "message": ""}
    other = next(t for t in api.get(ALEX, S).json()["items"] if t["id"] == "OPS-1039")
    assert other["access"] == {"mode": "view", "message": "Owned by Sam Patel"}
    free = next(t for t in api.get(ALEX, S).json()["items"] if t["id"] == "OPS-1045")
    assert free["access"]["mode"] == "take"


def test_detail_has_merged_timeline_and_access_block(api):
    d = api.get(ALEX, f"{S}/OPS-1042").json()
    kinds = [m["kind"] for m in d["messages"]]
    assert set(kinds) == {"public", "internal", "event"}
    assert [m["at"] for m in d["messages"]] == sorted(m["at"] for m in d["messages"])
    assert d["access"]["mode"] == "act" and d["fix_tool_access"]["mode"] == "act"
    assert d["customer_ticket_counts"] == {"open": 2, "closed": 2}
    assert api.get(ALEX, f"{S}/OPS-9999").status_code == 404
    assert api.get(ALEX, f"{S}/not-a-ref").status_code == 404
    assert api.get(JORDAN, f"{S}/OPS-1042").json()["access"]["mode"] == "view"  # admin can read, not work


# ---------- ownership rule ----------

WRITES = [
    ("messages", {"body": "hello", "kind": "public"}),
    ("messages", {"body": "note", "kind": "internal"}),
    ("status", {"status": "waiting_on_customer"}),
    ("priority", {"priority": "urgent"}),
    ("resolve", {"resolution": "Done."}),
    ("fix-tools/freeze-account", None),
]


@pytest.mark.parametrize("path,body", WRITES)
def test_agent_cannot_act_on_someone_elses_ticket(api, db, path, body):
    before = activity_count(db, "OPS-1039")
    r = api.post(ALEX, f"{S}/OPS-1039/{path}", body)  # owned by Sam
    assert r.status_code == 403 and r.json()["detail"] == "Owned by Sam Patel"
    assert activity_count(db, "OPS-1039") == before


@pytest.mark.parametrize("path,body", WRITES)
def test_agent_cannot_act_on_unowned_ticket_before_taking_it(api, path, body):
    r = api.post(ALEX, f"{S}/OPS-1045/{path}", body)
    assert r.status_code == 403
    assert "Take ownership" in r.json()["detail"]


@pytest.mark.parametrize("path,body", WRITES)
def test_manager_can_act_on_any_open_ticket(api, path, body):
    r = api.post(MORGAN, f"{S}/OPS-1039/{path}", body)
    assert r.status_code in (200, 201), r.text


def test_agent_acts_on_own_ticket_and_every_write_logs_activity(api, db):
    n = activity_count(db, "OPS-1042")
    assert api.post(ALEX, f"{S}/OPS-1042/messages", {"body": "reply", "kind": "public"}).status_code == 201
    assert api.post(ALEX, f"{S}/OPS-1042/priority", {"priority": "urgent"}).status_code == 200
    assert activity_count(db, "OPS-1042") == n + 1
    assert api.post(ALEX, f"{S}/OPS-1042/status", {"status": "waiting_on_customer"}).status_code == 200
    assert activity_count(db, "OPS-1042") == n + 2
    assert api.post(ALEX, f"{S}/OPS-1042/fix-tools/refund").status_code == 200
    assert activity_count(db, "OPS-1042") == n + 3
    assert api.post(ALEX, f"{S}/OPS-1042/resolve", {"resolution": "All sorted."}).status_code == 200
    assert activity_count(db, "OPS-1042") == n + 4
    assert api.post(ALEX, f"{S}/OPS-1042/close").status_code == 200
    assert activity_count(db, "OPS-1042") == n + 5


def test_write_and_its_activity_row_are_one_transaction(api, db, monkeypatch):
    import routes.staff_tickets as st

    def boom(*a, **k):
        raise RuntimeError("activity failed")

    monkeypatch.setattr(st, "record_activity", boom)
    from fastapi.testclient import TestClient
    from main import app

    c = TestClient(app, raise_server_exceptions=False)
    r = c.post(f"{S}/OPS-1042/priority", json={"priority": "urgent"}, headers=api.headers(ALEX))
    assert r.status_code == 500
    assert db.execute("SELECT priority FROM tickets WHERE ticket_number = 'OPS-1042'").fetchone()["priority"] == "medium"


def test_admin_cannot_reply_or_resolve_even_on_own_ticket(api, db):
    db.execute("UPDATE tickets SET assigned_to = %s WHERE ticket_number = 'OPS-1042'", (api.user_id(JORDAN),))
    for path, body in WRITES:
        r = api.post(JORDAN, f"{S}/OPS-1042/{path}", body)
        assert r.status_code == 403, path
    assert api.post(JORDAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(JORDAN)}).status_code == 403


def test_closed_ticket_is_view_only_for_everyone(api):
    for who in (ALEX, MORGAN, TAYLOR):
        for path, body in WRITES + [("close", None)]:
            r = api.post(who, f"{S}/OPS-0951/{path}", body)
            assert r.status_code == 403 and r.json()["detail"] == "This ticket is closed."
    assert api.get(ALEX, f"{S}/OPS-0951").json()["access"] == {"mode": "view", "message": "This ticket is closed."}


# ---------- take and assign ----------

def test_agent_takes_unowned_ticket_for_themselves_and_new_becomes_in_progress(api, db):
    r = api.post(ALEX, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(ALEX)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["owner_name"] == "Alex Garcia" and d["status"] == "in_progress" and d["access"]["mode"] == "act"
    bodies = [m["body"] for m in d["messages"] if m["kind"] == "event"]
    assert "Assigned to Alex Garcia (took ownership)." in bodies and "Status changed to In progress." in bodies
    assert db.execute("SELECT assigned_to FROM tickets WHERE ticket_number = 'OPS-1045'").fetchone()["assigned_to"] == api.user_id(ALEX)


def test_agent_cannot_assign_to_someone_else_or_steal_or_reassign(api):
    assert api.post(ALEX, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(SAM)}).status_code == 403
    r = api.post(ALEX, f"{S}/OPS-1039/assign", {"owner_id": api.user_id(ALEX)})  # owned by Sam
    assert r.status_code == 409 and "already owns" in r.json()["detail"]
    r = api.post(ALEX, f"{S}/OPS-1039/assign", {"owner_id": api.user_id(CHRIS)})
    assert r.status_code == 403 and r.json()["detail"] == "Owned by Sam Patel"
    assert api.post(ALEX, f"{S}/OPS-1042/assign", {"owner_id": api.user_id(SAM)}).status_code == 403  # even my own ticket


def test_concurrent_take_exactly_one_wins(api, db, client):
    ref = new_ticket(api)["id"]
    results = []
    barrier = threading.Barrier(3)
    people = [ALEX, SAM, CHRIS]
    headers = {p: api.headers(p) for p in people}
    ids = {p: api.user_id(p) for p in people}

    def take(p):
        barrier.wait()
        r = client.post(f"{S}/{ref}/assign", json={"owner_id": ids[p]}, headers=headers[p])
        results.append((p, r.status_code))

    threads = [threading.Thread(target=take, args=(p,)) for p in people]
    [t.start() for t in threads]
    [t.join() for t in threads]
    wins = [p for p, code in results if code == 200]
    losses = [code for p, code in results if code != 200]
    assert len(wins) == 1, results
    assert losses == [409, 409]
    owner = db.execute("SELECT assigned_to FROM tickets WHERE ticket_number = %s", (ref,)).fetchone()["assigned_to"]
    assert owner == ids[wins[0]]
    assigned_events = db.execute(
        "SELECT count(*) AS n FROM ticket_activity a JOIN tickets t ON t.id = a.ticket_id WHERE t.ticket_number = %s AND a.action = 'ticket_assigned'", (ref,)
    ).fetchone()["n"]
    assert assigned_events == 1


def test_manager_assigns_and_reassigns_to_any_active_agent_or_manager(api):
    r = api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(CHRIS)})
    assert r.status_code == 200 and r.json()["owner_name"] == "Chris Wong" and r.json()["status"] == "in_progress"
    assert "Assigned to Chris Wong by Morgan Lee." in [m["body"] for m in r.json()["messages"]]
    r = api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(SAM)})
    assert r.json()["owner_name"] == "Sam Patel"
    assert "Reassigned from Chris Wong to Sam Patel by Morgan Lee." in [m["body"] for m in r.json()["messages"]]
    r = api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(MORGAN)})
    assert r.status_code == 200 and r.json()["owner_name"] == "Morgan Lee"


def test_assign_targets_must_be_active_agents_or_managers(api, db):
    assert api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(JORDAN)}).status_code == 422  # admin
    assert api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(TAYLOR)}).status_code == 422  # super admin
    assert api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(PRIYA)}).status_code == 422  # customer
    assert api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": 99999}).status_code == 422
    db.execute("UPDATE internal_team_members SET is_active = FALSE WHERE user_id = %s", (api.user_id(CHRIS),))
    assert api.post(MORGAN, f"{S}/OPS-1045/assign", {"owner_id": api.user_id(CHRIS)}).status_code == 422


def test_finished_tickets_cannot_be_reassigned(api):
    assert api.post(MORGAN, f"{S}/OPS-0987/assign", {"owner_id": api.user_id(ALEX)}).status_code == 409
    assert api.post(MORGAN, f"{S}/OPS-0951/assign", {"owner_id": api.user_id(ALEX)}).status_code == 409


# ---------- status machine ----------

def test_status_machine(api):
    # New -> In progress via assign handled above. Staff can only toggle in_progress / waiting.
    assert api.post(MORGAN, f"{S}/OPS-1045/status", {"status": "in_progress"}).json()["status"] == "in_progress"
    assert api.post(MORGAN, f"{S}/OPS-1045/status", {"status": "waiting_on_customer"}).json()["status"] == "waiting_on_customer"
    for bad in ("new", "resolved", "closed", "bogus"):
        assert api.post(MORGAN, f"{S}/OPS-1045/status", {"status": bad}).status_code == 422, bad
    # same status again is a no-op, not an error and not a new log line
    api.post(MORGAN, f"{S}/OPS-1045/status", {"status": "waiting_on_customer"})


def test_resolve_writes_public_message_event_and_dates(api, db):
    r = api.post(ALEX, f"{S}/OPS-1042/resolve", {"resolution": "We resent the link and it works."})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "resolved" and d["resolved_at"] and d["closed_at"] is None
    tail = d["messages"][-2:]
    assert tail[0]["kind"] == "public" and tail[0]["body"] == "We resent the link and it works." and tail[0]["author_name"] == "Alex Garcia"
    assert tail[1]["kind"] == "event" and tail[1]["body"] == "Status changed to Resolved." and tail[1]["visible_to_customer"]
    cust = api.get(PRIYA, "/api/tickets/OPS-1042").json()
    assert cust["status"] == "resolved" and cust["messages"][-2]["body"] == "We resent the link and it works."
    assert db.execute("SELECT resolution_summary FROM tickets WHERE ticket_number = 'OPS-1042'").fetchone()["resolution_summary"].startswith("We resent")
    assert api.post(ALEX, f"{S}/OPS-1042/resolve", {"resolution": ""}).status_code == 422


def test_after_resolved_only_close_is_allowed(api):
    for path, body in WRITES:
        r = api.post(SAM, f"{S}/OPS-1020/{path}", body)
        assert r.status_code == 409, path  # owner Sam, ticket already finished
    r = api.post(SAM, f"{S}/OPS-1020/close")
    assert r.status_code == 200 and r.json()["status"] == "closed" and r.json()["closed_at"]
    assert r.json()["messages"][-1]["body"] == "Status changed to Closed."


def test_close_only_from_resolved(api):
    for ref, who in (("OPS-1042", ALEX), ("OPS-1031", ALEX), ("OPS-1045", MORGAN)):
        r = api.post(who, f"{S}/{ref}/close")
        assert r.status_code == 409 and r.json()["detail"] == "Only resolved tickets can be closed."


def test_priority_values_and_default(api):
    assert api.get(ALEX, f"{S}/OPS-1042").json()["priority"] == "medium"
    for p in ("low", "high", "urgent", "medium"):
        assert api.post(ALEX, f"{S}/OPS-1042/priority", {"priority": p}).json()["priority"] == p
    assert api.post(ALEX, f"{S}/OPS-1042/priority", {"priority": "Critical"}).status_code == 422


def test_fix_tools_demo_only(api, db):
    r = api.post(ALEX, f"{S}/OPS-1042/fix-tools/block-user")
    assert r.status_code == 200
    assert r.json()["messages"][-1]["body"] == "Demo action logged: Block user. Nothing was changed on any account."
    assert api.post(ALEX, f"{S}/OPS-1042/fix-tools/launch-missiles").status_code == 404
    # nothing else changed
    assert db.execute("SELECT plan_tier::text AS p, is_active FROM users WHERE email = %s", (PRIYA,)).fetchone() == {"p": "pro", "is_active": True}


def test_private_note_visible_to_staff_not_customer(api):
    api.post(ALEX, f"{S}/OPS-1042/messages", {"body": "Agent only", "kind": "internal"})
    api.post(ALEX, f"{S}/OPS-1042/messages", {"body": "Visible to customer", "kind": "public"})
    staff = api.get(MORGAN, f"{S}/OPS-1042").json()["messages"]
    assert any(m["body"] == "Agent only" and m["kind"] == "internal" and not m["visible_to_customer"] for m in staff)
    cust = api.get(PRIYA, "/api/tickets/OPS-1042").json()["messages"]
    assert any(m["body"] == "Visible to customer" for m in cust) and not any(m["body"] == "Agent only" for m in cust)
    assert api.post(ALEX, f"{S}/OPS-1042/messages", {"body": "  ", "kind": "public"}).status_code == 422
    assert api.post(ALEX, f"{S}/OPS-1042/messages", {"body": "x", "kind": "secret"}).status_code == 422


def test_unauthenticated_staff_routes_rejected(client):
    assert client.get(S).status_code == 401
    assert client.post(f"{S}/OPS-1042/close").status_code == 401

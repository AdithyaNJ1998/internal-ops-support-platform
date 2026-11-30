"""Auto-assignment (Vishu, 3 Nov): new tickets go to the agent with the fewest open tickets; a
reopened ticket goes to someone who has not had it; an escalated one to a manager who has not had it.
Every ticket shows who had it before and who has it now."""
import pytest

from config import settings


@pytest.fixture(autouse=True)
def auto_on(monkeypatch):
    monkeypatch.setattr(settings, "auto_assign", True)


def _detail(client, api, ref):
    return client.get(f"/api/staff/tickets/{ref}", headers=api.staff("sam.superadmin")).json()


def _resolve_and_reopen(client, api, ref):
    d = _detail(client, api, ref)
    owner = d["owner_name"]
    h = api.staff("sam.superadmin")
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."}).status_code == 200
    client.post(f"/api/customer/tickets/{ref}/reopen", headers=api.customer())
    return owner


def test_new_tickets_spread_over_agents(client, api, db):
    db.execute("UPDATE tickets SET owner_id = NULL")  # start with nobody busy
    a, b = api.new_ticket(), api.new_ticket()
    da, db_ = _detail(client, api, a), _detail(client, api, b)
    assert {da["owner_name"], db_["owner_name"]} == {"Ava Agent", "Ben Agent"}  # agents only, one each
    assert da["status"] == "in_progress"
    assert db_["status"] == "in_progress"
    assert da["assignment_history"] == [{"owner": da["owner_name"], "since": da["assignment_history"][0]["since"],
                                         "until": None, "how": "auto", "ended": None}]


def test_reopen_goes_to_someone_new_and_history_shows_both(client, api):
    ref = api.new_ticket()
    first = _detail(client, api, ref)["owner_name"]
    _resolve_and_reopen(client, api, ref)
    d = _detail(client, api, ref)
    assert d["owner_name"] not in (None, first) and d["status"] == "in_progress"
    h = d["assignment_history"]
    assert [x["owner"] for x in h] == [first, d["owner_name"]]
    assert h[0]["until"] and h[0]["ended"] == "reopened" and h[1]["until"] is None


def test_escalated_goes_to_a_manager_never_the_same_person(client, api):
    ref = api.new_ticket()
    owners = [_resolve_and_reopen(client, api, ref) for _ in range(3)]
    d = _detail(client, api, ref)
    assert d["status"] == "in_progress"
    assert len(set(owners)) == 3 and set(owners[:2]) == {"Ava Agent", "Ben Agent"}  # both agents, then a manager
    assert d["owner_name"] and d["owner_name"] not in owners and d["owner_name"] not in ("Ava Agent", "Ben Agent")
    assert [x["owner"] for x in d["assignment_history"]] == [*owners, d["owner_name"]]


def test_nobody_left_stays_unassigned(client, api, db):
    db.execute("UPDATE staff SET is_active = false WHERE role IN ('agent', 'manager', 'superadmin')")
    ref = api.new_ticket()
    d = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("alex.admin")).json()
    assert d["owner_id"] is None and d["status"] == "open"


def test_manual_assignment_still_shown_in_history(client, api):
    ref = api.new_ticket()
    d = _detail(client, api, ref)
    other = "Ben Agent" if d["owner_name"] == "Ava Agent" else "Ava Agent"
    staff = client.get("/api/staff/assignees", headers=api.staff("mia.manager")).json()
    oid = next(s["id"] for s in staff if s["name"] == other)
    assert client.post(f"/api/staff/tickets/{ref}/assign", headers=api.staff("mia.manager"), json={"owner_id": oid}).status_code == 200
    h = _detail(client, api, ref)["assignment_history"]
    assert h[0]["ended"] == "reassigned" and h[1] == {**h[1], "owner": other, "how": "assigned by Mia Manager", "until": None}


def test_waiting_tickets_get_an_owner(client, api, db):
    from tickets import assign_waiting
    db.execute("UPDATE staff SET is_active = false WHERE role IN ('agent', 'manager', 'admin', 'superadmin')")
    ref = api.new_ticket()  # nobody active: it has to wait
    assert _detail_as(client, api, ref)["owner_id"] is None
    db.execute("UPDATE staff SET is_active = true")
    assert assign_waiting(db) >= 1
    left = db.execute("SELECT count(*) AS n FROM tickets WHERE owner_id IS NULL AND status <> 'resolved'").fetchone()["n"]
    assert left == 0 and _detail(client, api, ref)["owner_name"] in ("Ava Agent", "Ben Agent")


def test_switching_off_an_agent_hands_their_tickets_on(client, api, db):
    ref = api.new_ticket()
    d = _detail(client, api, ref)
    staff = client.get("/api/admin/staff", headers=api.staff("sam.superadmin")).json()
    sid = next(s["id"] for s in staff if s["name"] == d["owner_name"])
    assert client.patch(f"/api/admin/staff/{sid}", headers=api.staff("sam.superadmin"), json={"is_active": False}).status_code == 200
    after = _detail(client, api, ref)
    assert after["owner_name"] not in (None, d["owner_name"])


def _detail_as(client, api, ref):
    # sam is switched off in the test above, so read the ticket straight from the database helper
    from database import transaction
    from tickets import get_ticket
    with transaction() as conn:
        return get_ticket(conn, ref)

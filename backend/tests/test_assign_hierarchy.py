"""Ticket owner assignment follows the role hierarchy."""


def _ids(client, api, who):
    r = client.get("/api/staff/assignees", headers=api.staff(who))
    assert r.status_code == 200, r.text
    return {s["email"].split("@")[0]: s["id"] for s in r.json()}


def test_assignees_follow_hierarchy(client, api):
    assert set(_ids(client, api, "mia.manager")) == {"mia.manager", "ava.agent", "ben.agent"}
    assert set(_ids(client, api, "sam.superadmin")) == {"sam.superadmin", "mia.manager", "ava.agent", "ben.agent"}
    assert set(_ids(client, api, "ava.agent")) == {"ava.agent"}


def test_assign_to_higher_or_equal_rank_is_403(client, api):
    ref = api.new_ticket()
    sam = _ids(client, api, "sam.superadmin")
    h = api.staff("mia.manager")
    r = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": sam["sam.superadmin"]})
    assert r.status_code == 403
    assert "below your role" in r.json()["detail"]
    for who in ("ava.agent", "mia.manager"):
        r = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": sam[who]})
        assert r.status_code == 200, r.text
    r = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": None})
    assert r.status_code == 422


def test_superadmin_can_assign_down(client, api):
    ref = api.new_ticket()
    ids = _ids(client, api, "sam.superadmin")
    h = api.staff("sam.superadmin")
    for who in ("mia.manager", "sam.superadmin"):
        r = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": ids[who]})
        assert r.status_code == 200, r.text


def test_owned_ticket_cannot_be_unassigned(client, api):
    ref = api.new_ticket()
    ids = _ids(client, api, "mia.manager")
    for who in ("mia.manager", "sam.superadmin"):
        h = api.staff(who)
        r = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": ids["ava.agent"]})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/staff/tickets/{ref}/assign", headers=h, json={"owner_id": None})
        assert r.status_code == 422
        assert "cannot be unassigned" in r.json()["detail"]
    r = client.post(f"/api/staff/tickets/{ref}/assign", headers=api.staff("mia.manager"), json={"owner_id": ids["ben.agent"]})
    assert r.status_code == 200 and r.json()["owner_id"] == ids["ben.agent"]


def test_unowned_ticket_stays_unassigned_ok(client, api):
    ref = api.new_ticket()
    r = client.post(f"/api/staff/tickets/{ref}/assign", headers=api.staff("mia.manager"), json={"owner_id": None})
    assert r.status_code == 200

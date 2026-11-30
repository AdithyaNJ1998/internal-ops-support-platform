from permissions import ALL_PERMISSIONS, DEFAULT_MATRIX

URL = "/api/staff/role-permissions"


def _current(client, h):
    return {r["role"]: r["permissions"] for r in client.get(URL, headers=h).json()["roles"]}


def test_defaults_seeded(client, api):
    for who in ("ava.agent", "mia.manager", "alex.admin", "sam.superadmin"):
        r = client.get(URL, headers=api.staff(who))
        assert r.status_code == 200
        assert r.json()["can_edit"] is (who in ("alex.admin", "sam.superadmin"))  # Nov 3: not managers
    data = client.get(URL, headers=api.staff("sam.superadmin")).json()
    assert {x["role"]: set(x["permissions"]) for x in data["roles"]} == {k: set(v) for k, v in DEFAULT_MATRIX.items()}


def test_put_needs_rank(client, api):
    body = {"roles": {"manager": ["viewTickets"]}}
    for who in ("ava.agent", "mia.manager"):
        assert client.put(URL, json=body, headers=api.staff(who)).status_code == 403
    assert client.put(URL, json=body).status_code == 401


def test_superadmin_column_locked(client, api):
    h = api.staff("sam.superadmin")
    r = client.put(URL, json={"roles": {"superadmin": ["viewTickets"]}}, headers=h)
    assert r.status_code == 422
    assert client.put(URL, json={"roles": {"agent": ["nope"]}}, headers=h).status_code == 422
    assert client.put(URL, json={"roles": {"ghost": []}}, headers=h).status_code == 422
    assert set(_current(client, h)["superadmin"]) == set(ALL_PERMISSIONS)


def test_removing_reply_from_agent_takes_effect(client, api):
    ref = api.new_ticket()
    sam, ava = api.staff("sam.superadmin"), api.staff("ava.agent")
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=ava).status_code == 200
    agent = [p for p in DEFAULT_MATRIX["agent"] if p != "reply"]
    r = client.put(URL, json={"roles": {"agent": agent}}, headers=sam)
    assert r.status_code == 200
    assert "reply" not in _current(client, sam)["agent"]
    assert "reply" not in client.get("/api/auth/me", headers=ava).json()["permissions"]
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=ava, json={"body": "hi"}).status_code == 403
    # put it back: works again
    client.put(URL, json={"roles": {"agent": list(DEFAULT_MATRIX["agent"])}}, headers=sam)
    assert client.post(f"/api/staff/tickets/{ref}/messages", headers=ava, json={"body": "hi"}).status_code == 201


def test_granting_new_permission(client, api):
    sam, ava = api.staff("sam.superadmin"), api.staff("ava.agent")
    assert client.get("/api/staff/overview", headers=ava).status_code == 403
    client.put(URL, json={"roles": {"agent": [*DEFAULT_MATRIX["agent"], "managerOverview"]}}, headers=sam)
    assert client.get("/api/staff/overview", headers=ava).status_code == 200

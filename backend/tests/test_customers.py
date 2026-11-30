import pytest


@pytest.mark.parametrize("who", ["ava.agent", "mia.manager"])
def test_list_and_search(client, api, who):
    h = api.staff(who)
    r = client.get("/api/staff/customers", headers=h)
    assert r.status_code == 200 and r.json()["total"] == 9  # 4 original + 5 extra demo customers
    r = client.get("/api/staff/customers", params={"q": "maya.patel@"}, headers=h).json()
    assert [u["id"] for u in r["items"]] == ["u_1001"]
    assert r["items"][0]["plan"] == "pro" and "voush_counts" in r["items"][0]
    assert client.get("/api/staff/customers", params={"q": "nobody"}, headers=h).json()["items"] == []


def test_detail_with_tickets(client, api):
    h = api.staff("ava.agent")
    before = client.get("/api/staff/customers/u_1002", headers=h).json()["tickets"]
    ref = api.new_ticket("u_1002", topic="billing")
    r = client.get("/api/staff/customers/u_1002", headers=h).json()
    assert r["profile"]["email"] == "leo.martins@example.com"
    refs = [t["reference"] for t in r["tickets"]]
    assert ref in refs and len(refs) == len(before) + 1
    lst = client.get("/api/staff/customers", params={"q": "leo"}, headers=h).json()["items"][0]
    assert lst["ticket_counts"]["total"] == len(before) + 1
    assert client.get("/api/staff/customers/u_9999", headers=h).status_code == 404


def test_needs_staff(client, api):
    assert client.get("/api/staff/customers").status_code == 401
    assert client.get("/api/staff/customers", headers=api.customer()).status_code in (401, 403)

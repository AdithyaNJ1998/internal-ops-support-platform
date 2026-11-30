import io

from tests.conftest import PNG


def test_customer_creates_and_lists(client, api):
    import mailer

    ref = api.new_ticket(images=2)
    assert ref.startswith("VS-")
    n = int(ref[3:])
    ref2 = api.new_ticket()
    assert int(ref2[3:]) == n + 1  # sequential
    h = api.customer("u_1001")
    items = client.get("/api/customer/tickets", headers=h).json()["items"]
    assert {i["reference"] for i in items} >= {ref, ref2}
    assert all("owner_id" not in i for i in items)
    received = [m for m in mailer.OUTBOX if m["kind"] == "ticket_received"]
    assert received and received[0]["subject"].startswith(f"[{ref}]") and received[0]["to"] == "maya.patel@example.com"


def test_customer_sees_only_own(client, api):
    ref = api.new_ticket("u_1001")
    other = api.customer("u_1002")
    assert client.get(f"/api/customer/tickets/{ref}", headers=other).status_code == 404
    assert client.post(f"/api/customer/tickets/{ref}/messages", headers=other, json={"body": "x"}).status_code == 404


def test_bad_topic_and_too_many_images(client, api):
    h = api.customer()
    r = client.post("/api/customer/tickets", headers=h, data={"topic": "disputes", "subject": "abc", "description": "long enough text"})
    assert r.status_code == 422
    files = [("images", (f"s{i}.png", io.BytesIO(PNG), "image/png")) for i in range(4)]
    r = client.post("/api/customer/tickets", headers=h, files=files, data={"topic": "other", "subject": "abc", "description": "long enough text"})
    assert r.status_code == 422
    files = [("images", ("evil.png", io.BytesIO(b"<script>"), "image/png"))]
    r = client.post("/api/customer/tickets", headers=h, files=files, data={"topic": "other", "subject": "abc", "description": "long enough text"})
    assert r.status_code == 422


def test_images_private(client, api):
    ref = api.new_ticket(images=1)
    owner = api.customer("u_1001")
    att = client.get(f"/api/customer/tickets/{ref}", headers=owner).json()["attachments"][0]
    assert client.get(f"/api/customer/tickets/{ref}/attachments/{att['id']}", headers=owner).content == PNG
    assert client.get(f"/api/customer/tickets/{ref}/attachments/{att['id']}", headers=api.customer("u_1002")).status_code == 404
    assert client.get(f"/api/customer/tickets/{ref}/attachments/{att['id']}").status_code == 401
    assert client.get(f"/api/staff/tickets/{ref}/attachments/{att['id']}", headers=api.staff("ava.agent")).content == PNG
    assert "storage_key" not in att and "url" not in att


def test_full_staff_flow_with_internal_note(client, api):
    import mailer

    ref = api.new_ticket()
    h = api.staff("ava.agent")
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    client.post(f"/api/staff/tickets/{ref}/messages", headers=h, json={"body": "Secret note", "internal": True})
    client.post(f"/api/staff/tickets/{ref}/messages", headers=h, json={"body": "We are on it"})
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "waiting_on_user"}).json()["status"] == "waiting_on_user"
    cust = api.customer("u_1001")
    t = client.get(f"/api/customer/tickets/{ref}", headers=cust).json()
    bodies = [i["body"] for i in t["timeline"]]
    assert "We are on it" in bodies and "Secret note" not in bodies
    assert all(i["type"] == "message" for i in t["timeline"])
    replies = [m for m in mailer.OUTBOX if m["kind"] == "staff_reply"]
    assert len(replies) == 1 and replies[0]["subject"].startswith(f"[{ref}]") and "Secret" not in replies[0]["body"]
    # customer reply moves waiting -> in progress
    assert client.post(f"/api/customer/tickets/{ref}/messages", headers=cust, json={"body": "thanks"}).json()["status"] == "in_progress"
    staff_view = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    kinds = [i.get("kind") for i in staff_view["timeline"] if i["type"] == "event"]
    assert "owner_changed" in kinds and "status_changed" in kinds
    assert any(i.get("visibility") == "internal" for i in staff_view["timeline"])


def test_status_values(client, api):
    ref = api.new_ticket()
    h = api.staff("mia.manager")
    for bad in ("new", "closed", "disputed"):
        assert client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": bad}).status_code == 422
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."}).json()
    assert r["status"] == "resolved" and r["resolved_at"]


def test_search(client, api):
    a = api.new_ticket("u_1001")
    b = api.new_ticket("u_1002", topic="billing")
    h = api.staff("ava.agent")
    def refs(**p):
        return {i["reference"] for i in client.get("/api/staff/tickets", headers=h, params=p).json()["items"]}
    assert refs(reference=a) == {a}
    assert refs(reference=a[3:]) == {a}
    assert b in refs(customer="leo.martins") and a not in refs(customer="leo.martins")
    assert b in refs(customer="u_1002")
    assert a in refs(status="open") and a not in refs(status="resolved")
    assert a in refs(date_from="2020-01-01", date_to="2099-01-01") and not refs(date_from="2099-01-01")
    assert client.get("/api/staff/tickets", headers=h, params={"status": "new"}).status_code == 422

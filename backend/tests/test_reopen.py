from tests.conftest import INBOUND_SECRET


def _resolve(client, api, ref):
    h = api.staff("mia.manager")
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."}).status_code == 200


def test_reopen_count_and_labels(client, api):
    ref = api.new_ticket()
    cust = api.customer()
    labels = []
    for _ in range(3):
        _resolve(client, api, ref)
        t = client.post(f"/api/customer/tickets/{ref}/messages", headers=cust, json={"body": "still broken"}).json()
        assert t["status"] == "open"  # nobody owns it
        labels.append(t["reopen_label"])
    assert labels == ["Reopened once", "Reopened twice", "Reopened more than twice"]


def test_explicit_reopen_and_staff_reopen(client, api):
    ref = api.new_ticket()
    cust = api.customer()
    assert client.post(f"/api/customer/tickets/{ref}/reopen", headers=cust).status_code == 409
    _resolve(client, api, ref)
    assert client.post(f"/api/customer/tickets/{ref}/reopen", headers=cust).json()["reopen_count"] == 1
    _resolve(client, api, ref)
    t = client.post(f"/api/staff/tickets/{ref}/status", headers=api.staff("mia.manager"), json={"status": "in_progress"}).json()
    assert t["reopen_count"] == 2 and t["resolved_at"] is None


def test_reply_without_resolve_does_not_count(client, api):
    ref = api.new_ticket()
    t = client.post(f"/api/customer/tickets/{ref}/messages", headers=api.customer(), json={"body": "more"}).json()
    assert t["reopen_count"] == 0


def test_inbound_email_reopens(client, api):
    ref = api.new_ticket()
    _resolve(client, api, ref)
    r = client.post("/api/inbound/email", headers={"X-Inbound-Secret": INBOUND_SECRET},
                    json={"from": "Maya Patel <maya.patel@example.com>", "subject": f"Re: [{ref}] New reply: Help",
                          "body": "It broke again.\n\nOn Mon, Support wrote:\n> old text"})
    assert r.status_code == 200 and r.json()["reopen_count"] == 1 and r.json()["status"] == "open"
    tl = client.get(f"/api/customer/tickets/{ref}", headers=api.customer()).json()["timeline"]
    assert tl[-1]["body"] == "It broke again." and tl[-1]["via"] == "email"


# ---- Reda, 27 Oct: a reopened ticket goes to someone else; the third reopen escalates ----------------

def _cycle(client, api, ref, owner):
    """`owner` takes the ticket and resolves it, then the customer reopens it."""
    h = api.staff(owner)
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=h).status_code == 200, owner
    assert client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."}).status_code == 200
    return client.post(f"/api/customer/tickets/{ref}/reopen", headers=api.customer()).json()


def test_reopen_releases_owner_who_cannot_take_it_again(client, api):
    ref = api.new_ticket()
    t = _cycle(client, api, ref, "ava.agent")
    assert t["status"] == "open" and t["reopen_count"] == 1
    d = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("ava.agent")).json()
    assert d["owner_id"] is None and d["previous_owners"] == ["Ava Agent"] and d["escalated"] is False
    assert d["access"]["can_take"] is False and "someone else" in d["access"]["message"]
    r = client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff("ava.agent"))
    assert r.status_code == 422 and "someone else" in r.json()["detail"]
    # a manager cannot hand it back to Ava either
    ava_id = client.get("/api/auth/me", headers=api.staff("ava.agent")).json()["id"]
    r = client.post(f"/api/staff/tickets/{ref}/assign", headers=api.staff("mia.manager"), json={"owner_id": ava_id})
    assert r.status_code == 422 and "Ava Agent already worked" in r.json()["detail"]
    # but Ben can take it
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff("ben.agent")).status_code == 200


def test_reply_to_resolved_ticket_also_releases(client, api):
    ref = api.new_ticket()
    h = api.staff("ava.agent")
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."})
    t = client.post(f"/api/customer/tickets/{ref}/messages", headers=api.customer(), json={"body": "nope"}).json()
    assert t["status"] == "open"
    assert client.get(f"/api/staff/tickets/{ref}", headers=h).json()["owner_id"] is None


def test_staff_reopen_keeps_owner(client, api):
    ref = api.new_ticket()
    h = api.staff("ava.agent")
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved", "note": "Sorted this out for you."})
    # Nov 3: reopening is a manager action, not an agent one
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "in_progress"})
    assert r.status_code == 403 and "manager" in r.json()["detail"]
    t = client.post(f"/api/staff/tickets/{ref}/status", headers=api.staff("mia.manager"), json={"status": "in_progress"}).json()
    assert t["owner_name"] == "Ava Agent" and t["previous_owners"] == []


def test_third_reopen_escalates_to_manager(client, api):
    ref = api.new_ticket()
    _cycle(client, api, ref, "ava.agent")
    t = _cycle(client, api, ref, "ben.agent")
    assert t["reopen_count"] == 2
    d = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("mia.manager")).json()
    assert d["escalated"] is False
    t = _cycle(client, api, ref, "mia.manager")
    assert t["reopen_count"] == 3
    sam = api.staff("sam.superadmin")
    d = client.get(f"/api/staff/tickets/{ref}", headers=sam).json()
    assert d["escalated"] is True and d["escalated_at"] and d["previous_owners"] == ["Ava Agent", "Ben Agent", "Mia Manager"]
    assert any(i["type"] == "event" and i["kind"] == "escalated" for i in d["timeline"])
    assert client.get("/api/staff/tickets?escalated=true", headers=sam).json()["total"] == 1
    # agents cannot take an escalated ticket; the manager already had it; the Super Admin can
    for who in ("ava.agent", "ben.agent", "mia.manager"):
        assert client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff(who)).status_code == 422, who
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=sam).status_code == 200


def test_escalated_ticket_cannot_be_given_to_an_agent(client, api, db):
    ref = api.new_ticket()
    db.execute("UPDATE tickets SET escalated = true, reopen_count = 3 WHERE reference = %s", (ref,))
    sam = api.staff("sam.superadmin")
    ben_id = client.get("/api/auth/me", headers=api.staff("ben.agent")).json()["id"]
    r = client.post(f"/api/staff/tickets/{ref}/assign", headers=sam, json={"owner_id": ben_id})
    assert r.status_code == 422 and "escalated" in r.json()["detail"]
    mia_id = client.get("/api/auth/me", headers=api.staff("mia.manager")).json()["id"]
    assert client.post(f"/api/staff/tickets/{ref}/assign", headers=sam, json={"owner_id": mia_id}).status_code == 200

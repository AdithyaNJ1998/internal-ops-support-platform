from tests.conftest import INBOUND_SECRET

H = {"X-Inbound-Secret": INBOUND_SECRET}


def mail(ref, sender="maya.patel@example.com", body="hello"):
    return {"from": sender, "subject": f"Re: [{ref}] something", "body": body}


def test_secret_required(client, api):
    ref = api.new_ticket()
    assert client.post("/api/inbound/email", json=mail(ref)).status_code == 401
    assert client.post("/api/inbound/email", headers={"X-Inbound-Secret": "wrong"}, json=mail(ref)).status_code == 401


def test_append_message(client, api):
    ref = api.new_ticket()
    r = client.post("/api/inbound/email", headers=H, json=mail(ref, body="Extra info"))
    assert r.status_code == 200 and r.json()["reference"] == ref
    staff = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("ava.agent")).json()
    msgs = [i for i in staff["timeline"] if i["type"] == "message"]
    assert msgs[-1]["body"] == "Extra info" and msgs[-1]["via"] == "email"


def test_unknown_reference_and_no_reference(client, api):
    assert client.post("/api/inbound/email", headers=H, json=mail("VS-99999")).status_code == 404
    assert client.post("/api/inbound/email", headers=H, json={"from": "a@b.c", "subject": "hello", "body": "x"}).status_code == 404


def test_wrong_sender_ignored(client, api, db):
    ref = api.new_ticket()
    before = db.execute("SELECT count(*) AS n FROM ticket_messages").fetchone()["n"]
    assert client.post("/api/inbound/email", headers=H, json=mail(ref, sender="attacker@example.com")).status_code == 404
    assert db.execute("SELECT count(*) AS n FROM ticket_messages").fetchone()["n"] == before

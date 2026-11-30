from tests.conftest import PASSWORD


def test_login_ok_and_me(client):
    r = client.post("/api/auth/login", json={"email": "Ava.Agent@voushify.com", "password": PASSWORD})
    assert r.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["role"] == "agent" and set(me["permissions"]) == {"viewTickets", "reply", "resolve", "viewReports",
                                                                 "useFixTools", "manageBilling", "suspendAccounts", "moderateVoushes"}


def test_only_voushify_domain(client, db):
    for email in ("someone@gmail.com", "ava.agent@voushify.com.evil.io", "x@sub.voushify.co", "a@b@voushify.com"):
        r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 403, email


def test_wrong_password_and_inactive(client, db):
    assert client.post("/api/auth/login", json={"email": "ava.agent@voushify.com", "password": "nope"}).status_code == 401
    db.execute("UPDATE staff SET is_active = false WHERE email = 'ava.agent@voushify.com'")
    assert client.post("/api/auth/login", json={"email": "ava.agent@voushify.com", "password": PASSWORD}).status_code == 401


def test_passwords_are_hashed(db):
    row = db.execute("SELECT password_hash FROM staff LIMIT 1").fetchone()
    assert row["password_hash"].startswith("$argon2") and PASSWORD not in row["password_hash"]


def test_no_token_and_dev_header_rejected(client):
    assert client.get("/api/staff/tickets").status_code == 401
    assert client.get("/api/staff/tickets", headers={"X-Dev-User-Id": "1"}).status_code == 401


def test_customer_token_cannot_use_staff_routes(client, api):
    assert client.get("/api/staff/tickets", headers=api.customer()).status_code == 401


def test_staff_token_cannot_use_customer_routes(client, api):
    assert client.get("/api/customer/tickets", headers=api.staff("ava.agent")).status_code == 401

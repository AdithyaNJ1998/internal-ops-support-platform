from tests.conftest import ALEX, MORGAN, PRIYA, DEMO_PASSWORD


def login(client, email, password=DEMO_PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_login_good_staff_and_customer(client):
    r = login(client, ALEX)
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["access_token"] and body["expires_in"] > 0
    assert body["user"]["role"] == "agent" and "takeOwnership" in body["user"]["permissions"]
    r = login(client, PRIYA.upper())  # email is case insensitive
    assert r.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    assert me["role"] == "customer" and me["plan"] == "pro" and me["permissions"] == [] and me["name"] == "Priya S."


def test_login_bad_password_and_unknown_user_look_the_same(client):
    a = login(client, ALEX, "wrong-password")
    b = login(client, "nobody@nowhere.com", "whatever")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": "Incorrect email or password."}


def test_login_refused_for_user_without_password_inactive_or_deactivated_team_member(client, db):
    db.execute("UPDATE users SET hashed_password = NULL WHERE email = %s", (PRIYA,))
    assert login(client, PRIYA).status_code == 401
    db.execute("UPDATE users SET is_active = FALSE WHERE email = %s", (ALEX,))
    assert login(client, ALEX).status_code == 401
    db.execute("UPDATE users SET is_active = TRUE WHERE email = %s", (ALEX,))
    db.execute("UPDATE internal_team_members SET is_active = FALSE WHERE user_id = (SELECT id FROM users WHERE email = %s)", (ALEX,))
    assert login(client, ALEX).status_code == 401


def test_passwords_are_stored_hashed(db):
    h = db.execute("SELECT hashed_password FROM users WHERE email = %s", (PRIYA,)).fetchone()["hashed_password"]
    assert h.startswith("$argon2") and DEMO_PASSWORD not in h


def test_no_token_bad_token_expired_token(client, api):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    import time
    import jwt
    from config import settings

    expired = jwt.encode({"sub": str(api.user_id(ALEX)), "exp": int(time.time()) - 5}, settings.jwt_secret, algorithm="HS256")
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401
    forged = jwt.encode({"sub": str(api.user_id(ALEX)), "exp": int(time.time()) + 500}, "another-secret-another-secret-12345", algorithm="HS256")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_dev_header_needs_env_dev_and_flag(client, api):
    uid = api.user_id(ALEX)
    from config import settings

    assert client.get("/api/auth/me", headers={"X-Dev-User-Id": str(uid)}).status_code == 401
    settings.dev_auth_enabled = True
    try:
        assert client.get("/api/auth/me", headers={"X-Dev-User-Id": str(uid)}).status_code == 200
        settings.env = "prod"
        assert client.get("/api/auth/me", headers={"X-Dev-User-Id": str(uid)}).status_code == 401
    finally:
        settings.env = "dev"
        settings.dev_auth_enabled = False


def test_staff_id_cannot_act_as_customer_and_customer_cannot_act_as_staff(api):
    for staff in (ALEX, MORGAN):
        assert api.get(staff, "/api/tickets").status_code == 403
        assert api.post(staff, "/api/tickets", {"category": "Billing", "issue_type": "Change", "subject": "x", "description": "y"}).status_code == 403
        assert api.get(staff, "/api/tickets/summary").status_code == 403
    assert api.get(PRIYA, "/api/staff/tickets").status_code == 403
    assert api.get(PRIYA, "/api/staff/employees").status_code == 403
    assert api.get(PRIYA, "/api/admin/audit").status_code == 403
    assert api.post(PRIYA, "/api/staff/tickets/OPS-1042/assign", {"owner_id": 1}).status_code == 403


def test_error_shape_is_always_detail_string(client, api):
    r = api.post(PRIYA, "/api/tickets", {"category": "Billing"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    r = client.get("/api/tickets")
    assert r.status_code == 401 and isinstance(r.json()["detail"], str)
    assert api.get(PRIYA, "/api/tickets/OPS-999999").json() == {"detail": "Ticket not found."}

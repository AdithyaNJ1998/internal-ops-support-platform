def test_handoff_creates_scoped_session(client):
    from mock_voushify.app import _issue_handoff

    tok = _issue_handoff("u_1003")
    r = client.post("/api/customer/session", json={"token": tok})
    assert r.status_code == 200 and r.json()["customer"]["email"] == "sara.kim@example.com"
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/customer/me", headers=h).json()["user_id"] == "u_1003"
    # single use
    assert client.post("/api/customer/session", json={"token": tok}).status_code == 401


def test_bad_and_expired_tokens(client):
    import time

    from mock_voushify import app as mock

    assert client.post("/api/customer/session", json={"token": "made-up-token-123"}).status_code == 401
    tok = mock._issue_handoff("u_1001")
    mock.HANDOFFS[tok]["expires"] = time.time() - 1
    assert client.post("/api/customer/session", json={"token": tok}).status_code == 401


def test_customer_cannot_forge_token(client):
    import jwt

    forged = jwt.encode({"typ": "customer", "sub": "u_1001", "exp": 9999999999}, "wrong-secret", algorithm="HS256")
    assert client.get("/api/customer/tickets", headers={"Authorization": f"Bearer {forged}"}).status_code == 401

"""VoushifyClient against a fake transport: key on every call, staff email on changes, errors, 429, paging."""
import httpx
import pytest

from voushify_client import VoushifyClient, VoushifyError


def make(handler, sleeps=None):
    http = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))
    return VoushifyClient("http://api.test", "k-123", http=http, sleep=(sleeps.append if sleeps is not None else lambda s: None))


def test_writes_send_integer_user_ids_and_matching_staff_header():
    import json

    seen = {}

    def h(req):
        seen["path"] = req.url.path
        seen["header"] = req.headers.get("X-Acting-Staff-Email")
        seen["body"] = json.loads(req.content) if req.content else None
        return httpx.Response(200, json={"ok": True})

    c = make(h)
    c.merge_users(keep_user_id="u_1001", merge_user_id=1002, staff_email="ava@voushify.com", reason="dup")
    assert seen["body"]["keep_user_id"] == 1001
    assert seen["body"]["merge_user_id"] == 1002
    assert seen["body"]["acting_staff_email"] == "ava@voushify.com"
    assert seen["header"] == "ava@voushify.com"
    c.get_user("u_1009")
    assert seen["path"].endswith("/users/1009")
    c.close_consent_request("c_1", staff_email="ava@voushify.com")
    assert seen["path"].endswith("/consent-requests/c_1/close")
    assert seen["header"] == seen["body"]["acting_staff_email"] == "ava@voushify.com"
    c.resolve_reported_voush("v_1", action="hide", staff_email="ava@voushify.com")
    assert seen["body"]["action"] == "remove"


def test_mock_user_ids_are_integers_and_hide_is_rejected():
    from fastapi.testclient import TestClient

    from mock_voushify.app import app

    tc = TestClient(app)
    headers = {"X-Ops-Api-Key": "dev-mock-key"}
    user = tc.get("/ops/v1/users/1001", headers=headers)
    assert user.status_code == 200, user.text
    assert user.json()["id"] == 1001
    assert tc.get("/ops/v1/users/u_1001", headers=headers).json()["id"] == 1001
    staff = {**headers, "X-Acting-Staff-Email": "ava.agent@voushify.com"}
    bad = tc.post("/ops/v1/reported-voushes/v_502/resolve", headers=staff,
                  json={"action": "hide", "acting_staff_email": "ava.agent@voushify.com"})
    assert bad.status_code == 422
    mismatch = tc.post("/ops/v1/users/1004/status", headers=staff,
                       json={"account_status": "active", "acting_staff_email": "other@voushify.com",
                             "reason": "no"})
    assert mismatch.status_code == 422


def test_key_and_staff_email_headers():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(201, json={"id": "c_1", "status": "pending"})

    c = make(h)
    c.create_consent_request(user_id="u", ticket_reference="VS-1", staff_email="ava@voushify.com")
    assert seen[0].headers["X-Ops-Api-Key"] == "k-123"
    assert seen[0].headers["X-Acting-Staff-Email"] == "ava@voushify.com"
    assert b"ava@voushify.com" in seen[0].content
    with pytest.raises(ValueError):
        c._request("POST", "/x")


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_errors_carry_detail(status):
    c = make(lambda r: httpx.Response(status, json={"detail": f"nope {status}"}))
    with pytest.raises(VoushifyError) as e:
        c.get_user("u")
    assert e.value.status == status and e.value.detail == f"nope {status}"


def test_429_retry_after_honoured():
    calls, sleeps = [], []

    def h(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"detail": "slow down"})
        return httpx.Response(200, json={"id": "u"})

    assert make(h, sleeps).get_user("u") == {"id": "u"} and sleeps == [2.0]


def test_429_too_long_raises():
    c = make(lambda r: httpx.Response(429, headers={"Retry-After": "120"}, json={"detail": "later"}))
    with pytest.raises(VoushifyError) as e:
        c.get_user("u")
    assert e.value.status == 429 and e.value.retry_after == 120


def test_paging_walks_all_pages():
    data = [{"id": i} for i in range(250)]

    def h(req):
        p, s = int(req.url.params["page"]), int(req.url.params["page_size"])
        return httpx.Response(200, json={"items": data[(p - 1) * s:p * s], "total": 250, "page": p, "page_size": s})

    assert len(make(h).list_user_voushes("u", "VS-1")) == 250


def test_network_error():
    def h(req):
        raise httpx.ConnectError("down")

    with pytest.raises(VoushifyError) as e:
        make(h).get_user("u")
    assert e.value.status == 503


def test_mock_requires_key():
    from fastapi.testclient import TestClient

    from mock_voushify.app import app

    tc = TestClient(app)
    assert tc.get("/ops/v1/users/u_1001").status_code == 401
    assert tc.get("/ops/v1/users/u_1001", headers={"X-Ops-Api-Key": "wrong"}).status_code == 403

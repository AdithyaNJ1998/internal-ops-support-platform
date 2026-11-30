"""VoushifyClient against a fake transport: key on every call, staff email on changes, errors, 429, paging."""
import httpx
import pytest

from voushify_client import VoushifyClient, VoushifyError


def make(handler, sleeps=None):
    http = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))
    return VoushifyClient("https://api.test", "k-123", http=http, sleep=(sleeps.append if sleeps is not None else lambda s: None))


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

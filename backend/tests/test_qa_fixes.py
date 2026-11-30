"""Fixes from the Voushify QA pass: API tolerance, consent, sort, categories, sync errors."""
import httpx

from normalize import as_id, is_reported, normalize_record, with_reports, with_verification
from voushify_client import VoushifyClient, VoushifyError


def test_ids_and_reports_and_verification_shapes():
    assert as_id(1001) == "1001" and as_id(" u_1001 ") == "u_1001"
    both = normalize_record({"id": 42, "reports": [{"reason": "Spam", "reported_at": "2026-09-19T12:00:00+00:00"}]})
    assert both["id"] == "42" and both["reported"] is True and both["report_reason"] == "Spam"
    legacy = with_reports({"reported": True, "report_reason": "Harassment"})
    assert is_reported(legacy) and legacy["reports"][0]["reason"] == "Harassment"
    assert is_reported({"reports": []}) is False
    split = with_verification({"email_verified": True, "phone_verified": False, "id_verified": False, "verified": True})
    assert split["verified"] is False and split["email_verified"] is True
    copied = with_verification({"verified": True})
    assert copied["email_verified"] and copied["phone_verified"] and copied["id_verified"]


def test_list_users_sends_email_not_q():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["query"] = request.url.query.decode()
        return httpx.Response(200, json={"items": [], "total": 0, "page": 1, "page_size": 20})

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://voushify.test")
    VoushifyClient("http://voushify.test", "k", http=http).list_users("maya@example.com")
    assert "email=maya%40example.com" in seen["query"]
    assert "q=" not in seen["query"]


def test_integer_customer_ids_do_not_break_ticket_counts(client, api, db):
    db.execute(
        "INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description) "
        "VALUES ('42', 'num@example.com', 'Numeric', 'billing', 'Subject here', 'Long enough description.')")
    from main import app
    from voushify_client import get_voushify

    class Fake:
        def list_users(self, q, page, page_size):
            return {"items": [{"id": 42, "email": "num@example.com", "name": "Numeric", "verified": False}],
                    "total": 1, "page": page, "page_size": page_size}

        def get_user(self, user_id):
            if as_id(user_id) not in ("42", "u_42"):
                raise VoushifyError(404, "No such user.")
            return {"id": 42, "email": "num@example.com", "name": "Numeric", "plan": "basic",
                    "email_verified": True, "phone_verified": False, "id_verified": False}

    app.dependency_overrides[get_voushify] = lambda: Fake()
    try:
        h = api.staff("ava.agent")
        listed = client.get("/api/staff/customers", params={"q": "num@"}, headers=h)
        assert listed.status_code == 200, listed.text
        row = listed.json()["items"][0]
        assert row["id"] == "42" and row["ticket_counts"]["total"] == 1
        detail = client.get("/api/staff/customers/42", headers=h)
        assert detail.status_code == 200, detail.text
        assert detail.json()["profile"]["id"] == "42"
        assert detail.json()["profile"]["email_verified"] is True
        assert detail.json()["tickets"]
    finally:
        app.dependency_overrides.pop(get_voushify, None)


def test_voush_payload_includes_reports_list(client, api):
    ref = api.new_ticket(topic="sharing_reports")
    items = client.get(f"/api/staff/tickets/{ref}/voushes", headers=api.staff("ava.agent")).json()["items"]
    reported = next(v for v in items if v["id"] == "v_502")
    assert reported["reported"] is True
    assert reported["reports"] and reported["reports"][0]["reason"] == "Harassment"
    clean = next(v for v in items if v["id"] == "v_501")
    assert clean["reports"] == [] and clean["reported"] is False


def test_remove_action_and_hide_alias(client, api):
    from mock_voushify import app as mock

    h = api.staff("ava.agent")
    removed = client.post("/api/staff/reported-voushes/v_509/resolve", headers=h, json={"action": "remove"})
    assert removed.status_code == 200, removed.text
    assert removed.json()["action"] == "remove" and removed.json()["hidden"] is True
    assert mock.VOUSHES["v_509"]["hidden"] is True


def test_resolving_closes_open_consent(client, api):
    from mock_voushify import app as mock

    ref = api.new_ticket(topic="voush_requests")
    h = api.staff("ava.agent")
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    assert client.post(f"/api/staff/tickets/{ref}/consent", headers=h).status_code == 201
    cid = next(iter(mock.CONSENTS))
    assert mock.CONSENTS[cid]["status"] == "pending"
    done = client.post(f"/api/staff/tickets/{ref}/status", headers=h,
                       json={"status": "resolved", "note": "Nothing further to do."})
    assert done.status_code == 200, done.text
    detail = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    assert detail["consent"]["status"] == "closed"
    assert mock.CONSENTS[cid]["status"] == "closed"


def test_reported_sync_error_is_visible(client, api, monkeypatch):
    import reported_tickets
    from config import settings

    monkeypatch.setattr(settings, "reported_voush_tickets", True)
    reported_tickets._last_sync = 0.0

    def boom(*_a, **_k):
        raise VoushifyError(503, "Voushify is not reachable right now.")

    monkeypatch.setattr(reported_tickets, "get_voushify", lambda: None)
    monkeypatch.setattr("reported_tickets.VoushifyClient", VoushifyClient, raising=False)

    def sync_fail(client=None, force=False):
        raise VoushifyError(503, "Voushify is not reachable right now.")

    monkeypatch.setattr(reported_tickets, "sync", sync_fail)
    # The route imports sync from the module at call time, so patching the function is enough
    # only if the route looks up reported_tickets.sync after import. It does: `import reported_tickets`.
    listed = client.get("/api/staff/tickets", headers=api.staff("mia.manager"))
    assert listed.status_code == 200, listed.text
    assert "not reachable" in (listed.json().get("reported_sync_error") or "")
    failed = client.post("/api/staff/reported-voushes/sync", headers=api.staff("mia.manager"))
    assert failed.status_code == 502


def test_queue_sorts_by_ticket_number_across_pages(client, api, db):
    first = api.new_ticket()
    second = api.new_ticket()
    db.execute("UPDATE tickets SET updated_at = now() + interval '1 hour' WHERE reference = %s", (first,))
    page = client.get("/api/staff/tickets", params={"limit": 1, "status": "open,in_progress,waiting_on_user,request_sent,accepted,declined,completed"},
                      headers=api.staff("mia.manager")).json()
    assert page["items"][0]["reference"] == second
    assert page["total"] >= 2


def test_change_category_is_logged(client, api):
    ref = api.new_ticket(topic="billing")
    h = api.staff("ava.agent")
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    r = client.post(f"/api/staff/tickets/{ref}/topic", headers=h, json={"topic": "other"})
    assert r.status_code == 200, r.text
    assert r.json()["topic"] == "other"
    detail = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    assert any(e["kind"] == "topic_changed" and e["new_value"] == "other" for e in detail["timeline"] if e["type"] == "event")
    assert client.post(f"/api/staff/tickets/{ref}/topic", headers=api.staff("ben.agent"), json={"topic": "billing"}).status_code == 403


def test_delete_category_moves_and_restore_puts_them_back(client, api):
    h = api.staff("alex.admin")
    ref = api.new_ticket(topic="billing")
    assert client.patch("/api/admin/categories/billing", headers=h, json={"is_active": False}).status_code == 200
    moved = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    assert moved["topic"] == "uncategorized"
    assert any(e["kind"] == "topic_changed" and e["old_value"] == "billing" for e in moved["timeline"] if e["type"] == "event")
    assert client.patch("/api/admin/categories/billing", headers=h, json={"is_active": True}).status_code == 200
    back = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    assert back["topic"] == "billing"


def test_hiding_voush_category_keeps_voush_access(client, api):
    h = api.staff("alex.admin")
    ref = api.new_ticket(topic="sharing_reports")
    assert client.patch("/api/admin/categories/sharing_reports", headers=h, json={"is_active": False}).status_code == 200
    detail = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    assert detail["topic"] == "sharing_reports" and detail["voush_topic"] is True
    voushes = client.get(f"/api/staff/tickets/{ref}/voushes", headers=h).json()
    assert voushes["voush_content"] is True
    client.patch("/api/admin/categories/sharing_reports", headers=h, json={"is_active": True})


def test_moderating_from_legacy_queue_resolves_the_ticket(client, api, monkeypatch):
    import reported_tickets
    from config import settings

    monkeypatch.setattr(settings, "reported_voush_tickets", True)
    reported_tickets._last_sync = 0.0
    made = reported_tickets.sync(force=True)
    assert made
    h = api.staff("ava.agent")
    r = client.post("/api/staff/reported-voushes/v_502/resolve", headers=h, json={"action": "remove", "note": "Taken down."})
    assert r.status_code == 200, r.text
    ref = r.json().get("ticket")
    assert ref
    assert client.get(f"/api/staff/tickets/{ref}", headers=h).json()["status"] == "resolved"


def test_report_timezone_is_used_for_overview(client, api, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "report_timezone", "Europe/London")
    ov = client.get("/api/staff/overview", params={"range": "today"}, headers=api.staff("mia.manager"))
    assert ov.status_code == 200, ov.text
    assert ov.json()["report_timezone"] == "Europe/London"
    assert "period_total" in ov.json() and ov.json()["period_total"] == ov.json()["total_month"]

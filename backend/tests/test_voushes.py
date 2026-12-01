import pytest


def _ticket(api, topic, user="u_1001"):
    return api.new_ticket(user, topic=topic)


@pytest.mark.parametrize("topic", ["billing", "account_login", "verification", "other"])
def test_non_voush_topics_show_nothing(client, api, topic):
    ref = _ticket(api, topic)
    r = client.get(f"/api/staff/tickets/{ref}/voushes", headers=api.staff("sam.superadmin")).json()
    assert r["voush_content"] is False and r["items"] == []
    client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff("ava.agent"))
    assert client.post(f"/api/staff/tickets/{ref}/consent", headers=api.staff("ava.agent")).status_code == 422


def test_gating_by_type(client, api):
    ref = _ticket(api, "sharing_reports")
    r = client.get(f"/api/staff/tickets/{ref}/voushes", headers=api.staff("ava.agent")).json()
    by = {v["id"]: v for v in r["items"]}
    assert by["v_502"]["text_visible"] and "scammer" in by["v_502"]["text"]      # public + reported
    assert by["v_501"]["text"] is None                                            # public, not reported
    assert by["v_503"]["text"] is None and by["v_504"]["text"] is None            # network/restricted, no consent
    assert by["v_505"]["text"] is None and by["v_505"]["hidden_reason"]           # other type: never
    assert by["v_503"]["author_name"] is None


def test_superadmin_gets_no_bypass(client, api):
    ref = _ticket(api, "voush_requests")
    by = {v["id"]: v for v in client.get(f"/api/staff/tickets/{ref}/voushes", headers=api.staff("sam.superadmin")).json()["items"]}
    assert by["v_504"]["text"] is None


def test_consent_flow(client, api):
    import mailer
    from mock_voushify import app as mock

    ref = _ticket(api, "voush_requests")
    h = api.staff("ava.agent")
    # must own the ticket first
    assert client.post(f"/api/staff/tickets/{ref}/consent", headers=h).status_code == 403
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    assert client.get(f"/api/staff/tickets/{ref}/voushes", headers=h).json()["can_request_consent"] is True
    assert client.post(f"/api/staff/tickets/{ref}/consent", headers=h).status_code == 201
    assert client.post(f"/api/staff/tickets/{ref}/consent", headers=h).status_code == 409
    (cid, c), = mock.CONSENTS.items()
    assert c["requested_by"] == "ava.agent@voushify.com" and c["ticket_reference"] == ref
    sent = [m for m in mailer.OUTBOX if m["kind"] == "consent_request"]
    assert sent and sent[0]["subject"].startswith(f"[{ref}]")
    assert client.get(f"/api/staff/tickets/{ref}/consent", headers=h).json()["consent"]["status"] == "pending"
    # customer grants it inside Voushify; we poll
    mock.CONSENTS[cid]["status"] = "granted"
    r = client.get(f"/api/staff/tickets/{ref}/voushes", headers=h).json()
    by = {v["id"]: v for v in r["items"]}
    assert r["consent"]["status"] == "granted"
    assert by["v_503"]["text"] and by["v_504"]["text"]
    assert by["v_505"]["text"] is None and by["v_501"]["text"] is None   # still never
    detail = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    assert detail["consent"]["status"] == "granted"


def test_declined_consent_keeps_hidden_and_allows_new_request(client, api):
    from mock_voushify import app as mock

    ref = _ticket(api, "voush_requests")
    h = api.staff("mia.manager")
    client.post(f"/api/staff/tickets/{ref}/consent", headers=h)
    next(iter(mock.CONSENTS.values()))["status"] = "declined"
    r = client.get(f"/api/staff/tickets/{ref}/voushes", headers=h).json()
    assert r["consent"]["status"] == "declined" and all(v["text"] is None for v in r["items"] if v["type"] != "public")
    assert client.post(f"/api/staff/tickets/{ref}/consent", headers=h).status_code == 201


def test_reported_queue(client, api):
    r = client.get("/api/staff/reported-voushes", headers=api.staff("ava.agent")).json()
    assert r["total"] == 3 and {i["id"] for i in r["items"]} == {"v_502", "v_507", "v_509"}
    assert all(i["text"] for i in r["items"])
    assert client.get("/api/staff/reported-voushes").status_code == 401


def test_customer_profile_via_api(client, api):
    ref = _ticket(api, "billing")
    p = client.get(f"/api/staff/tickets/{ref}/customer", headers=api.staff("ava.agent")).json()
    assert p["email"] == "maya.patel@example.com" and p["plan"] == "pro"


def test_no_customer_data_tables(db):
    names = {r["table_name"] for r in db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")}
    assert names == {"staff", "tickets", "ticket_messages", "ticket_events", "ticket_attachments", "consent_requests",
                     "role_permissions", "role_permissions_seeded", "ticket_categories", "ticket_categories_seeded",
                     "ticket_past_owners", "fix_tool_runs",
                     "plan_change_requests", "reda_rest_seeded",
                    "roles", "action_requests", "reported_voush_tickets", "nov3_seeded", "agent_types_seeded",
                    "manager_category_permission_seeded"}

def test_api_itself_withholds_text(client, api):
    """Voushify's API applies the rule: disallowed text never reaches us."""
    from voushify_client import get_voushify

    ref = _ticket(api, "voush_requests")
    raw = {v["id"]: v for v in get_voushify().list_user_voushes("u_1001", ref)}
    assert raw["v_502"]["text"] and raw["v_502"]["content_allowed"]
    for vid in ("v_501", "v_503", "v_504", "v_505"):
        assert raw[vid]["text"] is None and raw[vid]["author_name"] is None and raw[vid]["attachments"] == []


def test_attachments_follow_the_same_rule(client, api):
    from mock_voushify import app as mock

    ref = _ticket(api, "voush_requests")
    h = api.staff("ava.agent")
    url = f"/api/staff/tickets/{ref}/voushes/v_503/attachments/v_503_a1"
    assert client.get(url, headers=h).status_code == 403
    client.post(f"/api/staff/tickets/{ref}/take", headers=h)
    client.post(f"/api/staff/tickets/{ref}/consent", headers=h)
    next(iter(mock.CONSENTS.values()))["status"] = "granted"
    items = {v["id"]: v for v in client.get(f"/api/staff/tickets/{ref}/voushes", headers=h).json()["items"]}
    assert items["v_503"]["attachments"][0]["file_name"] == "reference.pdf"
    r = client.get(url, headers=h)
    assert r.status_code == 200 and r.content.startswith(b"Mock attachment")
    billing = _ticket(api, "billing")
    assert client.get(f"/api/staff/tickets/{billing}/voushes/v_503/attachments/v_503_a1", headers=h).status_code == 403


def test_moderate_reported_voush(client, api):
    from mock_voushify import app as mock

    h = api.staff("ava.agent")
    r = client.post("/api/staff/reported-voushes/v_502/resolve", headers=h, json={"action": "remove"})
    assert r.status_code == 200 and r.json()["action"] == "remove" and r.json()["hidden"] is True
    assert mock.VOUSHES["v_502"]["report_resolution"]["by"] == "ava.agent@voushify.com"
    assert client.post("/api/staff/reported-voushes/v_507/resolve", headers=h, json={"action": "dismiss"}).status_code == 200
    left = client.get("/api/staff/reported-voushes", headers=h).json()
    assert {i["id"] for i in left["items"]} == {"v_509"}
    assert client.post("/api/staff/reported-voushes/v_503/resolve", headers=h, json={"action": "remove"}).status_code == 404
    assert client.post("/api/staff/reported-voushes/v_509/resolve", headers=h, json={"action": "hide"}).status_code == 422
    assert client.post("/api/staff/reported-voushes/v_509/resolve", headers=h, json={"action": "delete"}).status_code == 422


def test_profile_has_voush_counts(client, api):
    ref = _ticket(api, "billing")
    p = client.get(f"/api/staff/tickets/{ref}/customer", headers=api.staff("ava.agent")).json()
    assert p["voush_counts"]["total"] == 5 and p["voush_counts"]["network"] == 1

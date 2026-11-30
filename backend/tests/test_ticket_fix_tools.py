"""Fix tools on the ticket page: suggested by topic, run against the ticket's customer, logged on the ticket."""
from mock_voushify import app as mock


def _tools(client, api, ref, who="sam.superadmin"):
    return client.get(f"/api/staff/tickets/{ref}/fix-tools", headers=api.staff(who)).json()


def _run(client, api, ref, key, values=None, who="sam.superadmin", reason="Customer asked on the ticket"):
    return client.post(f"/api/staff/tickets/{ref}/fix-tools/{key}", headers=api.staff(who),
                       json={"values": values or {}, "reason": reason})


def test_suggested_follow_the_topic(client, api):
    ref = api.new_ticket(topic="billing")
    d = _tools(client, api, ref)
    assert d["can_use"] is True and d["customer"]["id"] == "u_1001"
    assert [t["key"] for t in d["suggested"]] == ["change_plan", "refund"]
    assert {t["key"] for t in d["suggested"] + d["other"]} == {
        "password_reset", "change_email", "verify_manually", "change_plan", "refund", "hide_reported_voush",
        "dismiss_voush_report", "merge_accounts", "set_account_status"}
    plan = next(t for t in d["suggested"] if t["key"] == "change_plan")
    assert "pro" not in plan["fields"][0]["options"]  # Maya is already on pro
    assert next(t for t in d["other"] if t["key"] == "verify_manually")["unavailable"] == "Already verified."


def test_each_role_sees_only_its_tools(client, api, db):
    """Nov 3: a role only sees the tools it may use. Admin has none; an agent without billing sees no billing tools."""
    import permissions
    ref = api.new_ticket()
    d = _tools(client, api, ref, "alex.admin")
    assert d["can_use"] is False and d["suggested"] == [] and d["other"] == []
    assert _run(client, api, ref, "password_reset", who="alex.admin").status_code == 403
    db.execute("DELETE FROM role_permissions WHERE role = 'agent' AND permission = 'manageBilling'")
    permissions.invalidate()
    keys = {t["key"] for t in _tools(client, api, ref, "ava.agent")["suggested"] + _tools(client, api, ref, "ava.agent")["other"]}
    assert "refund" not in keys and "change_plan" not in keys and "password_reset" in keys
    assert _run(client, api, ref, "refund", {"amount": "5"}, who="ava.agent").status_code == 403


def test_change_plan_runs_and_is_logged_on_the_ticket(client, api):
    ref = api.new_ticket(topic="billing_plan")
    r = _run(client, api, ref, "change_plan", {"plan": "premium"})
    assert r.status_code == 200 and r.json()["summary"] == "Plan changed from pro to premium"
    assert mock.USERS["u_1001"]["plan"] == "premium"
    d = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("sam.superadmin")).json()
    ev = [e for e in d["timeline"] if e["type"] == "event" and e["kind"] == "fix_tool_used"]
    assert ev and ev[-1]["old_value"] == "Change plan" and ev[-1]["actor"] == "Sam Superadmin"
    assert _tools(client, api, ref)["recent"][0]["summary"] == "Plan changed from pro to premium"


def test_refund_email_reset_and_checks(client, api):
    ref = api.new_ticket()
    assert _run(client, api, ref, "refund", {"amount": "25"}).json()["summary"].startswith("Refunded 25.00 USD")
    assert _run(client, api, ref, "refund", {"amount": "9000"}).status_code == 422
    assert _run(client, api, ref, "refund", {"amount": "abc"}).status_code == 422
    assert _run(client, api, ref, "change_email", {"new_email": "leo.martins@example.com"}).status_code == 409
    assert _run(client, api, ref, "change_email", {"new_email": "maya@new.example"}).json()["summary"].endswith("maya@new.example")
    assert "maya@new.example" in _run(client, api, ref, "password_reset").json()["summary"]
    assert _run(client, api, ref, "password_reset", reason="hi").status_code == 422  # reason too short
    assert _run(client, api, ref, "nope").status_code == 404


def test_hide_reported_voush_and_suspend(client, api):
    ref = api.new_ticket(topic="sharing_reports")
    tool = next(t for t in _tools(client, api, ref)["suggested"] if t["key"] == "hide_reported_voush")
    assert [o["value"] for o in tool["fields"][0]["options"]] == ["v_502"]
    assert _run(client, api, ref, "hide_reported_voush", {"voush_id": "v_507"}).status_code == 422  # Leo's, not Maya's
    assert _run(client, api, ref, "hide_reported_voush", {"voush_id": "v_502"}).status_code == 200
    assert mock.VOUSHES["v_502"]["hidden"] is True
    assert _run(client, api, ref, "set_account_status").json()["summary"] == "Account suspended"
    tools = _tools(client, api, ref)
    t = next(t for t in tools["suggested"] + tools["other"] if t["key"] == "set_account_status")
    assert t["label"] == "Reactivate account"


def test_merge_duplicate_into_ticket_customer(client, api):
    ref = api.new_ticket()
    r = _run(client, api, ref, "merge_accounts", {"other_user_id": "u_1002"})
    assert r.status_code == 200 and "Leo Martins" in r.json()["summary"]
    assert mock.USERS["u_1002"]["account_status"] == "merged"
    assert _run(client, api, ref, "merge_accounts", {"other_user_id": "u_1001"}).status_code == 422

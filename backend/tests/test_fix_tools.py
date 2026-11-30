"""Fix tools: merge two customer accounts, reactivate or suspend one. Super Admin only by default."""
from mock_voushify import app as mock

BASE = "/api/staff/fix-tools"


def test_only_approvers_with_fix_tools(client, api):
    # Nov 3: agents use the tools on the ticket page (with approval); this page is for managers and up
    for who in ("ava.agent", "alex.admin"):
        assert client.get(BASE, headers=api.staff(who)).status_code == 403
    assert client.get(BASE, headers=api.staff("mia.manager")).status_code == 200
    r = client.get(BASE, headers=api.staff("sam.superadmin"))
    assert r.status_code == 200 and {t["key"] for t in r.json()} == {"merge_accounts", "set_account_status"}
    body = {"keep_user_id": "u_1001", "merge_user_id": "u_1002", "reason": "Same person"}
    assert client.post(f"{BASE}/merge-accounts", json=body, headers=api.staff("ava.agent")).status_code == 403


def test_merge_preview_and_run(client, api):
    sam = api.staff("sam.superadmin")
    ref = api.new_ticket("u_1002", topic="billing")
    p = client.get(f"{BASE}/merge-accounts/preview?keep=u_1001&merge=u_1002", headers=sam).json()
    n = p["merge"]["ticket_counts"]["total"]
    assert n >= 1 and p["will_move"] == {"voushes": 2, "tickets": n}
    assert p["warnings"]  # different name and email, different plan
    before = mock._counts("u_1001")["total"]
    r = client.post(f"{BASE}/merge-accounts", headers=sam,
                    json={"keep_user_id": "u_1001", "merge_user_id": "u_1002", "reason": "Leo signed up twice"})
    assert r.status_code == 200, r.text
    assert ref in r.json()["moved_tickets"] and len(r.json()["moved_tickets"]) == n and r.json()["moved_voushes"] == 2
    assert mock._counts("u_1001")["total"] == before + 2
    assert mock.USERS["u_1002"]["account_status"] == "merged"
    # the ticket now belongs to the kept customer, with an event on its timeline
    d = client.get(f"/api/staff/tickets/{ref}", headers=sam).json()
    assert d["customer_user_id"] == "u_1001"
    assert any(i["type"] == "event" and i["kind"] == "customer_merged" for i in d["timeline"])
    # logged, and cannot be done twice
    runs = client.get(f"{BASE}/runs", headers=sam).json()
    assert runs[0]["tool"] == "merge_accounts" and runs[0]["staff_email"] == "sam.superadmin@voushify.com"
    again = client.post(f"{BASE}/merge-accounts", headers=sam,
                        json={"keep_user_id": "u_1001", "merge_user_id": "u_1002", "reason": "Leo signed up twice"})
    assert again.status_code == 409


def test_merge_bad_input(client, api):
    sam = api.staff("sam.superadmin")
    assert client.get(f"{BASE}/merge-accounts/preview?keep=u_1001&merge=u_1001", headers=sam).status_code == 422
    assert client.get(f"{BASE}/merge-accounts/preview?keep=u_1001&merge=u_nope", headers=sam).status_code == 404
    r = client.post(f"{BASE}/merge-accounts", headers=sam, json={"keep_user_id": "u_1001", "merge_user_id": "u_1003", "reason": ""})
    assert r.status_code == 422


def test_reactivate_and_suspend(client, api):
    sam = api.staff("sam.superadmin")
    assert client.get(f"{BASE}/account-status/preview?user_id=u_1004", headers=sam).json()["user"]["account_status"] == "suspended"
    r = client.post(f"{BASE}/account-status", headers=sam, json={"user_id": "u_1004", "account_status": "active", "reason": "Appeal accepted"})
    assert r.status_code == 200 and r.json()["before"] == "suspended" and r.json()["after"] == "active"
    assert mock.USERS["u_1004"]["account_status"] == "active"
    assert client.post(f"{BASE}/account-status", headers=sam, json={"user_id": "u_1004", "account_status": "active", "reason": "again!"}).status_code == 409


def test_permission_can_be_granted(client, api):
    sam = api.staff("sam.superadmin")
    from permissions import DEFAULT_MATRIX
    client.put("/api/staff/role-permissions", headers=sam, json={"roles": {"admin": [*DEFAULT_MATRIX["admin"], "useFixTools"]}})
    assert client.get(BASE, headers=api.staff("alex.admin")).status_code == 200

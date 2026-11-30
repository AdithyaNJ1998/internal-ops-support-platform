"""15 Nov: export the company report for dates you pick; only Super Admin adds roles, ticking what each
role can do from a checklist."""
from datetime import timedelta

from routes.business import _today


def test_business_custom_dates_view_and_csv(client, api):
    h = api.staff("alex.admin")
    t = _today()
    frm, to = (t - timedelta(days=20)).isoformat(), (t - timedelta(days=11)).isoformat()
    d = client.get(f"/api/staff/business/summary?period=custom&date_from={frm}&date_to={to}", headers=h).json()
    assert d["date_from"] == frm and d["date_to"] == to and len(d["daily"]) == 10
    assert d["previous"] == {"date_from": (t - timedelta(days=30)).isoformat(), "date_to": (t - timedelta(days=21)).isoformat()}
    r = client.get(f"/api/staff/business/export.csv?period=custom&kind=detailed&date_from={frm}&date_to={to}", headers=h)
    assert r.status_code == 200 and f"{frm}-to-{to}" in r.headers["content-disposition"]
    lines = r.text.strip().splitlines()
    assert lines[2].startswith(frm) and lines[-1].startswith(to) and len(lines) == 12
    s = client.get(f"/api/staff/business/export.csv?period=custom&kind=summary&date_from={frm}&date_to={to}", headers=h)
    assert s.status_code == 200 and "Custom dates" in s.text.splitlines()[0]


def test_business_custom_dates_checked(client, api):
    h = api.staff("alex.admin")
    t = _today()
    base = "/api/staff/business/summary?period=custom"
    assert client.get(base, headers=h).status_code == 422
    assert client.get(f"{base}&date_from={t}&date_to={t - timedelta(days=1)}", headers=h).status_code == 422
    assert client.get(f"{base}&date_from={t}&date_to={t + timedelta(days=1)}", headers=h).status_code == 422
    assert client.get(f"{base}&date_from={t - timedelta(days=400)}&date_to={t}", headers=h).status_code == 422
    assert client.get(f"{base}&date_from={t}&date_to={t}", headers=h).status_code == 200


def test_new_role_with_checklist_superadmin_only(client, api):
    sam = api.staff("sam.superadmin")
    every = client.get("/api/staff/role-permissions", headers=sam).json()["permissions"]
    r = client.post("/api/admin/roles", headers=sam, json={"label": "Support lead", "rank": 10,
                                                          "permissions": ["viewTickets", "reply", "assign", "viewReports"]})
    assert r.status_code == 201 and r.json()["rank"] == 10
    assert sorted(r.json()["permissions"]) == ["assign", "reply", "viewReports", "viewTickets"]
    # a Super Admin can tick anything, and the role shows in the table for admins (it ranks below them)
    assert client.post("/api/admin/roles", headers=sam, json={"label": "Everything", "permissions": every}).status_code == 201
    m = client.get("/api/staff/role-permissions", headers=api.staff("alex.admin")).json()
    assert any(x["role"] == "support_lead" and x["editable"] for x in m["roles"])
    # admins and managers can't add or delete roles
    for who in ("alex.admin", "mia.manager"):
        assert client.post("/api/admin/roles", headers=api.staff(who), json={"label": "Nope", "permissions": []}).status_code == 403
    assert client.delete("/api/admin/roles/support_lead", headers=api.staff("alex.admin")).status_code == 403
    assert client.delete("/api/admin/roles/support_lead", headers=sam).status_code == 204


# ---- Nov 3 transcript follow-ups ------------------------------------------------------------

def _login(client, email):
    tok = client.post("/api/auth/login", json={"email": email, "password": "LongEnough123"}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def _make_staff(client, api, email, name, role):
    r = client.post("/api/admin/staff", headers=api.staff("sam.superadmin"),
                    json={"email": email, "name": name, "role": role, "password": "LongEnough123"})
    assert r.status_code == 201, r.text


def test_agent_types_see_only_their_tools_and_get_matching_tickets(client, api, db, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "auto_assign", True)
    roles = {r["role"]: r for r in client.get("/api/roles", headers=api.staff("sam.superadmin")).json()}
    assert {"billing_agent", "trust_agent", "it_agent"} <= set(roles)
    assert roles["billing_agent"]["handles_tickets"] and roles["billing_agent"]["rank"] == 10
    _make_staff(client, api, "bill.billing@voushify.com", "Bill Billing", "billing_agent")
    _make_staff(client, api, "ida.it@voushify.com", "Ida IT", "it_agent")
    # only the specialists get tickets now, so the routing shows
    db.execute("UPDATE staff SET is_active = false WHERE role IN ('agent', 'manager', 'superadmin')")
    billing = api.new_ticket(topic="billing")
    login = api.new_ticket(topic="account_login")

    def owner(ref):
        return db.execute("SELECT s.name FROM tickets t JOIN staff s ON s.id = t.owner_id WHERE t.reference = %s",
                          (ref,)).fetchone()["name"]

    assert owner(billing) == "Bill Billing" and owner(login) == "Ida IT"
    tools = client.get(f"/api/staff/tickets/{billing}/fix-tools", headers=_login(client, "bill.billing@voushify.com")).json()
    keys = {t["key"] for t in tools["suggested"] + tools["other"]}
    assert keys == {"change_plan", "refund"}
    tools = client.get(f"/api/staff/tickets/{login}/fix-tools", headers=_login(client, "ida.it@voushify.com")).json()
    keys = {t["key"] for t in tools["suggested"] + tools["other"]}
    assert keys == {"password_reset", "change_email", "verify_manually", "merge_accounts"}


def test_resolving_needs_a_note_that_the_customer_gets(client, api):
    import mailer

    ref = api.new_ticket(topic="billing")
    h = api.staff("mia.manager")
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=h, json={"status": "resolved"})
    assert r.status_code == 422
    mailer.OUTBOX.clear()
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=h,
                    json={"status": "resolved", "note": "Refunded 9 USD for the double charge."})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    mail = [m for m in mailer.OUTBOX if m["kind"] == "ticket_resolved"]
    assert len(mail) == 1 and "Refunded 9 USD" in mail[0]["body"]
    mine = client.get(f"/api/customer/tickets/{ref}", headers=api.customer()).json()
    assert any("Refunded 9 USD" in (m.get("body") or "") for m in mine["timeline"])


def test_reported_voush_resolution_is_an_internal_decision(client, api, monkeypatch):
    import mailer
    import reported_tickets
    from config import settings

    monkeypatch.setattr(settings, "reported_voush_tickets", True)
    ref = reported_tickets.sync(force=True)[0]
    mailer.OUTBOX.clear()
    h = api.staff("mia.manager")
    r = client.post(f"/api/staff/tickets/{ref}/status", headers=h,
                    json={"status": "resolved", "note": "Harassment: hid the voush and suspended the author."})
    assert r.status_code == 200
    d = client.get(f"/api/staff/tickets/{ref}", headers=h).json()
    notes = [m for m in d["timeline"] if "Decision: Harassment" in (m.get("body") or "")]
    assert notes and notes[0]["visibility"] == "internal"
    assert not [m for m in mailer.OUTBOX if m["kind"] == "ticket_resolved"]


def test_unanswered_approval_expires(client, api, db):
    ref = api.new_ticket(topic="billing")
    assert client.post(f"/api/staff/tickets/{ref}/take", headers=api.staff("ava.agent")).status_code == 200
    r = client.post(f"/api/staff/tickets/{ref}/fix-tools/refund", headers=api.staff("ava.agent"),
                    json={"values": {"amount": "20"}, "reason": "Charged twice"})
    assert r.json()["requested"] is True
    db.execute("UPDATE action_requests SET created_at = now() - interval '4 days' WHERE status = 'pending' "
               "AND reason = 'Charged twice'")
    lst = client.get("/api/staff/approvals?status=all", headers=api.staff("mia.manager")).json()
    mine = next(x for x in lst["items"] if x["ticket_reference"] == ref)
    assert mine["status"] == "expired" and "No manager answered" in mine["decision_note"]
    d = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("mia.manager")).json()
    assert d["status"] == "in_progress" and any(e.get("kind") == "approval_expired" for e in d["timeline"])
    # the agent can ask again
    r = client.post(f"/api/staff/tickets/{ref}/fix-tools/refund", headers=api.staff("ava.agent"),
                    json={"values": {"amount": "20"}, "reason": "Charged twice, asking again"})
    assert r.status_code == 200 and r.json()["requested"] is True

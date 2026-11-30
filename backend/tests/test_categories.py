"""Ticket categories: Reda's 27 Oct list is seeded, admins can edit it, customers only see visible ones."""


def _topics(client, api):
    r = client.get("/api/customer/topics", headers=api.customer())
    assert r.status_code == 200, r.text
    return {t["value"]: t for t in r.json()}

def test_seeded_list(client, api):
    t = _topics(client, api)
    groups = {x["group"] for x in t.values()}
    assert groups == {"Payment and billing", "Technical issue", "Voush operations", "Satisfaction and suggestions", "Other"}
    assert t["uncategorized"]["label"] == "Others"
    assert t["other"]["label"] == "Other technical issue"
    assert "referrals" not in t  # placeholder, hidden until the program launches
    assert all(k in t for k in ("billing", "account_login", "verification", "voush_requests", "sharing_reports"))


def test_who_can_edit(client, api):
    body = {
        "label": "Gift cards",
        "group_label": "Payment and billing"
    }

    # Agents cannot manage categories.
    assert client.post(
        "/api/admin/categories",
        json=body,
        headers=api.staff("ava.agent")
    ).status_code == 403

    assert client.get(
        "/api/staff/categories",
        headers=api.staff("ava.agent")
    ).status_code == 200

    # Unauthenticated users cannot manage categories.
    assert client.post(
        "/api/admin/categories",
        json=body
    ).status_code == 401

    # Managers, Admins and Super Admins can manage categories.
    for who in ("mia.manager", "alex.admin", "sam.superadmin"):
        r = client.post(
            "/api/admin/categories",
            json={
                "label": f"Gift cards {who}",
                "group_label": "Payment and billing"
            },
            headers=api.staff(who)
        )
        assert r.status_code == 201, r.text

    # Duplicate categories are rejected.
    assert client.post(
        "/api/admin/categories",
        json={
            "label": "Gift cards mia.manager",
            "group_label": "Payment and billing"
        },
        headers=api.staff("sam.superadmin")
    ).status_code == 409

def test_new_category_usable_and_ordered_in_group(client, api):
    h = api.staff("alex.admin")
    client.post("/api/admin/categories", json={"label": "App crashes", "group_label": "Technical issue",
                                               "description": "The app closes by itself."}, headers=h)
    keys = list(_topics(client, api))
    assert keys.index("app_crashes") == keys.index("other") + 1  # end of its group, before the next group
    ref = api.new_ticket(topic="app_crashes")
    d = client.get(f"/api/staff/tickets/{ref}", headers=api.staff("ava.agent")).json()
    assert d["topic_label"] == "App crashes" and d["voush_topic"] is False
    assert client.get("/api/staff/tickets?topic=app_crashes", headers=h).json()["total"] == 1


def test_hide_rename_and_old_tickets(client, api):
    h = api.staff("alex.admin")

    before = next(
        c for c in client.get("/api/staff/categories", headers=h).json()
        if c["key"] == "billing"
    )["ticket_count"]

    others_before = next(
        c for c in client.get("/api/staff/categories", headers=h).json()
        if c["key"] == "uncategorized"
    )["ticket_count"]

    ref = api.new_ticket(topic="billing")

    r = client.patch(
        "/api/admin/categories/billing",
        json={"label": "Payments", "is_active": False},
        headers=h
    )

    assert r.status_code == 200
    assert r.json()["ticket_count"] == 0
    assert "billing" not in _topics(client, api)

    others_after = next(
        c for c in client.get("/api/staff/categories", headers=h).json()
        if c["key"] == "uncategorized"
    )["ticket_count"]

    assert others_after == others_before + before + 1

    c = api.customer()
    bad = client.post(
        "/api/customer/tickets",
        headers=c,
        data={
            "topic": "billing",
            "subject": "abc",
            "description": "long enough text"
        }
    )
    assert bad.status_code == 422

    # Tickets from deleted categories are transferred to Others.
    ticket = client.get(
        f"/api/staff/tickets/{ref}", headers=h
    ).json()

    assert ticket["topic"] == "uncategorized"
    assert ticket["topic_label"] == "Others"

    assert client.patch(
        "/api/admin/categories/nope",
        json={"label": "x y"},
        headers=h
    ).status_code == 404

def test_cannot_hide_every_category(client, api):
    h = api.staff("sam.superadmin")
    keys = [c["key"] for c in client.get("/api/staff/categories", headers=h).json() if c["is_active"]]
    for k in keys[:-1]:
        assert client.patch(f"/api/admin/categories/{k}", json={"is_active": False}, headers=h).status_code == 200
    assert client.patch(f"/api/admin/categories/{keys[-1]}", json={"is_active": False}, headers=h).status_code == 422


def test_reorder(client, api):
    h = api.staff("alex.admin")
    keys = [c["key"] for c in client.get("/api/staff/categories", headers=h).json()]
    new = list(reversed(keys))
    assert client.put("/api/admin/categories/order", json={"keys": new[:-1]}, headers=h).status_code == 422
    r = client.put("/api/admin/categories/order", json={"keys": new}, headers=h)
    assert [c["key"] for c in r.json()] == new


def test_new_category_never_shows_voushes(client, api):
    client.post("/api/admin/categories", json={"label": "Voush disputes", "group_label": "Voush operations"},
                headers=api.staff("sam.superadmin"))
    ref = api.new_ticket(topic="voush_disputes")
    r = client.get(f"/api/staff/tickets/{ref}/voushes", headers=api.staff("sam.superadmin")).json()
    assert r["voush_content"] is False

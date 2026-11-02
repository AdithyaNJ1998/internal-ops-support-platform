from tests.conftest import ALEX, JORDAN, MORGAN, PRIYA, TAYLOR

NEW = {"name": "Security", "slug": "security", "description": "x", "minimum_plan_tier": "pro", "issue_types": ["Change"]}


def test_category_writes_locked_to_admin_and_above(client, api):
    assert client.post("/api/ticket-categories", json=NEW).status_code == 401  # anonymous
    for who in (PRIYA, ALEX, MORGAN):
        assert api.post(who, "/api/ticket-categories", NEW).status_code == 403, who
        assert api.put(who, "/api/ticket-categories/1", {**NEW, "is_active": True}).status_code == 403
        assert api.client.delete("/api/ticket-categories/1", headers=api.headers(who)).status_code == 403
        assert api.get(who, "/api/ticket-categories/all").status_code == 403
    assert client.get("/api/ticket-categories/all").status_code == 401
    created = api.post(JORDAN, "/api/ticket-categories", NEW)
    assert created.status_code == 201 and created.json()["slug"] == "security"
    assert api.post(TAYLOR, "/api/ticket-categories", NEW).status_code == 409  # duplicate slug
    cid = created.json()["id"]
    assert api.put(JORDAN, f"/api/ticket-categories/{cid}", {**NEW, "name": "Security v2", "is_active": True}).json()["name"] == "Security v2"
    assert api.client.delete(f"/api/ticket-categories/{cid}", headers=api.headers(JORDAN)).status_code == 200
    assert "Security v2" not in [c["name"] for c in api.get(PRIYA, "/api/ticket-categories").json()]
    assert "Security v2" in [c["name"] for c in api.get(JORDAN, "/api/ticket-categories/all").json()]


def test_category_validation(api):
    assert api.post(JORDAN, "/api/ticket-categories", {**NEW, "minimum_plan_tier": "gold"}).status_code == 422
    assert api.post(JORDAN, "/api/ticket-categories", {**NEW, "slug": "Bad Slug"}).status_code == 422
    assert api.post(JORDAN, "/api/ticket-categories", {**NEW, "issue_types": ["Nonsense"]}).status_code == 422
    assert api.post(JORDAN, "/api/ticket-categories", {**NEW, "minimum_plan_tier": "pro", "maximum_plan_tier": "basic"}).status_code == 422
    assert api.get(JORDAN, "/api/ticket-categories/9999").status_code == 404


def test_old_generic_categories_are_not_offered_and_basic_ones_are_placeholders(api):
    cats = api.get(JORDAN, "/api/ticket-categories/all").json()
    assert [(c["name"], c["minimum_plan_tier"], c["is_placeholder"]) for c in cats] == [
        ("Endorsement / Trust Score", "pro", False), ("Billing", "pro", False), ("Profile / Network", "pro", False),
        ("Platform availability", "basic", True), ("Basic technical issue", "basic", True),
    ]

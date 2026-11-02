from datetime import timedelta

import pytest

from tests.conftest import ALEX, DAN, MORGAN, NINA, PRIYA, RAVI, new_ticket


def test_first_new_ticket_is_vs_1046_and_defaults_to_medium(api):
    t = new_ticket(api)
    assert t["id"] == "OPS-1046"
    assert t["priority"] == "medium"
    assert t["status"] == "new" and t["owner_id"] is None
    assert t["channel"] == "Help form"
    assert t["reopen_count"] == 0 and t["rating"] is None
    assert [m["kind"] for m in t["messages"]] == ["public"]  # the created event is staff only
    assert t["messages"][0]["body"] == "I was charged twice this month."
    assert new_ticket(api)["id"] == "OPS-1047"


def test_customer_cannot_choose_priority_or_status(api):
    t = new_ticket(api, priority="urgent", status="resolved", assigned_to=1)
    assert t["priority"] == "medium" and t["status"] == "new" and t["owner_id"] is None


def test_plan_comes_from_the_session_not_the_client(api):
    # A query string or body claiming a plan changes nothing.
    r = api.get(RAVI, "/api/ticket-categories?plan=premium")
    assert r.status_code == 200 and r.json() == []
    r = api.get(NINA, "/api/ticket-categories?plan=premium")
    assert [c["name"] for c in r.json()] == ["Platform availability", "Basic technical issue"]


def test_free_customer_is_blocked(api):
    r = api.post(RAVI, "/api/tickets", {"category": "Billing", "issue_type": "Change", "subject": "x", "description": "help"})
    assert r.status_code == 403 and r.json()["detail"] == "Support is a Pro feature."
    r = api.post(RAVI, "/api/tickets", {"category": "Platform availability", "subject": "x", "description": "help"})
    assert r.status_code == 403


def test_basic_customer_limited_to_the_two_basic_categories(api):
    cats = api.get(NINA, "/api/ticket-categories").json()
    assert {c["name"] for c in cats} == {"Platform availability", "Basic technical issue"}
    assert all(c["issue_types"] == [] and c["is_placeholder"] for c in cats)
    ok = api.post(NINA, "/api/tickets", {"category": "Platform availability", "subject": "Is it down?", "description": "The site will not load."})
    assert ok.status_code == 201
    assert ok.json()["issue_type"] == ""
    ok2 = api.post(NINA, "/api/tickets", {"category": "Basic technical issue", "issue_type": "Change", "subject": "Bug", "description": "Something broke."})
    assert ok2.status_code == 201 and ok2.json()["issue_type"] == ""  # no sub request for Basic categories
    for name in ("Billing", "Endorsement / Trust Score", "Profile / Network"):
        r = api.post(NINA, "/api/tickets", {"category": name, "issue_type": "Change", "subject": "x", "description": "help me"})
        assert r.status_code == 403, name
        assert r.json()["detail"] == f'Your plan cannot raise "{name}" tickets.'


def test_pro_customer_gets_main_categories_and_issue_types(api):
    cats = api.get(PRIYA, "/api/ticket-categories").json()
    assert [c["name"] for c in cats] == ["Endorsement / Trust Score", "Billing", "Profile / Network"]
    assert cats[0]["issue_types"] == ["Change", "Update", "Technical issue"]
    r = api.post(PRIYA, "/api/tickets", {"category": "Platform availability", "subject": "x", "description": "help me"})
    # The Basic placeholder categories are Basic only, so Pro does not see or raise them.
    assert r.status_code == 403


def test_issue_type_must_be_valid_for_main_categories(api):
    for bad in (None, "", "Refund", "change"):
        r = api.post(PRIYA, "/api/tickets", {"category": "Billing", "issue_type": bad, "subject": "x", "description": "help me"})
        assert r.status_code == 422, bad
    r = api.post(PRIYA, "/api/tickets", {"category": "Nope", "subject": "x", "description": "help me"})
    assert r.status_code == 422 and r.json()["detail"] == "Choose a valid category."


def test_blank_subject_or_description_rejected(api):
    for subject, description in (("  ", "ok"), ("ok", "   ")):
        r = api.post(PRIYA, "/api/tickets", {"category": "Billing", "issue_type": "Change", "subject": subject, "description": description})
        assert r.status_code == 422


def test_related_endorsement_and_consent_saved(api):
    t = new_ticket(api, related_endorsement="Request to j.smith", endorsement_access_granted=True)
    assert t["related_endorsement"] == "Request to j.smith" and t["endorsement_access_granted"] is True


def test_customers_see_only_their_own_tickets_in_every_route(api):
    mine = api.get(PRIYA, "/api/tickets").json()
    assert {t["id"] for t in mine["items"]} == {"OPS-1042", "OPS-1010", "OPS-0987", "OPS-0951"}
    assert mine["total"] == 4
    # Dan tries every route against Priya's ticket
    ref = "OPS-1042"
    assert api.get(DAN, f"/api/tickets/{ref}").status_code == 404
    assert api.get(DAN, f"/api/tickets/{ref}/messages").status_code == 404
    assert api.get(DAN, f"/api/tickets/{ref}/activity").status_code == 404
    assert api.post(DAN, f"/api/tickets/{ref}/messages", {"body": "hi"}).status_code == 404
    assert api.post(DAN, "/api/tickets/OPS-0987/rating", {"rating": "up"}).status_code == 404
    assert api.post(DAN, "/api/tickets/OPS-0987/reopen", {"reason": "nope"}).status_code == 404
    assert api.get(DAN, f"/api/tickets/{ref}/attachments/1").status_code == 404
    # and nothing changed
    assert api.get(PRIYA, f"/api/tickets/{ref}").json()["status"] == "in_progress"
    assert api.get(PRIYA, "/api/tickets/OPS-0987").json()["rating"] is None


def test_summary_and_status_filter(api):
    s = api.get(PRIYA, "/api/tickets/summary").json()
    assert s == {"total": 4, "open": 2, "resolved": 1, "closed": 1}
    r = api.get(PRIYA, "/api/tickets?status=resolved").json()
    assert [t["id"] for t in r["items"]] == ["OPS-0987"]
    assert api.get(PRIYA, "/api/tickets?status=bogus").status_code == 422


def test_private_notes_and_hidden_events_never_leak_to_customers(api, db):
    # OPS-1042 has a private note, an assigned event and a created event
    api.post(ALEX, "/api/staff/tickets/OPS-1042/messages", {"body": "SECRET internal note about fraud", "kind": "internal"})
    api.post(ALEX, "/api/staff/tickets/OPS-1042/priority", {"priority": "high"})
    api.post(ALEX, "/api/staff/tickets/OPS-1042/fix-tools/freeze-account")
    staff = api.get(ALEX, "/api/staff/tickets/OPS-1042").json()
    assert any(m["kind"] == "internal" for m in staff["messages"])
    assert any("Priority changed" in m["body"] for m in staff["messages"])
    blobs = [
        api.get(PRIYA, "/api/tickets/OPS-1042").text,
        api.get(PRIYA, "/api/tickets/OPS-1042/messages").text,
        api.get(PRIYA, "/api/tickets/OPS-1042/activity").text,
        api.get(PRIYA, "/api/tickets?include_timeline=true").text,
    ]
    for blob in blobs:
        assert "SECRET" not in blob and "Checked the endorsement request" not in blob
        assert "Priority changed" not in blob and "Demo action" not in blob and "Assigned to" not in blob
        assert '"kind":"internal"' not in blob.replace(" ", "")
    detail = api.get(PRIYA, "/api/tickets/OPS-1042").json()
    assert all(m["visible_to_customer"] for m in detail["messages"])
    assert {m["kind"] for m in detail["messages"]} <= {"public", "event"}


def test_customer_reply_on_waiting_moves_to_in_progress(api):
    r = api.post(PRIYA, "/api/tickets/OPS-1010/messages", {"body": "Here is the photo again."})
    assert r.status_code == 201
    d = r.json()
    assert d["status"] == "in_progress"
    assert d["messages"][-1]["body"] == "Customer replied. Status changed to In progress."
    assert d["messages"][-2]["body"] == "Here is the photo again."
    assert d["owner_id"] is not None  # same owner


def test_customer_reply_on_in_progress_keeps_status_and_on_new_stays_new(api):
    assert api.post(PRIYA, "/api/tickets/OPS-1042/messages", {"body": "any news?"}).json()["status"] == "in_progress"
    t = new_ticket(api)
    assert api.post(PRIYA, f"/api/tickets/{t['id']}/messages", {"body": "more info"}).json()["status"] == "new"


@pytest.mark.parametrize("ref", ["OPS-0987", "OPS-0951"])
def test_customer_cannot_reply_to_finished_ticket(api, ref):
    r = api.post(PRIYA, f"/api/tickets/{ref}/messages", {"body": "hello?"})
    assert r.status_code == 409


def test_csat_can_be_set_once_only(api):
    assert api.post(PRIYA, "/api/tickets/OPS-0987/rating", {"rating": "down"}).status_code == 200
    assert api.get(PRIYA, "/api/tickets/OPS-0987").json()["rating"] == "down"
    again = api.post(PRIYA, "/api/tickets/OPS-0987/rating", {"rating": "up"})
    assert again.status_code == 409 and again.json()["detail"] == "You already rated this ticket."
    assert api.get(PRIYA, "/api/tickets/OPS-0987").json()["rating"] == "down"
    assert api.post(PRIYA, "/api/tickets/OPS-0987/rating", {"rating": "meh"}).status_code == 422


def test_csat_not_allowed_on_open_ticket(api):
    assert api.post(PRIYA, "/api/tickets/OPS-1042/rating", {"rating": "up"}).status_code == 409


def set_resolved_ago(db, ref, delta, status="resolved"):
    db.execute(
        "UPDATE tickets SET resolved_at = now() - %s, status = %s, created_at = LEAST(created_at, now() - %s - interval '1 hour'), "
        "closed_at = CASE WHEN %s = 'closed' THEN now() - %s ELSE NULL END WHERE ticket_number = %s",
        (delta, status, delta, status, delta, ref),
    )


def test_reopen_at_6_days_23_hours_works(api, db):
    set_resolved_ago(db, "OPS-0987", timedelta(days=6, hours=23))
    r = api.post(PRIYA, "/api/tickets/OPS-0987/reopen", {"reason": "It happened again."})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "in_progress" and d["reopen_count"] == 1
    assert d["resolved_at"] is None and d["closed_at"] is None and d["rating"] is None
    assert d["owner_id"] is not None  # same owner as before
    bodies = [m["body"] for m in d["messages"]]
    assert "It happened again." in bodies and "Reopened by customer." in bodies
    # staff see it as in progress with the same owner
    s = api.get(MORGAN, "/api/staff/tickets/OPS-0987").json()
    assert s["status"] == "in_progress" and s["owner_name"] == "Sam Patel"


def test_reopen_at_7_days_and_1_minute_fails(api, db):
    set_resolved_ago(db, "OPS-0987", timedelta(days=7, minutes=1))
    r = api.post(PRIYA, "/api/tickets/OPS-0987/reopen", {"reason": "Too late?"})
    assert r.status_code == 409
    assert api.get(PRIYA, "/api/tickets/OPS-0987").json()["status"] == "resolved"


def test_reopen_closed_ticket_inside_window_and_clears_rating(api, db):
    set_resolved_ago(db, "OPS-0951", timedelta(days=2), status="closed")
    db.execute("UPDATE tickets SET csat_rating = 'up', csat_at = now() WHERE ticket_number = 'OPS-0951'")
    d = api.post(PRIYA, "/api/tickets/OPS-0951/reopen", {"reason": "Email change did not stick."}).json()
    assert d["status"] == "in_progress" and d["rating"] is None and d["closed_at"] is None
    # reopening twice counts twice
    api.post(ALEX, "/api/staff/tickets/OPS-0951/resolve", {"resolution": "Fixed again."})
    d = api.post(PRIYA, "/api/tickets/OPS-0951/reopen", {"reason": "Still broken."}).json()
    assert d["reopen_count"] == 2


def test_reopen_needs_a_reason_and_a_finished_ticket(api, db):
    assert api.post(PRIYA, "/api/tickets/OPS-0987/reopen", {"reason": "   "}).status_code == 422
    assert api.post(PRIYA, "/api/tickets/OPS-0987/reopen", {}).status_code == 422
    assert api.post(PRIYA, "/api/tickets/OPS-1042/reopen", {"reason": "open already"}).status_code == 409


def test_waiting_status_codes_survive_round_trip(api, db):
    assert api.get(PRIYA, "/api/tickets/OPS-1010").json()["status"] == "waiting_on_customer"


def test_no_auto_close_anywhere(api, db):
    # An ancient waiting ticket and an ancient resolved ticket both stay exactly as they are.
    db.execute("UPDATE tickets SET created_at = now() - interval '400 days', updated_at = now() - interval '300 days' WHERE ticket_number IN ('OPS-1010', 'OPS-0987')")
    api.get(PRIYA, "/api/tickets")
    api.get(MORGAN, "/api/staff/overview")
    rows = {r["ticket_number"]: r["status"] for r in db.execute("SELECT ticket_number, status FROM tickets WHERE ticket_number IN ('OPS-1010','OPS-0987')").fetchall()}
    assert rows == {"OPS-1010": "waiting_on_customer", "OPS-0987": "resolved"}

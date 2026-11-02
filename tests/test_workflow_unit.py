"""Pure rule tests: no database needed."""
from datetime import datetime, timedelta, timezone

from workflow import can_reopen, compute_access

AGENT = ["viewTickets", "takeOwnership", "reply", "resolve"]
MANAGER = AGENT + ["assign", "managerOverview", "viewHome"]
ADMIN = ["viewTickets", "managerOverview", "manageRoles", "viewHome"]


def ticket(owner=None, status="in_progress"):
    return {"owner_id": owner, "status": status}


def test_agent_acts_on_own_ticket():
    assert compute_access(1, AGENT, ticket(owner=1), "Alex").mode == "act"


def test_agent_takes_unowned_ticket():
    assert compute_access(1, AGENT, ticket(), None).mode == "take"


def test_agent_views_someone_elses_ticket():
    a = compute_access(1, AGENT, ticket(owner=2), "Sam Patel")
    assert a.mode == "view" and a.message == "Owned by Sam Patel"


def test_manager_acts_on_any_open_ticket_even_unowned():
    assert compute_access(9, MANAGER, ticket(owner=2), "Sam").mode == "act"
    assert compute_access(9, MANAGER, ticket(), None).mode == "act"


def test_closed_is_view_only_for_everyone():
    assert compute_access(9, MANAGER, ticket(owner=9, status="closed"), "M").mode == "view"
    assert compute_access(1, AGENT, ticket(owner=1, status="closed"), "A").mode == "view"


def test_admin_cannot_work_tickets():
    assert compute_access(5, ADMIN, ticket(owner=5), "J").mode == "view"


def test_reopen_window_edges():
    now = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)
    assert can_reopen("resolved", now - timedelta(days=6, hours=23), now)
    assert can_reopen("closed", now - timedelta(days=7), now)
    assert not can_reopen("resolved", now - timedelta(days=7, minutes=1), now)
    assert not can_reopen("in_progress", now - timedelta(hours=1), now)
    assert not can_reopen("resolved", None, now)

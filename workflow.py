"""Pure ticket rules: status moves, who may act on a ticket, the reopen window.

Nothing here touches the database, so it is easy to test. Routes call these and then run
the SQL, always inside one transaction.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

OPEN_STATUSES = ("new", "in_progress", "waiting_on_customer")
FINISHED_STATUSES = ("resolved", "closed")
STAFF_SETTABLE_STATUSES = ("in_progress", "waiting_on_customer")
PRIORITIES = ("low", "medium", "high", "urgent")
REOPEN_WINDOW = timedelta(days=7)

STATUS_LABELS = {
    "new": "New",
    "in_progress": "In progress",
    "waiting_on_customer": "Waiting on customer",
    "resolved": "Resolved",
    "closed": "Closed",
}
PRIORITY_LABELS = {p: p.capitalize() for p in PRIORITIES}


def is_open(status: str) -> bool:
    return status in OPEN_STATUSES


@dataclass(frozen=True)
class Access:
    mode: str  # act, take or view
    message: str = ""

    def as_dict(self) -> dict:
        return {"mode": self.mode, "message": self.message}


def compute_access(user_id: int, permissions: list[str], ticket: dict, owner_name: str | None) -> Access:
    """What a team member may do on a ticket (the ownership rule).

    Agents act only on tickets they own. An unowned ticket must be taken first. Anyone with
    the assign permission (managers) acts on any open ticket. Closed tickets are view only.
    """
    perms = set(permissions)
    if "reply" not in perms and "resolve" not in perms:
        return Access("view", "Your role can view this ticket but not work on it.")
    if ticket["status"] == "closed":
        return Access("view", "This ticket is closed.")
    if ticket["owner_id"] == user_id or "assign" in perms:
        return Access("act")
    if ticket["owner_id"] is None:
        if "takeOwnership" in perms:
            return Access("take", "Take ownership of this ticket to reply, add notes or change its status.")
        return Access("view", "Nobody owns this ticket yet.")
    return Access("view", f"Owned by {owner_name or 'another agent'}")


def reopen_deadline(resolved_at: datetime) -> datetime:
    return resolved_at + REOPEN_WINDOW


def can_reopen(status: str, resolved_at: datetime | None, now: datetime) -> bool:
    return status in FINISHED_STATUSES and resolved_at is not None and now <= reopen_deadline(resolved_at)

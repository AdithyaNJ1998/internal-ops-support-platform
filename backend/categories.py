"""Ticket categories (the topic a customer picks), stored in the ticket_categories table so admins can
edit them on the Categories page. Lookups are cached briefly in this process, like permissions.py."""
import threading
import time
from collections.abc import Iterator, Mapping

CACHE_SECONDS = 30.0
_lock = threading.Lock()
_cache: list[dict] | None = None
_loaded_at = 0.0

COLUMNS = "key, label, description, group_label, sort_order, is_active, visible_plans"

def load_all(conn=None) -> list[dict]:
    """Every category, hidden ones too, in display order. Cached for CACHE_SECONDS."""
    global _cache, _loaded_at
    with _lock:
        if _cache is not None and time.monotonic() - _loaded_at < CACHE_SECONDS:
            return _cache
    sql = f"SELECT {COLUMNS} FROM ticket_categories ORDER BY sort_order, label"
    if conn is None:
        from database import transaction

        with transaction() as c:
            rows = c.execute(sql).fetchall()
    else:
        rows = conn.execute(sql).fetchall()
    rows = [dict(r) for r in rows]
    with _lock:
        _cache, _loaded_at = rows, time.monotonic()
    return rows


def invalidate() -> None:
    global _cache
    with _lock:
        _cache = None


def active() -> list[dict]:
    return [c for c in load_all() if c["is_active"]]


def is_active(key: str) -> bool:
    return any(c["key"] == key for c in active())

def visible_for_plan(category: dict, plan: str | None) -> bool:
    if not category["is_active"]:
        return False

    normalized_plan = (plan or "").strip().lower()
    visible_plans = category["visible_plans"]

    supported_plans = {"basic", "pro", "premium", "student"}

    # Legacy or no-plan customers can access universal categories.
    if normalized_plan not in supported_plans:
        return supported_plans.issubset(set(visible_plans))

    return normalized_plan in visible_plans


def active_for_plan(plan: str | None) -> list[dict]:
    return [
        c for c in load_all()
        if visible_for_plan(c, plan)
    ]
class _Topics(Mapping):
    """Read-only {key: label} view of every category (hidden ones too, so old tickets keep their label).
    Drop-in for the old hard-coded TOPICS dict: `key in TOPICS`, `TOPICS[key]`, `for key in TOPICS`."""

    def _labels(self) -> dict[str, str]:
        return {c["key"]: c["label"] for c in load_all()}

    def __getitem__(self, key: str) -> str:
        return self._labels()[key]

    def get(self, key, default=None):
        return self._labels().get(key, default)

    def __iter__(self) -> Iterator[str]:
        return iter(self._labels())

    def __len__(self) -> int:
        return len(self._labels())


TOPICS = _Topics()

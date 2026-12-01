"""Reports by staff member and by category (Reda, 27 Oct), for any date range, with CSV export.
Viewing needs 'viewReports' (everyone by default; switch it off per role on the Staff page).
CSV needs 'exportReports' (Super Admin by default). Dates are whole days in REPORT_TIMEZONE.

By staff member (credited to whoever did it):
  assigned, resolved (times they marked a ticket Resolved), reopened (of those, how many came back),
  avg_resolve_hours, thumbs_up / thumbs_down (customer ratings on tickets they resolved), replies,
  notes (internal notes), open_now (tickets they own that are not resolved, today's count).
The per-period CSV (one row per person per day/week/month/quarter/year) is /api/staff/performance.csv.
By category:
  created, resolved, reopened, open_now, avg_resolve_hours, thumbs_up / thumbs_down.
"""
import csv
import io
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from categories import load_all
from config import report_tz_name
from database import transaction
from deps import Staff, require
from format import format_duration_hours
from permissions import owner_roles, role_label

router = APIRouter(prefix="/api/staff/reports", tags=["Reports"])


def _resolves() -> str:
    """Day boundaries follow REPORT_TIMEZONE (default America/New_York)."""
    tz = report_tz_name()
    return f"""
WITH win AS (SELECT (%(f)s::date)::timestamp AT TIME ZONE '{tz}' AS s, ((%(t)s::date) + 1)::timestamp AT TIME ZONE '{tz}' AS e),
res AS (
    SELECT e.ticket_id, e.staff_id, e.created_at, t.topic, t.created_at AS t_created, t.rating,
           EXISTS (SELECT 1 FROM ticket_events r WHERE r.ticket_id = e.ticket_id AND r.kind = 'reopened'
                   AND r.created_at > e.created_at) AS came_back,
           NOT EXISTS (SELECT 1 FROM ticket_events l WHERE l.ticket_id = e.ticket_id AND l.kind = 'status_changed'
                   AND l.new_value = 'resolved' AND l.created_at > e.created_at) AS latest
    FROM ticket_events e JOIN tickets t ON t.id = e.ticket_id, win
    WHERE e.kind = 'status_changed' AND e.new_value = 'resolved' AND e.created_at >= win.s AND e.created_at < win.e
)
"""

def _agent_sql() -> str:
    return _resolves() + """
SELECT st.id, st.name, st.role, st.is_active,
  (SELECT count(*) FROM ticket_events e, win WHERE e.kind = 'owner_changed' AND e.new_value = st.name
      AND e.created_at >= win.s AND e.created_at < win.e) AS assigned,
  (SELECT count(*) FROM res WHERE res.staff_id = st.id) AS resolved,
  (SELECT count(*) FROM res WHERE res.staff_id = st.id AND res.came_back) AS reopened,
  (SELECT round(avg(extract(epoch FROM res.created_at - res.t_created) / 3600)::numeric, 1) FROM res
      WHERE res.staff_id = st.id) AS avg_resolve_hours,
  (SELECT count(*) FROM res WHERE res.staff_id = st.id AND res.latest AND res.rating = 1) AS thumbs_up,
  (SELECT count(*) FROM res WHERE res.staff_id = st.id AND res.latest AND res.rating = -1) AS thumbs_down,
  (SELECT count(*) FROM ticket_messages m, win WHERE m.staff_id = st.id AND m.visibility = 'public'
      AND m.created_at >= win.s AND m.created_at < win.e) AS replies,
  (SELECT count(*) FROM ticket_messages m, win WHERE m.staff_id = st.id AND m.visibility = 'internal'
      AND m.created_at >= win.s AND m.created_at < win.e) AS notes,
  (SELECT count(*) FROM tickets t WHERE t.owner_id = st.id AND t.status <> 'resolved') AS open_now
FROM staff st WHERE st.role = ANY(%(roles)s) ORDER BY st.name
"""


def _category_sql() -> str:
    return _resolves() + """
SELECT c.key, c.label, c.group_label,
  (SELECT count(*) FROM tickets t, win WHERE t.topic = c.key AND t.created_at >= win.s AND t.created_at < win.e) AS created,
  (SELECT count(*) FROM res WHERE res.topic = c.key) AS resolved,
  (SELECT count(*) FROM res WHERE res.topic = c.key AND res.came_back) AS reopened,
  (SELECT count(*) FROM tickets t WHERE t.topic = c.key AND t.status <> 'resolved') AS open_now,
  (SELECT round(avg(extract(epoch FROM res.created_at - res.t_created) / 3600)::numeric, 1) FROM res
      WHERE res.topic = c.key) AS avg_resolve_hours,
  (SELECT count(*) FROM res WHERE res.topic = c.key AND res.latest AND res.rating = 1) AS thumbs_up,
  (SELECT count(*) FROM res WHERE res.topic = c.key AND res.latest AND res.rating = -1) AS thumbs_down
FROM ticket_categories c ORDER BY c.sort_order, c.label
"""

NUMS = ("assigned", "resolved", "reopened", "replies", "notes", "created", "open_now", "thumbs_up", "thumbs_down")


def _today() -> date:
    return datetime.now(ZoneInfo(report_tz_name())).date()


def _range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    to = date_to or _today()
    frm = date_from or (to - timedelta(days=29))
    if frm > to:
        raise HTTPException(status_code=422, detail="The start date is after the end date.")
    if (to - frm).days > 3660:
        raise HTTPException(status_code=422, detail="Pick a range of at most 10 years.")
    return frm, to


def _clean(r: dict) -> dict:
    r = dict(r)
    if r.get("avg_resolve_hours") is not None:
        r["avg_resolve_hours"] = float(r["avg_resolve_hours"])
    if r.get("role") is not None:
        r["role_label"] = role_label(r["role"])
    rated = r["thumbs_up"] + r["thumbs_down"]
    r["satisfaction"] = round(100 * r["thumbs_up"] / rated) if rated else None
    return r


def _data(frm: date, to: date) -> dict:
    p = {"f": frm, "t": to, "roles": owner_roles()}
    with transaction() as conn:
        agents = [_clean(r) for r in conn.execute(_agent_sql(), p).fetchall()]
        cats = [_clean(r) for r in conn.execute(_category_sql(), p).fetchall()]
    agents = [a for a in agents if a.pop("is_active") or any(a[k] for k in NUMS if k in a)]
    hidden = {c["key"] for c in load_all() if not c["is_active"]}
    cats = [c for c in cats if c["key"] not in hidden or any(c[k] for k in NUMS if k in c)]
    return {"date_from": frm.isoformat(), "date_to": to.isoformat(), "by_agent": agents, "by_category": cats}


@router.get("")
def reports(date_from: date | None = None, date_to: date | None = None, staff: Staff = Depends(require("viewReports"))):
    frm, to = _range(date_from, date_to)
    return {**_data(frm, to), "can_export": staff.can("exportReports")}


@router.get("/export.csv")
def export(group: str = Query(pattern="^(agent|category)$"), date_from: date | None = None, date_to: date | None = None,
           _: Staff = Depends(require("exportReports"))):
    frm, to = _range(date_from, date_to)
    d = _data(frm, to)
    buf = io.StringIO()
    w = csv.writer(buf)
    sat = lambda r: "" if r["satisfaction"] is None else r["satisfaction"]  # noqa: E731
    hrs = lambda r: "" if r["avg_resolve_hours"] is None else format_duration_hours(r["avg_resolve_hours"])  # noqa: E731
    if group == "agent":
        w.writerow(["From", "To", "Staff member", "Role", "Tickets assigned", "Tickets resolved", "Reopened after resolving",
                    "Avg time to resolve", "Thumbs up", "Thumbs down", "Satisfaction %", "Public replies", "Internal notes",
                    "Open now"])
        for r in d["by_agent"]:
            w.writerow([d["date_from"], d["date_to"], r["name"], r.get("role_label") or r["role"], r["assigned"], r["resolved"], r["reopened"],
                        hrs(r), r["thumbs_up"], r["thumbs_down"], sat(r), r["replies"], r["notes"], r["open_now"]])
    else:
        w.writerow(["From", "To", "Category", "Group", "Tickets created", "Tickets resolved", "Reopened after resolving",
                    "Open now", "Avg time to resolve", "Thumbs up", "Thumbs down", "Satisfaction %"])
        for r in d["by_category"]:
            w.writerow([d["date_from"], d["date_to"], r["label"], r["group_label"], r["created"], r["resolved"],
                        r["reopened"], r["open_now"], hrs(r), r["thumbs_up"], r["thumbs_down"], sat(r)])
    name = f"voushify-report-by-{group}-{d['date_from']}-to-{d['date_to']}.csv"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})

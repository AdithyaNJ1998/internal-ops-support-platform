"""Team performance (Vishu, 3 Nov): what each staff member did in a day, week, month, quarter or year.
Shown on the Overview page for the chosen period; Super Admin (permission 'exportReports') can download
it as a CSV, one row per staff member per period, to compare people over time.

What counts (all in REPORT_TIMEZONE, default America/New_York, weeks start Monday):
  assigned   tickets that became theirs in the period (auto, taken, or assigned by someone)
  resolved   times they marked a ticket Resolved
  reopened   of those, how many the customer later reopened
  replies    public replies they sent; notes = internal notes
  avg_resolve_hours  ticket created -> they marked it Resolved, averaged
"""
import csv
import io

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from config import report_tz_name
from database import transaction
from deps import Staff, require
from format import format_duration_hours
from permissions import owner_roles, role_label

router = APIRouter(prefix="/api/staff", tags=["Performance"])
# period -> (date_trunc unit, step, how many periods the CSV goes back by default, label)
PERIODS = {
    "day": ("day", "1 day", 30, "Daily"),
    "week": ("week", "1 week", 12, "Weekly"),
    "month": ("month", "1 month", 12, "Monthly"),
    "quarter": ("quarter", "3 months", 8, "Quarterly"),
    "year": ("year", "1 year", 3, "Yearly"),
}
PERIOD_RE = "^(day|week|month|quarter|year)$"
COLUMNS = ["assigned", "resolved", "reopened", "replies", "notes", "avg_resolve_hours"]

def _sql() -> str:
    tz = report_tz_name()
    return f"""
WITH b AS (
    SELECT gs AS s_local, gs + %(step)s::interval AS e_local
    FROM generate_series(date_trunc(%(unit)s, now() AT TIME ZONE '{tz}') - (%(n)s - 1) * %(step)s::interval,
                         date_trunc(%(unit)s, now() AT TIME ZONE '{tz}'), %(step)s::interval) gs
), bb AS (SELECT s_local, s_local AT TIME ZONE '{tz}' AS s, e_local AT TIME ZONE '{tz}' AS e FROM b),
res AS (
    SELECT e.staff_id, e.created_at, e.created_at - t.created_at AS took,
           EXISTS (SELECT 1 FROM ticket_events r WHERE r.ticket_id = e.ticket_id AND r.kind = 'reopened'
                   AND r.created_at > e.created_at) AS came_back
    FROM ticket_events e JOIN tickets t ON t.id = e.ticket_id
    WHERE e.kind = 'status_changed' AND e.new_value = 'resolved' AND e.staff_id IS NOT NULL
)
SELECT bb.s_local::date AS period_start, st.id, st.name, st.role, st.is_active,
    (SELECT count(*) FROM ticket_events e WHERE e.kind = 'owner_changed' AND e.new_value = st.name
        AND e.created_at >= bb.s AND e.created_at < bb.e) AS assigned,
    (SELECT count(*) FROM res WHERE res.staff_id = st.id AND res.created_at >= bb.s AND res.created_at < bb.e) AS resolved,
    (SELECT count(*) FROM res WHERE res.staff_id = st.id AND res.came_back
        AND res.created_at >= bb.s AND res.created_at < bb.e) AS reopened,
    (SELECT count(*) FROM ticket_messages m WHERE m.staff_id = st.id AND m.visibility = 'public'
        AND m.created_at >= bb.s AND m.created_at < bb.e) AS replies,
    (SELECT count(*) FROM ticket_messages m WHERE m.staff_id = st.id AND m.visibility = 'internal'
        AND m.created_at >= bb.s AND m.created_at < bb.e) AS notes,
    (SELECT round(avg(extract(epoch FROM res.took) / 3600)::numeric, 1) FROM res WHERE res.staff_id = st.id
        AND res.created_at >= bb.s AND res.created_at < bb.e) AS avg_resolve_hours
FROM bb CROSS JOIN staff st
WHERE st.role = ANY(%(roles)s)
ORDER BY bb.s_local DESC, st.name
"""


def _rows(conn, period: str, n: int) -> list[dict]:
    unit, step, _, _ = PERIODS[period]
    rows = conn.execute(_sql(), {"unit": unit, "step": step, "n": n, "roles": owner_roles()}).fetchall()
    out = []
    for r in rows:
        busy = any(r[c] for c in COLUMNS)
        if not (r["is_active"] or busy):  # switched-off staff only appear for periods they worked in
            continue
        r["avg_resolve_hours"] = float(r["avg_resolve_hours"]) if r["avg_resolve_hours"] is not None else None
        r["role_label"] = role_label(r["role"])
        out.append(r)
    return out


@router.get("/performance")
def performance(period: str = Query("month", pattern=PERIOD_RE), staff: Staff = Depends(require("managerOverview"))):
    """The current period for the Overview page, plus open tickets each person has right now."""
    with transaction() as conn:
        rows = _rows(conn, period, 1)
        open_now = {r["owner_id"]: r["n"] for r in conn.execute(
            "SELECT owner_id, count(*) AS n FROM tickets WHERE status <> 'resolved' AND owner_id IS NOT NULL "
            "GROUP BY owner_id")}
    people = [{**{k: r[k] for k in ("id", "name", "role", "role_label", *COLUMNS)}, "open_now": open_now.get(r["id"], 0)} for r in rows]
    people.sort(key=lambda p: (-p["resolved"], -p["assigned"], p["name"]))
    return {"period": period, "period_start": rows[0]["period_start"].isoformat() if rows else None,
            "people": people, "can_export": staff.can("exportReports")}


@router.get("/performance.csv")
def performance_csv(period: str = Query("month", pattern=PERIOD_RE), periods: int | None = Query(None, ge=1, le=366),
                    _: Staff = Depends(require("exportReports"))):
    """One row per staff member per period, newest period first. Opens in Excel or Google Sheets."""
    n = periods or PERIODS[period][2]
    with transaction() as conn:
        rows = _rows(conn, period, n)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Period", "Period start", "Staff member", "Role", "Tickets assigned", "Tickets resolved",
                "Reopened after resolving", "Reopen rate %", "Public replies", "Internal notes", "Avg time to resolve"])
    for r in rows:
        rate = round(100 * r["reopened"] / r["resolved"]) if r["resolved"] else ""
        w.writerow([PERIODS[period][3], r["period_start"].isoformat(), r["name"], r["role_label"], r["assigned"], r["resolved"],
                    r["reopened"], rate, r["replies"], r["notes"],
                    "" if r["avg_resolve_hours"] is None else format_duration_hours(r["avg_resolve_hours"])])
    name = f"voushify-team-performance-{period}.csv"
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})

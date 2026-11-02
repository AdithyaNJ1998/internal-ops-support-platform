"""Manager overview (S11), reports (S12), CSV export, Home and Sales.

Everything is a SQL aggregate over the tickets and users tables. Average time to resolve has one
definition, `AVG_RESOLVE_HOURS_SQL`, used by both the overview and the reports so they agree:
hours from created to resolved, averaged over every ticket that has a resolved time.
Home and Sales mix real numbers with sample ones. Each value says which with a "source" field.
"""
import csv
import io

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from auth import CurrentUser, require_permission
from config import settings
from database import transaction

router = APIRouter(prefix="/api/staff", tags=["Manager and Reports"])

AVG_RESOLVE_HOURS_SQL = (
    "COALESCE(AVG(EXTRACT(EPOCH FROM (t.resolved_at - t.created_at)) / 3600.0) FILTER (WHERE t.resolved_at IS NOT NULL), 0)"
)
AVG_RESOLVE_CAPTION = "Hours from ticket created to marked Resolved, averaged over every resolved ticket."
OPEN_SQL = "t.status IN ('new','in_progress','waiting_on_customer')"


def pct(part: int, whole: int) -> int:
    return int(100 * part / whole + 0.5) if whole else 0


@router.get("/overview")
def overview(_: CurrentUser = Depends(require_permission("managerOverview"))):
    with transaction() as conn:
        k = conn.execute(
            f"""
            SELECT count(*) AS total_all,
                   count(*) FILTER (WHERE t.created_at >= date_trunc('month', now())) AS total_month,
                   count(*) FILTER (WHERE {OPEN_SQL}) AS open,
                   count(*) FILTER (WHERE {OPEN_SQL} AND t.assigned_to IS NULL) AS unassigned,
                   count(*) FILTER (WHERE t.status = 'waiting_on_customer') AS waiting,
                   count(*) FILTER (WHERE t.resolved_at >= date_trunc('month', now())) AS resolved_month,
                   count(*) FILTER (WHERE t.reopen_count > 0) AS reopened,
                   count(*) FILTER (WHERE t.resolved_at IS NOT NULL OR t.reopen_count > 0) AS ever_resolved,
                   {AVG_RESOLVE_HOURS_SQL} AS avg_resolve_hours
            FROM tickets t
            """
        ).fetchone()
        by_status = {s: 0 for s in ("new", "in_progress", "waiting_on_customer", "resolved", "closed")}
        for r in conn.execute("SELECT status, count(*) AS n FROM tickets GROUP BY status").fetchall():
            by_status[r["status"]] = r["n"]
        oldest = conn.execute(
            f"SELECT t.ticket_number AS id, c.name AS category, t.created_at FROM tickets t "
            f"JOIN ticket_categories c ON c.id = t.category_id WHERE {OPEN_SQL} ORDER BY t.created_at ASC, t.id ASC LIMIT 1"
        ).fetchone()
        owners = conn.execute(
            f"""
            SELECT u.id AS owner_id, u.display_name AS name, count(t.id) FILTER (WHERE {OPEN_SQL}) AS open
            FROM users u
            JOIN internal_team_members tm ON tm.user_id = u.id AND tm.is_active
            JOIN internal_roles r ON r.id = tm.role_id AND r.is_active AND r.name IN ('agent', 'manager')
            LEFT JOIN tickets t ON t.assigned_to = u.id
            WHERE u.is_active
            GROUP BY u.id, u.display_name, r.name ORDER BY (r.name = 'manager'), u.display_name
            """
        ).fetchall()
        types = conn.execute(
            f"""
            SELECT c.name AS category, count(t.id) FILTER (WHERE {OPEN_SQL}) AS open
            FROM ticket_categories c LEFT JOIN tickets t ON t.category_id = c.id
            WHERE c.is_active OR t.id IS NOT NULL
            GROUP BY c.id, c.name, c.sort_order ORDER BY c.sort_order, c.id
            """
        ).fetchall()
        attention = []
        for t in conn.execute(
            f"""
            SELECT t.ticket_number AS id, t.status, t.priority, t.assigned_to,
                   EXTRACT(EPOCH FROM (now() - t.created_at)) / 3600.0 AS age_hours,
                   EXTRACT(EPOCH FROM (now() - t.updated_at)) / 3600.0 AS idle_hours
            FROM tickets t WHERE {OPEN_SQL} ORDER BY t.created_at ASC
            """
        ).fetchall():
            if t["assigned_to"] is None and t["age_hours"] >= 24:
                attention.append({"id": t["id"], "kind": "unassigned", "tone": "danger"})
            elif t["status"] == "waiting_on_customer" and t["idle_hours"] >= 48:
                attention.append({"id": t["id"], "kind": "waiting", "tone": "warn"})
            elif t["priority"] == "urgent" or (t["priority"] == "high" and t["age_hours"] >= 24):
                attention.append({"id": t["id"], "kind": "priority", "tone": "danger"})
    return {
        "total_all_time": k["total_all"],
        "total_this_month": k["total_month"],
        "open": k["open"],
        "unassigned": k["unassigned"],
        "waiting_on_customer": k["waiting"],
        "resolved_this_month": k["resolved_month"],
        "reopened": k["reopened"],
        "reopen_rate_pct": pct(k["reopened"], k["ever_resolved"]),
        "avg_resolve_hours": float(k["avg_resolve_hours"]),
        "avg_resolve_caption": AVG_RESOLVE_CAPTION,
        "oldest_open": oldest,
        "by_status": by_status,
        "open_by_owner": owners,
        "open_by_type": types,
        "attention": attention,
    }


def _since(days: int) -> tuple[str, list]:
    return ("AND t.created_at >= now() - (%s * interval '1 day')", [days]) if days else ("", [])


@router.get("/reports")
def reports(days: int = Query(default=0, ge=0, le=3650), _: CurrentUser = Depends(require_permission("viewTickets"))):
    since_sql, since_params = _since(days)
    with transaction() as conn:
        k = conn.execute(
            f"""
            SELECT count(*) AS total, count(*) FILTER (WHERE {OPEN_SQL}) AS open,
                   count(*) FILTER (WHERE t.resolved_at IS NOT NULL) AS resolved,
                   count(*) FILTER (WHERE t.csat_rating = 'up') AS up,
                   count(*) FILTER (WHERE t.csat_rating = 'down') AS down,
                   {AVG_RESOLVE_HOURS_SQL} AS avg_resolve_hours
            FROM tickets t WHERE TRUE {since_sql}
            """,
            since_params,
        ).fetchone()
        by_category = conn.execute(
            f"""
            SELECT c.name AS name, count(t.id) AS total, count(t.id) FILTER (WHERE {OPEN_SQL}) AS open,
                   count(t.id) FILTER (WHERE NOT ({OPEN_SQL})) AS finished
            FROM ticket_categories c LEFT JOIN tickets t ON t.category_id = c.id {since_sql}
            WHERE c.is_active OR t.id IS NOT NULL
            GROUP BY c.id, c.name, c.sort_order ORDER BY c.sort_order, c.id
            """,
            since_params,
        ).fetchall()
        by_owner = conn.execute(
            f"""
            SELECT u.id AS owner_id, u.display_name AS name, count(t.id) AS total,
                   count(t.id) FILTER (WHERE {OPEN_SQL}) AS open,
                   count(t.id) FILTER (WHERE NOT ({OPEN_SQL})) AS finished
            FROM users u
            JOIN internal_team_members tm ON tm.user_id = u.id AND tm.is_active
            JOIN internal_roles r ON r.id = tm.role_id AND r.is_active AND r.name IN ('agent', 'manager')
            LEFT JOIN tickets t ON t.assigned_to = u.id {since_sql}
            WHERE u.is_active
            GROUP BY u.id, u.display_name, r.name ORDER BY (r.name = 'manager'), u.display_name
            """,
            since_params,
        ).fetchall()
    rated = k["up"] + k["down"]
    return {
        "days": days,
        "total": k["total"],
        "open": k["open"],
        "resolved": k["resolved"],
        "avg_resolve_hours": float(k["avg_resolve_hours"]),
        "avg_resolve_caption": AVG_RESOLVE_CAPTION,
        "csat": {"up": k["up"], "down": k["down"], "pct": pct(k["up"], rated) if rated else None},
        "by_category": by_category,
        "by_owner": by_owner,
    }


@router.get("/reports/export.csv")
def export_csv(days: int = Query(default=0, ge=0, le=3650), _: CurrentUser = Depends(require_permission("viewTickets"))):
    since_sql, since_params = _since(days)
    with transaction() as conn:
        rows = conn.execute(
            f"""
            SELECT t.ticket_number, t.created_at, cu.email AS customer_email, c.name AS category, t.issue_type,
                   t.priority, t.status, ou.display_name AS owner, t.resolved_at,
                   EXTRACT(EPOCH FROM (t.resolved_at - t.created_at)) / 3600.0 AS hours
            FROM tickets t JOIN ticket_categories c ON c.id = t.category_id JOIN users cu ON cu.id = t.customer_id
            LEFT JOIN users ou ON ou.id = t.assigned_to WHERE TRUE {since_sql} ORDER BY t.created_at DESC, t.id DESC
            """,
            since_params,
        ).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(["Ticket", "Created", "Customer email", "Category", "Issue type", "Priority", "Status", "Owner", "Resolved", "Hours to resolve"])
    for r in rows:
        w.writerow([
            r["ticket_number"], r["created_at"].isoformat(), _csv_safe(r["customer_email"]), r["category"], r["issue_type"] or "",
            r["priority"], r["status"], r["owner"] or "Unassigned", r["resolved_at"].isoformat() if r["resolved_at"] else "",
            f"{r['hours']:.1f}" if r["hours"] is not None else "",
        ])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="internal-ops-tickets.csv"'})


def _csv_safe(value: str) -> str:
    """Stops a spreadsheet from running a cell that starts with = + - or @."""
    return "'" + value if value and value[0] in "=+-@" else value


# ---------- Home and Sales ----------

# Numbers the database cannot give yet (product analytics, CRM). Clearly sample.
SAMPLE_HOME = {
    "active_users": 3920,
    "daily_active_users": 870,
    "monthly_active_users": 3920,
    "avg_minutes_per_visit": 6.5,
    "endorsement_requests_sent": 10200,
    "endorsement_requests_accepted": 2350,
    "endorsements_completed": 1010,
}
SAMPLE_SALES = {
    "trial_to_paid_pct": 18.5,
    "churn_pct": 2.4,
    "pipeline": [
        {"stage": "New lead", "count": 126, "value": 4100},
        {"stage": "Contacted", "count": 74, "value": 2900},
        {"stage": "Trial started", "count": 41, "value": 1800},
        {"stage": "Won this month", "count": 48, "value": 1536},
    ],
}


def _monthly_run_rate(plan_counts: dict[str, int]) -> int:
    return sum(settings.plan_prices.get(p, 0) * n for p, n in plan_counts.items())


def _plan_counts(conn) -> dict[str, int]:
    counts = {"free": 0, "basic": 0, "pro": 0, "premium": 0}
    for r in conn.execute(
        "SELECT plan_tier::text AS plan, count(*) AS n FROM users WHERE NOT is_staff AND is_active GROUP BY 1"
    ).fetchall():
        counts[r["plan"]] = r["n"]
    return counts


@router.get("/home")
def home(_: CurrentUser = Depends(require_permission("viewHome"))):
    with transaction() as conn:
        plans = _plan_counts(conn)
        t = conn.execute(
            f"SELECT count(*) FILTER (WHERE {OPEN_SQL}) AS open, count(*) FILTER (WHERE {OPEN_SQL} AND t.assigned_to IS NULL) AS unassigned FROM tickets t"
        ).fetchone()
    paid = plans["basic"] + plans["pro"] + plans["premium"]
    metrics = {
        "total_users": {"value": sum(plans.values()), "source": "database"},
        "paid_subscribers": {"value": paid, "source": "database"},
        "monthly_run_rate": {"value": _monthly_run_rate(plans), "source": "estimate"},
        **{k: {"value": v, "source": "sample"} for k, v in SAMPLE_HOME.items()},
    }
    return {
        "metrics": metrics,
        "tickets": {"open": t["open"], "unassigned": t["unassigned"]},
        "notes": "Source database means counted from this system. Estimate uses placeholder plan prices. Sample means made-up numbers until product analytics are connected.",
        "plan_prices": settings.plan_prices,
    }


@router.get("/sales")
def sales(_: CurrentUser = Depends(require_permission("viewHome"))):
    with transaction() as conn:
        plans = _plan_counts(conn)
        # Revenue per month is an estimate: current paying customers by the month their plan started.
        monthly = conn.execute(
            """
            SELECT to_char(m, 'Mon') AS month, m AS month_start,
                   COALESCE(SUM(CASE u.plan_tier::text WHEN 'basic' THEN %(basic)s WHEN 'pro' THEN %(pro)s WHEN 'premium' THEN %(premium)s ELSE 0 END), 0) AS amount
            FROM generate_series(date_trunc('month', now()) - interval '5 months', date_trunc('month', now()), interval '1 month') AS m
            LEFT JOIN users u ON NOT u.is_staff AND u.is_active AND u.plan_tier <> 'free' AND u.plan_since < m + interval '1 month'
            GROUP BY m ORDER BY m
            """,
            settings.plan_prices,
        ).fetchall()
        new_paid = conn.execute(
            "SELECT count(*) AS n FROM users WHERE NOT is_staff AND is_active AND plan_tier <> 'free' AND plan_since >= date_trunc('month', now())"
        ).fetchone()["n"]
    return {
        "monthly_revenue": [{"month": r["month"], "amount": int(r["amount"])} for r in monthly],
        "plan_mix": [{"plan": p, "users": plans[p]} for p in ("free", "basic", "pro", "premium")],
        "new_paid_this_month": new_paid,
        "trial_to_paid_pct": SAMPLE_SALES["trial_to_paid_pct"],
        "churn_pct": SAMPLE_SALES["churn_pct"],
        "pipeline": SAMPLE_SALES["pipeline"],
        "sources": {
            "monthly_revenue": "estimate",
            "plan_mix": "database",
            "new_paid_this_month": "database",
            "trial_to_paid_pct": "sample",
            "churn_pct": "sample",
            "pipeline": "sample",
        },
        "notes": "Revenue is estimated from placeholder plan prices. Trial to paid, churn and the pipeline are sample numbers until the CRM is connected.",
    }

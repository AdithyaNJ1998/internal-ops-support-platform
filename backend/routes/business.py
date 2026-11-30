"""Company report for the admin Home tab (Nov 3 meeting): paying users, free vs paid plans, active users,
monthly run rate, with a period filter and a CSV export (summary or detailed).

Permission 'viewBusinessReport' (Admin and Super Admin by default; also the predefined Finance role).
The figures come live from the Voushify ops API (GET /ops/v1/metrics/users; the mock locally), so nothing
about customers is stored here. Support ticket counts for the same days come from our own database.

Periods (REPORT_TIMEZONE days, default America/New_York, like the ticket overview):
  today  Daily            just today
  wtd    Week to date     Monday .. today
  mtd    Month to date    the 1st .. today
  last7  Weekly           the last 7 days
  last30 Monthly          the last 30 days (the old view: it hides short drops, so the others exist)
  custom Custom dates     date_from .. date_to (up to 366 days, not in the future); view and export it
Each period is compared with the one just before it (same number of days).
"""
import csv
import io
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from config import settings
from database import transaction
from deps import Staff, require
from routes.voushes import voushify_http_error
from voushify_client import VoushifyClient, VoushifyError, get_voushify

router = APIRouter(prefix="/api/staff/business", tags=["Company report"])

PERIODS = {"today": "Daily (today)", "wtd": "Week to date", "mtd": "Month to date",
           "last7": "Weekly (last 7 days)", "last30": "Monthly (last 30 days)", "custom": "Custom dates"}
MAX_CUSTOM_DAYS = 366
PERIOD_PATTERN = "^(" + "|".join(PERIODS) + ")$"
PAID = ("basic", "pro", "premium")


def _today() -> date:
    return datetime.now(ZoneInfo(settings.report_timezone)).date()


def period_range(period: str, today: date | None = None, date_from: date | None = None,
                 date_to: date | None = None) -> tuple[date, date, date, date]:
    """(from, to, previous from, previous to) for a period, all days included."""
    t = today or _today()
    if period == "custom":
        if not date_from or not date_to:
            raise HTTPException(status_code=422, detail="Pick a start and an end date.")
        if date_to < date_from:
            raise HTTPException(status_code=422, detail="The end date is before the start date.")
        if date_to > t:
            raise HTTPException(status_code=422, detail="The end date can't be in the future.")
        length = (date_to - date_from).days + 1
        if length > MAX_CUSTOM_DAYS:
            raise HTTPException(status_code=422, detail=f"Pick at most {MAX_CUSTOM_DAYS} days.")
        return date_from, date_to, date_from - timedelta(days=length), date_from - timedelta(days=1)
    if period == "today":
        frm = t
    elif period == "wtd":
        frm = t - timedelta(days=t.weekday())
    elif period == "mtd":
        frm = t.replace(day=1)
    elif period == "last7":
        frm = t - timedelta(days=6)
    elif period == "last30":
        frm = t - timedelta(days=29)
    else:
        raise HTTPException(status_code=422, detail="Unknown period.")
    length = (t - frm).days + 1
    if period == "mtd":  # the same days of last month
        prev_from = (frm - timedelta(days=1)).replace(day=1)
        prev_to = min(prev_from + timedelta(days=length - 1), frm - timedelta(days=1))
    elif period == "wtd":  # the same weekdays of last week
        prev_from, prev_to = frm - timedelta(days=7), t - timedelta(days=7)
    else:
        prev_from, prev_to = frm - timedelta(days=length), frm - timedelta(days=1)
    return frm, t, prev_from, prev_to


def _tickets_by_day(frm: date, to: date) -> dict[str, dict]:
    tz = settings.report_timezone
    with transaction() as conn:
        rows = conn.execute(
            "WITH d AS (SELECT generate_series(%(f)s::date, %(t)s::date, interval '1 day')::date AS day) "
            "SELECT d.day, "
            "(SELECT count(*) FROM tickets x WHERE (x.created_at AT TIME ZONE %(tz)s)::date = d.day) AS created, "
            "(SELECT count(*) FROM tickets x WHERE x.status = 'resolved' AND (x.resolved_at AT TIME ZONE %(tz)s)::date = d.day) AS resolved "
            "FROM d ORDER BY d.day", {"f": frm, "t": to, "tz": tz}).fetchall()
    return {r["day"].isoformat(): {"created": r["created"], "resolved": r["resolved"]} for r in rows}


def _change(now: float, before: float) -> float | None:
    if not before:
        return None
    return round((now - before) / before * 100, 1)


def build(period: str, client: VoushifyClient, date_from: date | None = None, date_to: date | None = None) -> dict:
    frm, to, pfrm, pto = period_range(period, date_from=date_from, date_to=date_to)
    try:
        cur = client.user_metrics(frm, to)
        prev = client.user_metrics(pfrm, pto)
    except VoushifyError as exc:
        raise voushify_http_error(exc)
    tickets = _tickets_by_day(frm, to)
    tc, pc = cur["totals"], prev["totals"]
    cp, pp = cur["period"], prev["period"]
    by_plan = tc.get("by_plan", {})
    free = by_plan.get("free", 0)
    kpis = [
        ("paying_users", "Paying users", tc["paying_users"], pc["paying_users"]),
        ("monthly_run_rate", "Monthly run rate (USD)", tc["mrr"], pc["mrr"]),
        ("annual_run_rate", "Annual run rate (USD)", tc["mrr"] * 12, pc["mrr"] * 12),
        ("active_users", "Active users in the period", cp["active_users"], pp["active_users"]),
        ("avg_daily_active_users", "Average daily active users", cp["avg_daily_active_users"], pp["avg_daily_active_users"]),
        ("total_users", "Total users", tc["users"], pc["users"]),
        ("free_users", "Free users", free, pc.get("by_plan", {}).get("free", 0)),
        ("new_signups", "New sign-ups", cp["new_signups"], pp["new_signups"]),
        ("new_paying", "New paying users", cp["new_paying"], pp["new_paying"]),
        ("cancelled", "Went back to free", cp["cancelled"], pp["cancelled"]),
        ("visits", "Visits", cp["visits"], pp["visits"]),
        ("avg_minutes_per_visit", "Minutes per visit", cp["avg_minutes_per_visit"], pp["avg_minutes_per_visit"]),
    ]
    daily = []
    for d in cur["daily"]:
        t = tickets.get(d["date"], {"created": 0, "resolved": 0})
        daily.append({"date": d["date"], "active_users": d["active_users"], "new_signups": d["new_signups"],
                      "paying_users": d["paying_users"], "mrr": d["mrr"], "visits": d["visits"],
                      "by_plan": d["by_plan"], "visits_by_type": d["visits_by_type"],
                      "vouch_requests": d["vouch_requests"], "tickets_created": t["created"],
                      "tickets_resolved": t["resolved"]})
    return {
        "period": period, "period_label": PERIODS[period], "date_from": frm.isoformat(), "date_to": to.isoformat(),
        "previous": {"date_from": pfrm.isoformat(), "date_to": pto.isoformat()},
        "currency": cur.get("currency", "USD"), "plan_prices": cur.get("plan_prices", {}),
        "kpis": [{"key": k, "label": label, "value": v, "previous": p, "change_pct": _change(v, p)}
                 for k, label, v, p in kpis],
        "by_plan": by_plan, "paid_share_pct": round(tc["paying_users"] / tc["users"] * 100, 1) if tc["users"] else 0,
        "visits_by_type": cp["visits_by_type"], "vouch_requests": cp["vouch_requests"],
        "tickets": {"created": sum(t["created"] for t in tickets.values()),
                    "resolved": sum(t["resolved"] for t in tickets.values())},
        "daily": daily,
        "source": "mock" if settings.voushify_api_base_url == "inprocess" or "localhost" in settings.voushify_api_base_url
                  or "mock" in settings.voushify_api_base_url else "voushify",
    }


@router.get("/summary")
def summary(period: str = Query("mtd", pattern=PERIOD_PATTERN), date_from: date | None = None,
            date_to: date | None = None, _: Staff = Depends(require("viewBusinessReport")),
            client: VoushifyClient = Depends(get_voushify)):
    """period=custom needs date_from and date_to (YYYY-MM-DD)."""
    return build(period, client, date_from, date_to)


@router.get("/periods")
def periods(_: Staff = Depends(require("viewBusinessReport"))):
    return [{"key": k, "label": v} for k, v in PERIODS.items()]


@router.get("/export.csv")
def export_csv(period: str = Query("mtd", pattern=PERIOD_PATTERN), kind: str = Query("summary", pattern="^(summary|detailed)$"),
               date_from: date | None = None, date_to: date | None = None,
               _: Staff = Depends(require("viewBusinessReport")), client: VoushifyClient = Depends(get_voushify)):
    """summary: one row per figure (now, previous period, change). detailed: one row per day.
    period=custom exports the dates in date_from .. date_to."""
    r = build(period, client, date_from, date_to)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Voushify company report: {r['period_label']}, {r['date_from']} to {r['date_to']}"])
    if kind == "summary":
        w.writerow(["Figure", "This period", f"Previous ({r['previous']['date_from']} to {r['previous']['date_to']})",
                    "Change %"])
        for k in r["kpis"]:
            w.writerow([k["label"], k["value"], k["previous"], "" if k["change_pct"] is None else k["change_pct"]])
        for plan, n in r["by_plan"].items():
            w.writerow([f"Users on {plan.capitalize()} (end of period)", n, "", ""])
        for t, n in r["visits_by_type"].items():
            w.writerow([f"Visits: {t}", n, "", ""])
        for s, n in r["vouch_requests"].items():
            w.writerow([f"Vouch requests: {s}", n, "", ""])
        w.writerow(["Support tickets created", r["tickets"]["created"], "", ""])
        w.writerow(["Support tickets resolved", r["tickets"]["resolved"], "", ""])
    else:
        plans = list(r["plan_prices"]) or ["free", "basic", "pro", "premium"]
        vt = list(r["visits_by_type"])
        vr = list(r["vouch_requests"])
        w.writerow(["Date", "Active users", "New sign-ups", "Paying users", *[f"Users {p}" for p in plans],
                    "Monthly run rate (USD)", "Visits", *[f"Visits {t}" for t in vt],
                    *[f"Vouch requests {s}" for s in vr], "Tickets created", "Tickets resolved"])
        for d in r["daily"]:
            w.writerow([d["date"], d["active_users"], d["new_signups"], d["paying_users"],
                        *[d["by_plan"].get(p, 0) for p in plans], d["mrr"], d["visits"],
                        *[d["visits_by_type"].get(t, 0) for t in vt], *[d["vouch_requests"].get(s, 0) for s in vr],
                        d["tickets_created"], d["tickets_resolved"]])
    name = (f"voushify-company-{kind}-{r['date_from']}-to-{r['date_to']}.csv" if period == "custom"
            else f"voushify-company-{kind}-{r['period']}-{r['date_to']}.csv")
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})

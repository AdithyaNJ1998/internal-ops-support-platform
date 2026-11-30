"""MOCK company figures for the admin Home report: users, plans, revenue, activity and vouch requests.

Made-up but steady: a seeded simulation of ~1,500 Voushify users over the last 18 months, always ending
today, so every teammate (and the Render demo) sees the same kind of numbers. There is a short outage
9-11 days ago (activity drops by about half) so the daily / week-to-date views show what a 30-day
rolling number hides (Nov 3 meeting).

The real Voushify ops API should answer GET /ops/v1/metrics/users with the same shape (see README).
Only totals and per-day counts leave Voushify: no customer records.
"""
import random
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone

PLAN_PRICES = {"free": 0, "basic": 9, "pro": 19, "premium": 39}  # USD per month
PAID = ("basic", "pro", "premium")
DAYS = 540
USERS = 1500
VISIT_TYPES = ("direct", "search", "social", "referral", "email")

_cache: dict = {}


def _simulate(today: date) -> dict:
    rnd = random.Random(20261103)
    start = today - timedelta(days=DAYS - 1)
    n = DAYS
    outage = {n - 1 - d for d in (9, 10, 11)}  # day indexes of the outage
    users = []
    for i in range(USERS):
        # more sign-ups recently (growth)
        joined = int(n * (1 - rnd.random() ** 1.6))
        joined = min(n - 1, max(0, joined))
        changes = [(joined, "free")]
        if rnd.random() < 0.34:  # upgrades at some point
            up = joined + int(rnd.expovariate(1 / 40))
            if up < n:
                plan = rnd.choices(PAID, weights=(45, 40, 15))[0]
                changes.append((up, plan))
                if rnd.random() < 0.22:  # later cancels back to free
                    down = up + int(rnd.expovariate(1 / 120))
                    if down < n:
                        changes.append((down, "free"))
        engagement = rnd.choice((0.04, 0.08, 0.15, 0.3, 0.55))
        users.append({"joined": joined, "changes": changes, "eng": engagement, "active": []})
    # per-day activity, plan counts (difference arrays) and sign-ups
    dau = [0] * n
    signups = [0] * n
    new_paying = [0] * n
    cancelled = [0] * n
    plan_diff = {p: [0] * (n + 1) for p in PLAN_PRICES}
    weekend = [(start + timedelta(days=d)).weekday() >= 5 for d in range(n)]
    for u in users:
        signups[u["joined"]] += 1
        ch = u["changes"]
        for i, (day, plan) in enumerate(ch):
            end = ch[i + 1][0] if i + 1 < len(ch) else n
            plan_diff[plan][day] += 1
            plan_diff[plan][end] -= 1
            if i:
                (new_paying if plan in PAID else cancelled)[day] += 1
            p = u["eng"] * (1.6 if plan in PAID else 1.0)
            for d in range(day, end):
                q = p * (0.45 if d in outage else 1.0) * (0.8 if weekend[d] else 1.0)
                if rnd.random() < q:
                    u["active"].append(d)
                    dau[d] += 1
    running = dict.fromkeys(PLAN_PRICES, 0)
    days = []
    for d in range(n):
        for p in PLAN_PRICES:
            running[p] += plan_diff[p][d]
        by_plan = dict(running)
        visits = int(dau[d] * rnd.uniform(1.4, 1.9))
        sent = int(dau[d] * rnd.uniform(0.25, 0.4))
        accepted = int(sent * rnd.uniform(0.5, 0.65))
        completed = int(accepted * rnd.uniform(0.6, 0.8))
        declined = int(sent * rnd.uniform(0.08, 0.14))
        expired = int(sent * rnd.uniform(0.05, 0.1))
        weights = (35, 30, 15, 12, 8)
        split = [int(visits * w / 100) for w in weights]
        split[0] += visits - sum(split)
        days.append({
            "date": (start + timedelta(days=d)).isoformat(),
            "users": sum(by_plan.values()),
            "by_plan": by_plan,
            "paying_users": sum(by_plan[p] for p in PAID),
            "mrr": sum(by_plan[p] * PLAN_PRICES[p] for p in PAID),
            "active_users": dau[d],
            "new_signups": signups[d],
            "new_paying": new_paying[d],
            "cancelled": cancelled[d],
            "visits": visits,
            "visits_by_type": dict(zip(VISIT_TYPES, split)),
            "avg_minutes_per_visit": round(rnd.uniform(4.5, 8.0), 1),
            "vouch_requests": {"sent": sent, "accepted": accepted, "completed": completed, "declined": declined,
                               "expired": expired, "unanswered": max(0, sent - accepted - declined - expired)},
        })
    return {"start": start, "users": users, "days": days}


def _data(today: date) -> dict:
    if _cache.get("today") != today:
        _cache.clear()
        _cache.update(today=today, data=_simulate(today))
    return _cache["data"]


def user_metrics(date_from: date, date_to: date, today: date | None = None) -> dict:
    """Figures for [date_from, date_to] (both included). Totals are as of date_to."""
    today = today or datetime.now(timezone.utc).date()
    data = _data(today)
    start: date = data["start"]
    a = max(0, (date_from - start).days)
    b = min(len(data["days"]) - 1, (date_to - start).days)
    days = data["days"][a:b + 1] if b >= a else []
    unique_active = 0
    if days:
        for u in data["users"]:
            k = bisect_left(u["active"], a)
            if k < len(u["active"]) and u["active"][k] <= b:
                unique_active += 1
    end = days[-1] if days else None

    def total(key):
        return sum(d[key] for d in days)

    def total_sub(key, sub):
        return sum(d[key][sub] for d in days)

    visits = total("visits")
    return {
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "currency": "USD",
        "plan_prices": PLAN_PRICES,
        "totals": ({"users": end["users"], "paying_users": end["paying_users"], "by_plan": end["by_plan"],
                    "mrr": end["mrr"]} if end else {"users": 0, "paying_users": 0, "by_plan": {}, "mrr": 0}),
        "period": {
            "active_users": unique_active,
            "avg_daily_active_users": round(total("active_users") / len(days), 1) if days else 0,
            "new_signups": total("new_signups"), "new_paying": total("new_paying"), "cancelled": total("cancelled"),
            "visits": visits, "visits_by_type": {t: total_sub("visits_by_type", t) for t in VISIT_TYPES},
            "avg_minutes_per_visit": (round(sum(d["avg_minutes_per_visit"] * d["visits"] for d in days) / visits, 1)
                                      if visits else 0),
            "vouch_requests": {k: total_sub("vouch_requests", k) for k in
                               ("sent", "accepted", "completed", "declined", "unanswered", "expired")},
        },
        "daily": days,
    }

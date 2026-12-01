"""Reported voushes become tickets automatically (Nov 3 meeting: "treated as auto-generated tickets, not a
separate tab").

Every reported public voush that Voushify lists gets one ticket (topic sharing_reports, source
reported_voush, customer = the person the voush is about). It is auto-assigned like any other ticket and
handled with the "Remove a reported voush" / "Dismiss a voush report" fix tools. The voushee never sees it
on their own ticket pages. reported_voush_tickets makes sure a voush only ever gets one ticket.

Runs when the backend starts, every 15 minutes (main.py), at most once a minute when staff open the
ticket list, and on POST /api/staff/reported-voushes/sync. REPORTED_VOUSH_TICKETS=false turns it off.
"""
import logging
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from config import report_tz_name, settings
from database import transaction
from normalize import as_id, is_reported, reports_of
from tickets import add_event, auto_assign
from voushify_client import REPORTED_VOUSHES_UNAVAILABLE, VoushifyClient, VoushifyError, get_voushify

logger = logging.getLogger("voushify.reported")

MIN_SECONDS_BETWEEN_SYNCS = 60
_last_sync = 0.0
_last_error: VoushifyError | None = None
_lock = threading.Lock()


def _when(value) -> str:
    if not value:
        return "-"
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(ZoneInfo(report_tz_name())).strftime("%-d %b %Y, %H:%M %Z")
    except (TypeError, ValueError):
        return str(value)


def _remember_failure(exc: VoushifyError) -> VoushifyError:
    """Keep the failure for the throttle window so the next call does not look like zero results."""
    global _last_sync, _last_error
    if exc.status == 404:
        exc = VoushifyError(404, REPORTED_VOUSHES_UNAVAILABLE)
    with _lock:
        _last_sync = time.monotonic()
        _last_error = exc
    return exc


def sync(client: VoushifyClient | None = None, *, force: bool = False) -> list[str]:
    """Create tickets for reported voushes that have none yet. Returns the new references.

    A failure to reach Voushify is raised (VoushifyError) so callers can show an error.
    A 404 (the endpoint is not built yet) stays an error inside the throttle window.
    Returning an empty list here used to look like "nothing was reported".
    """
    global _last_sync, _last_error
    if not settings.reported_voush_tickets:
        return []
    with _lock:
        if not force and time.monotonic() - _last_sync < MIN_SECONDS_BETWEEN_SYNCS:
            if _last_error is not None:
                raise _last_error
            return []
    client = client or get_voushify()
    try:
        reported = [v for v in client.iter_all("/reported-voushes", page_size=100)
                    if v.get("type") == "public" and is_reported(v)]
    except VoushifyError as exc:
        logger.warning("Could not read reported voushes", exc_info=True)
        raise _remember_failure(exc)
    made: list[str] = []
    with transaction() as conn:
        known = {as_id(r["voush_id"]) for r in conn.execute("SELECT voush_id FROM reported_voush_tickets").fetchall()}
        for v in reported:
            voush_id = as_id(v.get("id"))
            if not voush_id or voush_id in known:
                continue
            reports = reports_of(v)
            reason = (reports[0].get("reason") if reports else None) or v.get("report_reason") or "No reason given"
            reasons = "; ".join(r.get("reason") or "No reason given" for r in reports) if reports else reason
            reported_at = (reports[0].get("reported_at") if reports else None) or v.get("reported_at")
            text = (v.get("text") or "").strip()
            voushee_id = as_id(v.get("voushee_id")) or "unknown"
            t = conn.execute(
                "INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, source) "
                "VALUES (%s,%s,%s,'sharing_reports',%s,%s,'reported_voush') RETURNING *",
                (voushee_id, v.get("voushee_email") or "", v.get("voushee_name") or "",
                 f"Reported voush: {reason}"[:200],
                 f"Created automatically: a viewer reported voush {voush_id} on this profile.\n"
                 f"Reason: {reasons}\nReported: {_when(reported_at)}\n"
                 f"Voush: \"{text[:2000]}\"\n\nRemove it or dismiss the report with the fix tools on the right.")).fetchone()
            conn.execute("INSERT INTO reported_voush_tickets (voush_id, ticket_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                         (voush_id, t["id"]))
            known.add(voush_id)
            add_event(conn, t["id"], "created", None, "open", None)
            add_event(conn, t["id"], "auto_created", None, f"Reported voush {voush_id}", None)
            auto_assign(conn, dict(t))
            made.append(t["reference"])
    with _lock:
        _last_sync = time.monotonic()
        _last_error = None
    if made:
        logger.info("Tickets for reported voushes: %s", ", ".join(made))
    return made

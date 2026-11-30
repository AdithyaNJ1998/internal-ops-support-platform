"""Tolerant shapes for the Voushify ops API.

The real API is still settling. Records may use integer or string ids, a `reports` list or the
older `reported` + `report_reason` pair, and either one `verified` flag or separate email, phone
and ID verification. Everything this backend reads is normalised here so the rest of the app can
assume strings and both shapes.
"""
from __future__ import annotations

ID_KEYS = ("id", "voushee_id", "user_id", "author_id", "keep_user_id", "merge_user_id")


def as_id(value) -> str:
    """Voushify ids are compared and stored as text, whether the API sent 1001 or \"u_1001\"."""
    if value is None or isinstance(value, bool):
        return "" if value is None else str(value)
    if isinstance(value, int):
        return str(value)
    return str(value).strip()


def reports_of(voush: dict) -> list[dict]:
    """The reports on a voush. Accepts `reports` (list of strings or objects) or the old boolean."""
    raw = voush.get("reports")
    out: list[dict] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                out.append({"reason": item.strip(), "reported_at": None, "reporter": None})
            elif isinstance(item, dict):
                out.append({
                    "reason": item.get("reason") or item.get("report_reason"),
                    "reported_at": item.get("reported_at"),
                    "reporter": item.get("reporter") or item.get("reporter_name"),
                })
    if not out and voush.get("reported"):
        out.append({
            "reason": voush.get("report_reason"),
            "reported_at": voush.get("reported_at"),
            "reporter": None,
        })
    return out


def is_reported(voush: dict) -> bool:
    return bool(reports_of(voush)) or bool(voush.get("reported"))


def with_reports(voush: dict) -> dict:
    reps = reports_of(voush)
    reason = voush.get("report_reason")
    if reps and not reason:
        reason = reps[0].get("reason")
    return {**voush, "reports": reps, "reported": bool(reps) or bool(voush.get("reported")), "report_reason": reason}


def with_verification(user: dict) -> dict:
    """Always expose email_verified, phone_verified and id_verified.

    `verified` stays as the ID check (the manual verify tool) so older callers still work.
    A payload that only has `verified` copies that flag onto all three.
    """
    has_parts = any(k in user for k in ("email_verified", "phone_verified", "id_verified"))
    if has_parts:
        email = bool(user.get("email_verified"))
        phone = bool(user.get("phone_verified"))
        idv = bool(user.get("id_verified")) if "id_verified" in user else bool(user.get("verified"))
        return {**user, "email_verified": email, "phone_verified": phone, "id_verified": idv, "verified": idv}
    if "verified" in user:
        flag = bool(user.get("verified"))
        return {**user, "email_verified": flag, "phone_verified": flag, "id_verified": flag, "verified": flag}
    return user


def normalize_record(obj: dict) -> dict:
    out = dict(obj)
    for key in ID_KEYS:
        if key in out and out[key] is not None and not isinstance(out[key], (dict, list)):
            out[key] = as_id(out[key])
    if any(k in out for k in ("reports", "reported", "report_reason")):
        out = with_reports(out)
    if any(k in out for k in ("verified", "email_verified", "phone_verified", "id_verified")):
        out = with_verification(out)
    return out


def normalize_tree(data):
    if isinstance(data, list):
        return [normalize_tree(item) for item in data]
    if isinstance(data, dict):
        out = {k: normalize_tree(v) if isinstance(v, (dict, list)) else v for k, v in data.items()}
        return normalize_record(out)
    return data

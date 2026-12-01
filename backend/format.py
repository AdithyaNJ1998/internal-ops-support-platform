"""Shared display helpers for reports and CSV exports."""

import math


def _round_half_up(value: float) -> int:
    # Match JavaScript Math.round for positive numbers (Python round() is banker's rounding).
    return int(math.floor(value + 0.5))


def format_duration_hours(hours) -> str:
    """Readable duration: '10 min', '1 hr', '10.4 hrs', '1 day 19 hrs', '12 days 12 hrs'. Under 24h stays min/hrs; 24h+ is whole days plus remaining hours, omitting hours when 0."""
    if hours is None:
        return "-"
    try:
        h = float(hours)
    except (TypeError, ValueError):
        return "-"
    if h != h:  # NaN
        return "-"
    h = max(0.0, h)
    mins = int(round(h * 60))
    if mins < 60:
        return "1 min" if mins == 1 else f"{mins} min"
    hours_rounded = round(h, 1)
    if hours_rounded < 24:
        if hours_rounded == 1:
            return "1 hr"
        if hours_rounded == int(hours_rounded):
            return f"{int(hours_rounded)} hrs"
        return f"{hours_rounded:.1f} hrs"
    days = int(h // 24)
    rem = _round_half_up(h - days * 24)
    if rem == 24:
        days += 1
        rem = 0
    day_part = "1 day" if days == 1 else f"{days} days"
    if rem == 0:
        return day_part
    hour_part = "1 hr" if rem == 1 else f"{rem} hrs"
    return f"{day_part} {hour_part}"

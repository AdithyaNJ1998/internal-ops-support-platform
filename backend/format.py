"""Shared display helpers for reports and CSV exports."""


def format_duration_hours(hours) -> str:
    """Readable duration: '10 min', '1 hr', '10.4 hrs', '1 day', '12.5 days'."""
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
    days = round(h / 24, 1)
    if days == 1:
        return "1 day"
    if days == int(days):
        return f"{int(days)} days"
    return f"{days:.1f} days"

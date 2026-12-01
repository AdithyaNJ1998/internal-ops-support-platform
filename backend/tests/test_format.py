"""Readable duration strings used on Reports, Overview and CSV exports."""
from format import format_duration_hours


def test_format_duration_hours():
    assert format_duration_hours(None) == "-"
    assert format_duration_hours("nope") == "-"
    assert format_duration_hours(0) == "0 min"
    assert format_duration_hours(1 / 60) == "1 min"
    assert format_duration_hours(10 / 60) == "10 min"
    assert format_duration_hours(59 / 60) == "59 min"
    assert format_duration_hours(1) == "1 hr"
    assert format_duration_hours(1.04) == "1 hr"
    assert format_duration_hours(10) == "10 hrs"
    assert format_duration_hours(10.4) == "10.4 hrs"
    assert format_duration_hours(23.9) == "23.9 hrs"
    assert format_duration_hours(24) == "1 day"
    assert format_duration_hours(25.6) == "1 day"
    assert format_duration_hours(47.9) == "1 day"
    assert format_duration_hours(48) == "2 days"
    assert format_duration_hours(300) == "12 days"
    assert format_duration_hours(-3) == "0 min"

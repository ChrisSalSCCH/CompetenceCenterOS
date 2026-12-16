"""Pure rules of meeting planning: recurrence (incl. daylight saving), template validation, calendar output."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from services.meeting_templates import (
    SYSTEM_TEMPLATES,
    build_ics,
    expand_rrule,
    meeting_event,
    nth_weekday,
    parse_rrule,
    validate_phases,
)

UTC = timezone.utc
VIENNA = "Europe/Vienna"


def at(y, m, d, h=9, minute=0, tz=UTC):
    return datetime(y, m, d, h, minute, tzinfo=tz)


def test_weekly_series_keeps_wall_clock_time_across_daylight_saving():
    # Tuesday 09:00 in Vienna: UTC+1 in winter, UTC+2 after the clocks change on 28 March 2027.
    first = datetime(2027, 3, 23, 8, 0, tzinfo=UTC)  # 09:00 CET
    result = expand_rrule("FREQ=WEEKLY;BYDAY=TU", first, VIENNA, at(2027, 4, 13), limit=10)
    assert [o.day for o in result] == [23, 30, 6, 13]
    assert result[0].hour == 8  # winter time
    assert result[1].hour == 7  # summer time: the same 09:00 wall clock is one hour earlier in UTC


def test_count_and_limit_stop_the_series():
    first = at(2026, 1, 5)
    assert len(expand_rrule("FREQ=DAILY;COUNT=3", first, "UTC", at(2026, 12, 31))) == 3
    assert len(expand_rrule("FREQ=DAILY", first, "UTC", at(2026, 12, 31), limit=5)) == 5


def test_until_is_inclusive_for_the_whole_day():
    first = at(2026, 1, 5)
    result = expand_rrule("FREQ=DAILY;UNTIL=20260107", first, "UTC", at(2026, 12, 31))
    assert [o.day for o in result] == [5, 6, 7]


def test_biweekly_with_two_weekdays_is_ordered():
    first = at(2026, 1, 5)  # Monday
    result = expand_rrule("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH", first, "UTC", at(2026, 2, 5))
    assert [(o.month, o.day) for o in result] == [(1, 5), (1, 8), (1, 19), (1, 22), (2, 2), (2, 5)]


def test_monthly_on_the_second_tuesday():
    first = at(2026, 1, 13)
    result = expand_rrule("FREQ=MONTHLY;BYDAY=2TU", first, "UTC", at(2026, 4, 30))
    assert [(o.month, o.day) for o in result] == [(1, 13), (2, 10), (3, 10), (4, 14)]


def test_monthly_same_day_skips_months_that_do_not_have_it():
    first = at(2026, 1, 31)
    result = expand_rrule("FREQ=MONTHLY", first, "UTC", at(2026, 5, 31))
    assert [o.month for o in result] == [1, 3, 5]


def test_last_friday_of_a_month():
    assert nth_weekday(2026, 1, -1, 4).day == 30
    assert nth_weekday(2026, 2, 5, 4) is None  # there is no fifth Friday in February 2026


@pytest.mark.parametrize("rule", ["FREQ=YEARLY", "FREQ=WEEKLY;INTERVAL=0", "FREQ=WEEKLY;BYDAY=XX", "FREQ=MONTHLY;BYMONTHDAY=40", "FREQ=DAILY;COUNT=9999", ""])
def test_unsupported_rules_are_rejected(rule):
    with pytest.raises(ValueError):
        parse_rrule(rule)


def test_unknown_timezone_falls_back_to_utc():
    result = expand_rrule("FREQ=DAILY;COUNT=1", at(2026, 1, 5), "Mars/Olympus", at(2026, 2, 1))
    assert result[0] == at(2026, 1, 5)


def test_system_templates_are_valid_flows():
    for key, tpl in SYSTEM_TEMPLATES.items():
        assert validate_phases(tpl["phases"]) is None, key
    assert [p["key"] for p in SYSTEM_TEMPLATES["governance"]["phases"]].count("objections") == 1
    assert len(SYSTEM_TEMPLATES["governance"]["phases"]) == 11
    assert len(SYSTEM_TEMPLATES["strategy"]["phases"]) == 8


def test_check_in_and_closing_are_not_minuted():
    for tpl in SYSTEM_TEMPLATES.values():
        for p in tpl["phases"]:
            if p["kind"] in ("checkin", "closing"):
                assert p["logged"] is False


def test_invalid_phase_lists_are_reported():
    ok = {"key": "a", "title": "A", "kind": "custom", "timebox_min": 5}
    assert validate_phases([ok, {**ok}]) is not None  # duplicate key
    assert validate_phases([{**ok, "key": "Bad Key"}]) is not None
    assert validate_phases([{**ok, "kind": "nonsense"}]) is not None
    assert validate_phases([{**ok, "timebox_min": 0}]) is not None


def _meeting(**extra):
    base = {
        "ical_uid": "11111111-2222-3333-4444-555555555555", "ical_sequence": 0, "scheduled_at": at(2026, 5, 4, 8), "duration_min": 45, "title": "Weekly, tactical; Zürich",
        "status": "scheduled", "circle_name": "Ops", "teams_link": "https://teams.example/meet",
    }
    return {**base, **extra}


def test_calendar_entry_has_a_stable_uid_and_a_growing_sequence():
    ev = meeting_event(_meeting(), workspace_url="https://app/meetings/1", organizer=None, attendees=[])
    ev2 = meeting_event(_meeting(ical_sequence=3), workspace_url="https://app/meetings/1", organizer=None, attendees=[])
    assert ev["uid"] == ev2["uid"] == "11111111-2222-3333-4444-555555555555@kernel"
    assert "SEQUENCE:3" in build_ics([ev2])
    assert ev["end"] - ev["start"] == timedelta(minutes=45)


def test_calendar_text_is_escaped_and_lines_are_folded():
    ics = build_ics([meeting_event(_meeting(title="A" * 120), workspace_url="https://app/m", organizer={"name": "Ann", "email": "ann@x.org"}, attendees=[{"name": "Bob", "email": "bob@x.org"}])])
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "ORGANIZER;CN=Ann:mailto:ann@x.org" in ics
    assert "ATTENDEE;CN=Bob;ROLE=REQ-PARTICIPANT:mailto:bob@x.org" in ics
    escaped = build_ics([meeting_event(_meeting(), workspace_url="https://app/m", organizer=None, attendees=[])])
    assert "SUMMARY:Weekly\\, tactical\\; Zürich" in escaped


def test_cancelled_meeting_is_published_as_cancelled():
    ics = build_ics([meeting_event(_meeting(status="cancelled"), workspace_url="https://app/m", organizer=None, attendees=[])])
    assert "STATUS:CANCELLED" in ics
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")

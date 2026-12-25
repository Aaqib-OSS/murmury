from pathlib import Path

from copilot.setup import SUFFIXES

import pytest

from copilot.material import (
    _parse_icalendar_property,
    _unfold_icalendar_lines,
    load,
    load_bytes,
    _ics_recurrence,
    suffix_for_mime,
)


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        ("FREQ=MONTHLY;BYDAY=1MO", "Every month: first Monday"),
        ("FREQ=MONTHLY;BYDAY=-1MO", "Every month: last Monday"),
        ("FREQ=MONTHLY;BYDAY=2FR", "Every month: second Friday"),
    ],
)
def test_ics_recurrence_preserves_weekday_ordinals(rule, expected):
    assert _ics_recurrence(rule) == expected


def test_property_parser_handles_quoted_comma_and_first_colon():
    line = 'ATTENDEE;CN="Rossi, Anna":mailto:anna@example.com'

    result = _parse_icalendar_property(line)

    assert result == (
        "ATTENDEE",
        {"CN": "Rossi, Anna"},
        "mailto:anna@example.com",
    )


def test_unfold_icalendar_lines_joins_continuation_lines():
    text = (
        "BEGIN:VCALENDAR\r\n"
        "SUMMARY:Team meeting\r\n"
        "DESCRIPTION:This is a long\r\n"
        " description continued\r\n"
        "END:VCALENDAR\r\n"
    )

    result = _unfold_icalendar_lines(text)

    assert result == [
        "BEGIN:VCALENDAR",
        "SUMMARY:Team meeting",
        "DESCRIPTION:This is a longdescription continued",
        "END:VCALENDAR",
    ]


def test_unfold_icalendar_lines_supports_tab_continuation():
    text = "SUMMARY:Team meeting\n\tcontinued"

    assert _unfold_icalendar_lines(text) == [
        "SUMMARY:Team meetingcontinued"
    ]


def test_unfold_icalendar_lines_skips_initial_continuation():
    assert _unfold_icalendar_lines(" continued text") == []

def test_load_extracts_event_and_attendee_responses(tmp_path):
    calendar = tmp_path / "meeting.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Team Meeting
DTSTART:20270115T100000Z
DTEND:20270115T110000Z
ATTENDEE;CN="Anna Rossi";PARTSTAT=ACCEPTED:mailto:anna@example.com
ATTENDEE;CN="John Smith";PARTSTAT=DECLINED:mailto:john@example.com
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])

    assert len(sources) == 1
    assert sources[0].kind == "icalendar"
    assert sources[0].warning is None
    assert "Event: Team Meeting" in sources[0].text
    assert "Anna Rossi <anna@example.com> — accepted" in sources[0].text
    assert "John Smith <john@example.com> — declined" in sources[0].text


@pytest.mark.parametrize(
    "content",
    [
        "",
        "This is not a calendar file",
    ],
)
def test_load_handles_empty_and_invalid_calendar_files(tmp_path, content):
    calendar = tmp_path / "invalid.ics"
    calendar.write_text(content, encoding="utf-8")

    sources = load([calendar])

    assert len(sources) == 1
    assert sources[0].kind == "icalendar"
    assert sources[0].text == ""
    assert sources[0].warning is not None


def test_load_handles_unknown_timezone(tmp_path):
    calendar = tmp_path / "unknown_timezone.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Unknown Timezone Meeting
DTSTART;TZID=Unknown/InvalidZone:20270115T100000
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])

    assert sources[0].warning is None
    assert "2027-01-15 10:00" in sources[0].text
    assert "Unknown/InvalidZone" in sources[0].text
    assert "timezone unknown" in sources[0].text


def test_load_sorts_events_chronologically(tmp_path):
    calendar = tmp_path / "sorted.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Third Meeting
DTSTART:20270120T100000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:First Meeting
DTSTART:20270110T100000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:Second Meeting
DTSTART:20270115T100000Z
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])
    text = sources[0].text

    assert text.index("First Meeting") < text.index("Second Meeting")
    assert text.index("Second Meeting") < text.index("Third Meeting")


def test_suffix_for_calendar_mime_type():
    assert suffix_for_mime("text/calendar") == ".ics"
    assert suffix_for_mime("text/calendar; charset=utf-8") == ".ics"


def test_load_bytes_reads_calendar_upload():
    data = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Uploaded Calendar Meeting
DTSTART:20270115T100000Z
ATTENDEE;CN="Anna Rossi";PARTSTAT=ACCEPTED:mailto:anna@example.com
END:VEVENT
END:VCALENDAR
"""

    text, warning = load_bytes(
        data,
        "text/calendar; charset=utf-8",
    )

    assert warning is None
    assert "Uploaded Calendar Meeting" in text
    assert "Anna Rossi <anna@example.com> — accepted" in text

def test_load_preserves_events_when_calendar_end_marker_is_missing(tmp_path):
    calendar = tmp_path / "incomplete.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Incomplete Meeting
DTSTART:20270115T100000Z
END:VEVENT
""",
        encoding="utf-8",
    )

    sources = load([calendar])

    assert len(sources) == 1
    assert "Event: Incomplete Meeting" in sources[0].text
    assert "Starts:" in sources[0].text
    assert sources[0].warning is None

def test_ics_is_in_setup_suffixes():
    assert ".ics" in SUFFIXES

def test_load_handles_trailing_whitespace_on_calendar_end_marker(tmp_path):
    calendar = tmp_path / "trailing_space.ics"
    content = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Whitespace Meeting
DTSTART:20270115T100000Z
END:VEVENT
END:VCALENDAR
"""
    content = content.replace(
        "END:VCALENDAR\n",
        "END:VCALENDAR   \n",
    )
    calendar.write_text(content, encoding="utf-8")

    sources = load([calendar])

    assert sources[0].warning is None
    assert "Event: Whitespace Meeting" in sources[0].text

def test_load_skips_malformed_lines_and_preserves_valid_event(tmp_path):
    calendar = tmp_path / "malformed.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
INVALID LINE WITHOUT COLON
BEGIN:VEVENT
SUMMARY:Valid Meeting
THIS LINE IS MALFORMED
DTSTART:20270115T100000Z
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])

    assert sources[0].warning is None
    assert "Event: Valid Meeting" in sources[0].text


def test_load_preserves_event_when_end_event_is_missing(tmp_path):
    calendar = tmp_path / "missing_end_event.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Partial Meeting
DTSTART:20270115T100000Z
""",
        encoding="utf-8",
    )

    sources = load([calendar])

    assert sources[0].warning is None
    assert "Event: Partial Meeting" in sources[0].text


def test_load_places_upcoming_events_before_past_events(tmp_path):
    calendar = tmp_path / "upcoming_first.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Past Meeting
DTSTART:20200110T100000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:Later Upcoming Meeting
DTSTART:20990120T100000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:Earlier Upcoming Meeting
DTSTART:20990115T100000Z
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])
    text = sources[0].text

    assert text.index("Earlier Upcoming Meeting") < text.index(
        "Later Upcoming Meeting"
    )
    assert text.index("Later Upcoming Meeting") < text.index("Past Meeting")


def test_load_ignores_nested_valarm_properties(tmp_path):
    calendar = tmp_path / "valarm.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Q1 review
DTSTART:20270115T100000Z
DESCRIPTION:Agenda: budget 1.2M
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Reminder
TRIGGER:-PT15M
END:VALARM
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])
    text = sources[0].text

    assert sources[0].warning is None
    assert "Agenda: budget 1.2M" in text
    assert "Reminder" not in text


def test_load_preserves_valid_events_when_one_event_has_invalid_date(tmp_path):
    calendar = tmp_path / "invalid_date.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Valid Meeting
DTSTART:20270115T100000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:Invalid Date Meeting
DTSTART:2027-01-16
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])
    text = sources[0].text

    assert "Event: Valid Meeting" in text
    assert "Event: Invalid Date Meeting" in text
    assert "Starts: 2027-01-16" in text

def test_load_places_cancelled_status_below_event_title(tmp_path):
    calendar = tmp_path / "cancelled.ics"
    calendar.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Cancelled Meeting
STATUS:CANCELLED
DTSTART:20270115T100000Z
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    sources = load([calendar])
    lines = sources[0].text.splitlines()

    assert lines[:2] == [
        "Event: Cancelled Meeting",
        "Status: CANCELLED",
    ]

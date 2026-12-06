"""An event's body is part of the event, and get_event has to show it.

`MicrosoftCalendar.get_event()` asked Graph for `body` in its `$select`, read it
into a local, and then never put it in the output — so the description of the
event vanished between the API and the caller. `Calendar.get_event()` in
`google_calendar.py`, which this method mirrors line for line, prints
`Description: ...` in exactly that position, which is what the local was for.
"""

from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar


def a_calendar_returning(event):
    calendar = MicrosoftCalendar.__new__(MicrosoftCalendar)
    calendar._request = lambda method, endpoint, **kwargs: event
    return calendar


def an_event(**overrides):
    event = {
        "subject": "Design review",
        "start": {"dateTime": "2026-12-04T10:00:00.0000000"},
        "end": {"dateTime": "2026-12-04T11:00:00.0000000"},
        "body": {"content": "Agenda: the CRLF decision."},
        "location": {"displayName": "Room 2"},
        "attendees": [],
    }
    event.update(overrides)
    return event


def test_the_body_of_the_event_is_shown():
    output = a_calendar_returning(an_event()).get_event("evt-1")

    assert "Description: Agenda: the CRLF decision." in output


def test_an_event_without_a_body_says_so():
    output = a_calendar_returning(an_event(body={})).get_event("evt-1")

    assert "Description: No description" in output


def test_the_description_sits_where_the_google_tool_puts_it():
    # Both tools answer the same question, so the lines around it have to line
    # up; a reader switching providers should not get a different shape.
    lines = a_calendar_returning(an_event()).get_event("evt-1").splitlines()

    assert lines[0] == "Event: Design review"
    assert lines[1].startswith("Start: ")
    assert lines[2].startswith("End: ")
    assert lines[3].startswith("Description: ")
    assert lines[4].startswith("Location: ")


def test_the_rest_of_the_event_is_unchanged():
    output = a_calendar_returning(
        an_event(
            attendees=[{"emailAddress": {"address": "a@example.com"}, "status": {"response": "accepted"}}],
            onlineMeeting={"joinUrl": "https://teams.example/x"},
        )
    ).get_event("evt-1")

    assert "Location: Room 2" in output
    assert "Meeting: https://teams.example/x" in output
    assert "a@example.com (accepted)" in output

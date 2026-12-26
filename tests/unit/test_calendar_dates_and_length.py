"""A date without a time makes an all-day event, and moving an event keeps its length.

`update --start 2026-12-29 --end 2026-12-30` turned a holiday into a meeting at midnight
UTC, and `update --start` alone sent the old end, which can lie before the new start.

LLM-Note: Tests for connectonion/useful_tools/google_calendar.py and microsoft_calendar.py
"""
from unittest.mock import MagicMock

import pytest

from connectonion.useful_tools.google_calendar import GoogleCalendar
from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar


class Google:
    """GoogleCalendar on a service holding one event; `sent` is the event as it was written."""

    def __init__(self, start=None, end=None, all_day=False):
        self.calendar = GoogleCalendar.__new__(GoogleCalendar)
        events = MagicMock()
        kind = "date" if all_day else "dateTime"
        events.get.return_value.execute.return_value = {"id": "e1", "summary": "Event", "start": {kind: start}, "end": {kind: end}}
        for call in (events.insert, events.update):
            call.return_value.execute.return_value = {"id": "e1", "summary": "Event", "hangoutLink": "https://meet.example.com/a"}
        self.events = events
        self.calendar._get_service = lambda: MagicMock(events=lambda: events)

    def written(self):
        body = (self.events.insert.call_args or self.events.update.call_args).kwargs["body"]
        return [body[side].get("date") or body[side]["dateTime"] for side in ("start", "end")]


class Outlook:
    def __init__(self, start=None, end=None, all_day=False):
        self.calendar = MicrosoftCalendar.__new__(MicrosoftCalendar)
        self.sent = {}

        def graph(method, endpoint, json=None, **_):
            if method == "GET" and endpoint == "/me/calendar":
                return {"allowedOnlineMeetingProviders": ["teamsForBusiness"]}
            if method != "GET":
                self.sent = json
            return {"id": "e1", "subject": "Event", "isAllDay": all_day, "start": {"dateTime": start}, "end": {"dateTime": end},
                    "onlineMeetingUrl": "https://teams.example.com/a"}
        self.calendar._request = graph

    def written(self):
        times = [self.sent[side]["dateTime"] for side in ("start", "end")]
        if self.sent.get("isAllDay"):
            assert all(time.endswith("T00:00:00") for time in times), "Graph refuses an all-day event off midnight"
            return [time[:10] for time in times]
        return times


@pytest.fixture(params=[Google, Outlook])
def provider(request):
    return request.param


def test_two_dates_create_an_all_day_event(provider):
    account = provider()
    result = account.calendar.create_event("Day off", "2026-12-28", "2026-12-29")

    assert account.written() == ["2026-12-28", "2026-12-29"]
    assert "Start: 2026-12-28 (all day)" in result


def test_a_time_still_creates_a_timed_event(provider):
    account = provider()
    result = account.calendar.create_event("Call", "2026-12-28T10:00:00+11:00", "2026-12-28T11:00:00+11:00")

    assert account.written() == ["2026-12-27T23:00:00", "2026-12-28T00:00:00"]
    assert "Start: 2026-12-28 10:00 AM +11:00" in result


def test_meeting_links_are_still_made(provider):
    account = provider()
    make = account.calendar.create_meet if provider is Google else account.calendar.create_teams_meeting
    result = make("Sync", "2026-12-28 10:00", "2026-12-28 11:00", "sam@example.com")

    assert account.written() == ["2026-12-28T10:00:00", "2026-12-28T11:00:00"]
    assert "example.com/a" in result


@pytest.mark.parametrize("new, written", [
    (dict(start_time="2026-12-30"), ["2026-12-30", "2027-01-01"]),
    (dict(start_time="2026-12-29", end_time="2026-12-30"), ["2026-12-29", "2026-12-30"]),
    (dict(start_time="2026-12-29T10:00:00", end_time="2026-12-29T11:00:00"), ["2026-12-29T10:00:00", "2026-12-29T11:00:00"]),
], ids=["start only", "both dates", "both times"])
def test_moving_an_all_day_event(provider, new, written):
    midnight = "" if provider is Google else "T00:00:00.0000000"
    account = provider("2026-12-28" + midnight, "2026-12-30" + midnight, all_day=True)
    account.calendar.update_event("e1", **new)

    assert account.written() == written


@pytest.mark.parametrize("new, written", [
    (dict(start_time="2026-12-28T15:00:00+11:00"), ["2026-12-28T04:00:00", "2026-12-28T05:30:00"]),
    (dict(start_time="2026-12-29", end_time="2026-12-30"), ["2026-12-29", "2026-12-30"]),
    (dict(start_time="2026-12-28T04:00:00Z", end_time="2026-12-28T06:00:00Z"), ["2026-12-28T04:00:00", "2026-12-28T06:00:00"]),
], ids=["start only", "both dates", "both times"])
def test_moving_a_meeting(provider, new, written):
    zone = "Z" if provider is Google else ".0000000"
    account = provider("2026-12-27T23:00:00" + zone, "2026-12-28T00:30:00" + zone)
    account.calendar.update_event("e1", **new)

    assert account.written() == written


def test_a_new_end_alone_leaves_the_start(provider):
    zone = "Z" if provider is Google else ".0000000"
    account = provider("2026-12-28T10:00:00" + zone, "2026-12-28T11:00:00" + zone)
    account.calendar.update_event("e1", end_time="2026-12-28T12:00:00Z")

    if provider is Google:
        assert account.written() == ["2026-12-28T10:00:00Z", "2026-12-28T12:00:00"]
    else:
        assert "start" not in account.sent and account.sent["end"]["dateTime"] == "2026-12-28T12:00:00"


def test_an_outlook_all_day_event_made_in_sydney_keeps_whole_days_across_a_clock_change():
    # 4 October 2026 has 23 hours in Sydney, and Graph gives its midnights in UTC.
    account = Outlook("2026-10-03T14:00:00.0000000", "2026-10-04T13:00:00.0000000", all_day=True)
    account.calendar.update_event("e1", start_time="2026-10-06")
    assert account.written() == ["2026-10-06", "2026-10-07"]

    account.calendar.update_event("e1", end_time="2026-10-06")
    assert account.written() == ["2026-10-04", "2026-10-06"]

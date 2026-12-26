"""`today` and `free` go by the clock of the computer they run on, not by UTC.

In Sydney the UTC day starts at 11 in the morning, so `today` left out every
morning meeting, and `free` offered 8 in the evening to 4 at night as working hours.

LLM-Note: Tests for connectonion/useful_tools/google_calendar.py and microsoft_calendar.py
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from connectonion.useful_tools import google_calendar, microsoft_calendar


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _google(events):
    """GoogleCalendar on a service that answers with the events inside the window it was asked for."""
    calendar = google_calendar.GoogleCalendar.__new__(google_calendar.GoogleCalendar)
    calendar._service = MagicMock()

    def listed(timeMin, timeMax, **_):
        inside = [event for event in events if _utc(event["start"]["dateTime"]) < _utc(timeMax)
                  and _utc(event["end"]["dateTime"]) > _utc(timeMin)]
        return MagicMock(execute=lambda: {"items": inside})
    calendar._service.events().list = listed
    return calendar


def _outlook(events):
    calendar = microsoft_calendar.MicrosoftCalendar.__new__(microsoft_calendar.MicrosoftCalendar)

    def graph(method, endpoint, params=None, **_):
        return {"value": [event for event in events
                          if _utc(event["start"]["dateTime"] + "Z") < _utc(params["endDateTime"])
                          and _utc(event["end"]["dateTime"] + "Z") > _utc(params["startDateTime"])]}
    calendar._request = graph
    return calendar


def _event(title, start, end, **fields):
    """The same event as both providers write it: Google with an offset, Graph as bare UTC."""
    suffix = "+00:00" if fields.pop("google") else ""
    return {"id": title, "summary": title, "subject": title, "start": {"dateTime": start + suffix},
            "end": {"dateTime": end + suffix}, **fields}


@pytest.fixture(params=["google", "outlook"])
def calendar(request):
    google = request.param == "google"
    return lambda *events: (_google if google else _outlook)([_event(*event, google=google) for event in events])


@pytest.fixture
def now(monkeypatch, local_zone):
    """Put the computer in a zone at a moment, given in UTC."""
    def at(zone, moment):
        local_zone(zone)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(_utc(moment).timestamp(), tz)

            @classmethod
            def utcnow(cls):
                return cls.now(timezone.utc).replace(tzinfo=None)
        monkeypatch.setattr(google_calendar, "datetime", Clock)
        monkeypatch.setattr(microsoft_calendar, "datetime", Clock)
    return at


@pytest.mark.parametrize("zone, moment, morning, tomorrow", [
    ("Australia/Sydney", "2026-12-28T04:00:00Z", "2026-12-27T22:00:00", "2026-12-28T22:00:00"),
    ("Asia/Shanghai", "2026-12-28T04:00:00Z", "2026-12-28T01:00:00", "2026-12-29T01:00:00"),
    ("America/Los_Angeles", "2026-12-29T04:00:00Z", "2026-12-28T17:00:00", "2026-12-29T17:00:00"),
    ("UTC", "2026-12-28T04:00:00Z", "2026-12-28T09:00:00", "2026-12-29T09:00:00"),
])
def test_today_is_the_day_on_this_computers_clock(calendar, now, zone, moment, morning, tomorrow):
    now(zone, moment)
    hour = timedelta(hours=1)
    result = calendar(*[(title, start, (datetime.fromisoformat(start) + hour).isoformat())
                        for title, start in [("Standup", morning), ("Not yet", tomorrow)]]).get_today_events()

    assert "Standup" in result and "Not yet" not in result


def test_today_is_25_hours_long_when_the_clocks_go_back(calendar, now):
    # Sydney, 5 April 2026: midnight is still +11:00, the last hour of the day is +10:00.
    now("Australia/Sydney", "2026-04-05T02:00:00Z")
    result = calendar(("First", "2026-04-04T13:00:00", "2026-04-04T13:30:00"),
                      ("Last", "2026-04-05T13:30:00", "2026-04-05T13:45:00"),
                      ("Next day", "2026-04-05T14:00:00", "2026-04-05T14:30:00")).get_today_events()

    assert "First" in result and "Last" in result and "Next day" not in result


def test_free_looks_at_local_working_hours_and_says_whose(calendar, local_zone):
    local_zone("Australia/Sydney")
    # 10:00 to 11:00 in Sydney.
    result = calendar(("Review", "2026-12-27T23:00:00", "2026-12-28T00:00:00")).find_free_slots("2026-12-28")

    assert "times in UTC+11:00" in result
    assert "09:00 AM - 10:00 AM" in result and "11:00 AM - 05:00 PM" in result


def test_outlook_today_prints_the_time_people_read_on_the_wall(now):
    now("Australia/Sydney", "2026-12-28T04:00:00Z")
    calendar = _outlook([_event("Standup", "2026-12-27T22:00:00", "2026-12-27T23:00:00", google=False)])

    assert "2026-12-28 09:00 AM +11:00: Standup" in calendar.get_today_events()


@pytest.mark.parametrize("midnight", ["2026-12-28T00:00:00", "2026-12-27T13:00:00"], ids=["in UTC", "shifted from Sydney"])
def test_an_outlook_all_day_event_takes_its_own_local_day(now, midnight):
    now("Australia/Sydney", "2026-12-28T04:00:00Z")

    def day(title, offset):
        start = datetime.fromisoformat(midnight) + timedelta(days=offset)
        return _event(title, start.isoformat(), (start + timedelta(days=1)).isoformat(), google=False, isAllDay=True)

    around = _outlook([day("Yesterday", -1), day("Tomorrow", 1)])
    assert around.get_today_events() == "No events scheduled for today."
    assert "09:00 AM - 05:00 PM" in around.find_free_slots("2026-12-28")
    assert "Leave" in _outlook([day("Leave", 0)]).get_today_events()
    assert "No free slots" in _outlook([day("Leave", 0)]).find_free_slots("2026-12-28")


def test_a_google_all_day_event_takes_the_local_day(local_zone):
    local_zone("Australia/Sydney")
    calendar = google_calendar.GoogleCalendar.__new__(google_calendar.GoogleCalendar)
    calendar._service = MagicMock()
    calendar._service.events().list().execute.return_value = {
        "items": [{"start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"}}]}

    assert "No free slots" in calendar.find_free_slots("2026-12-28")

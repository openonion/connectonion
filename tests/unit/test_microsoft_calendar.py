"""Test the MicrosoftCalendar tool functionality."""
"""
LLM-Note: Tests for microsoft calendar

What it tests:
- Microsoft Calendar functionality

Components under test:
- Module: microsoft_calendar
"""


import os
import pytest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock


class TestMicrosoftCalendarInit:
    """Test MicrosoftCalendar initialization."""

    def test_calendar_requires_microsoft_scopes(self):
        """Test that MicrosoftCalendar raises error when scopes are missing."""
        with patch.dict(os.environ, {"MICROSOFT_SCOPES": ""}, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            with pytest.raises(ValueError) as exc_info:
                MicrosoftCalendar()
            assert "Microsoft account not connected" in str(exc_info.value)
            assert "co auth microsoft" in str(exc_info.value)

    def test_calendar_init_with_valid_scopes(self):
        """Test that MicrosoftCalendar initializes with valid scopes."""
        with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite"}, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            assert calendar._access_token is None


class TestMicrosoftCalendarTokenManagement:
    """Test MicrosoftCalendar token management."""

    def test_get_access_token_requires_credentials(self):
        """Test that getting token requires credentials."""
        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "",
            "MICROSOFT_REFRESH_TOKEN": ""
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            with pytest.raises(ValueError) as exc_info:
                calendar._get_access_token()
            assert "account not connected" in str(exc_info.value)

    def test_get_access_token_returns_valid_token(self):
        """Test that valid token is returned."""
        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            token = calendar._get_access_token()
            assert token == "test-token"

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_process_refresh_does_not_write_global_or_project_files(
        self, mock_httpx, tmp_path, monkeypatch
    ):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".env").write_text(
            "MICROSOFT_ACCESS_TOKEN=old-access\n"
            "MICROSOFT_REFRESH_TOKEN=old-refresh\n"
        )
        config_dir = tmp_path / "co"
        config_dir.mkdir()

        response = MagicMock(status_code=200)
        response.json.return_value = {
            "access_token": "new-access",
            "refresh_token": "rotated-refresh",
            "expires_at": "2099-12-31T23:59:59Z",
        }
        mock_httpx.post.return_value = response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "old-access",
            "MICROSOFT_REFRESH_TOKEN": "old-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2000-01-01T00:00:00Z",
            "OPENONION_API_KEY": "test-key",
            "AGENT_CONFIG_PATH": str(config_dir),
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            assert MicrosoftCalendar()._get_access_token() == "new-access"

        assert not (config_dir / "keys.env").exists()
        assert (tmp_path / ".env").read_text() == (
            "MICROSOFT_ACCESS_TOKEN=old-access\nMICROSOFT_REFRESH_TOKEN=old-refresh\n"
        )


class TestMicrosoftCalendarDateTimeParsing:
    """Test datetime parsing utilities."""

    def test_parse_time_iso_format(self):
        """Test parsing ISO format datetime."""
        with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite"}, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()

            dt = calendar._parse_time("2024-01-15T14:00:00Z")
            assert dt.year == 2024
            assert dt.month == 1
            assert dt.day == 15
            assert dt.hour == 14

    def test_parse_time_simple_format(self):
        """Test parsing simple datetime format."""
        with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite"}, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()

            dt = calendar._parse_time("2024-01-15 14:00")
            assert dt.year == 2024
            assert dt.month == 1
            assert dt.day == 15
            assert dt.hour == 14

    def test_parse_time_invalid_format(self):
        """Test parsing invalid datetime format raises error."""
        with patch.dict(os.environ, {"MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite"}, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()

            with pytest.raises(ValueError) as exc_info:
                calendar._parse_time("invalid-time")
            assert "Cannot parse time" in str(exc_info.value)


class TestMicrosoftCalendarReadOperations:
    """Test MicrosoftCalendar read operations with mocked API."""

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_list_events(self, mock_httpx):
        """Test listing calendar events."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'value': [
                {
                    'id': 'event-1',
                    'subject': 'Team Meeting',
                    'start': {'dateTime': '2024-01-15T10:00:00Z'},
                    'end': {'dateTime': '2024-01-15T11:00:00Z'},
                    'attendees': [
                        {'emailAddress': {'address': 'alice@example.com'}}
                    ],
                    'onlineMeetingUrl': 'https://teams.microsoft.com/l/meetup-join/...'
                }
            ]
        }
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.list_events(days_ahead=7)

            assert "Team Meeting" in result
            assert "alice@example.com" in result

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_get_today_events_empty(self, mock_httpx):
        """Test getting today's events when none exist."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'value': []}
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.get_today_events()

            assert "No events scheduled for today" in result


class TestMicrosoftCalendarCreateOperations:
    """Test MicrosoftCalendar create operations with mocked API."""

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_create_event(self, mock_httpx):
        """Test creating a calendar event."""
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            'id': 'new-event-123',
            'subject': 'New Meeting',
            'webLink': 'https://outlook.office.com/calendar/...'
        }
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.create_event(
                title="New Meeting",
                start_time="2024-01-15 14:00",
                end_time="2024-01-15 15:00"
            )

            assert "Event created" in result
            assert "New Meeting" in result

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_a_slow_create_is_waited_for(self, mock_httpx):
        """httpx gives up after 5 s, and the event it gave up on may still be created."""
        import httpx
        mock_httpx.request.return_value = MagicMock(status_code=201)

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            MicrosoftCalendar().create_event("New Meeting", "2024-01-15 14:00", "2024-01-15 15:00")

        assert httpx.Timeout(mock_httpx.request.call_args.kwargs["timeout"]).read == 60

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_create_teams_meeting(self, mock_httpx):
        """Test creating a Teams meeting."""
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            'id': 'teams-meeting-123',
            'subject': 'Teams Sync',
            'onlineMeetingUrl': 'https://teams.microsoft.com/l/meetup-join/...'
        }
        # A work account's calendar can host Teams; the POST follows the check.
        calendar_response = MagicMock(status_code=200)
        calendar_response.json.return_value = {'allowedOnlineMeetingProviders': ['teamsForBusiness']}
        mock_httpx.request.side_effect = [calendar_response, mock_response]

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.create_teams_meeting(
                title="Teams Sync",
                start_time="2024-01-15 14:00",
                end_time="2024-01-15 15:00",
                attendees="alice@example.com,bob@example.com"
            )

            assert "Teams meeting created" in result
            assert "Teams Sync" in result


class TestMicrosoftCalendarUpdateDeleteOperations:
    """Test MicrosoftCalendar update and delete operations."""

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_update_event(self, mock_httpx):
        """Test updating a calendar event."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'id': 'event-123',
            'subject': 'Updated Meeting'
        }
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.update_event(
                event_id="event-123",
                title="Updated Meeting"
            )

            assert "Event updated" in result

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_delete_event(self, mock_httpx):
        """Test deleting a calendar event."""
        mock_response = MagicMock()
        mock_response.status_code = 204
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.delete_event("event-123")

            assert "Event deleted" in result
            assert "event-123" in result


class TestMicrosoftCalendarAvailability:
    """Test MicrosoftCalendar availability checking."""

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_check_availability_free(self, mock_httpx):
        """Test checking availability when time is free."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'value': []}
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.check_availability("2024-01-15 14:00")

            assert "FREE" in result

    @patch('connectonion.useful_tools.microsoft_calendar.httpx')
    def test_check_availability_busy(self, mock_httpx):
        """Test checking availability when time is busy."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'value': [
                {
                    'subject': 'Existing Meeting',
                    'start': {'dateTime': '2024-01-15T14:00:00Z'}
                }
            ]
        }
        mock_httpx.request.return_value = mock_response

        with patch.dict(os.environ, {
            "MICROSOFT_SCOPES": "Calendars.Read,Calendars.ReadWrite",
            "MICROSOFT_ACCESS_TOKEN": "test-token",
            "MICROSOFT_REFRESH_TOKEN": "test-refresh",
            "MICROSOFT_TOKEN_EXPIRES_AT": "2099-12-31T23:59:59Z"
        }, clear=False):
            from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
            calendar = MicrosoftCalendar()
            result = calendar.check_availability("2024-01-15 14:00")

            assert "BUSY" in result
            assert "Existing Meeting" in result


class TestMicrosoftCalendarSaysWhichZone:
    """Graph returns UTC wall times with no offset; printing them bare is a trap (#1755).

    A Sydney user saw "Client call 06:00 AM" for a 4 pm meeting, and a create at
    "16:00" was confirmed as "Start: 04:00 PM" while Graph was sent 16:00 UTC.
    Same contract as GoogleCalendar: every printed time names its zone.
    """

    @staticmethod
    def _calendar(response):
        from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
        calendar = MicrosoftCalendar.__new__(MicrosoftCalendar)
        calendar.sent = []

        def fake_request(method, endpoint, **kwargs):
            calendar.sent.append((method, endpoint, kwargs))
            return response
        calendar._request = fake_request
        return calendar

    def test_a_listed_event_is_labelled_utc(self):
        calendar = self._calendar({"value": [{
            "id": "E1", "subject": "Client call",
            "start": {"dateTime": "2026-09-28T06:00:00.0000000", "timeZone": "UTC"},
            "end": {"dateTime": "2026-09-28T07:00:00.0000000", "timeZone": "UTC"}}]})

        assert "2026-09-28 06:00 AM UTC: Client call" in calendar.list_events()

    def test_a_naive_create_is_confirmed_as_utc_which_is_what_graph_got(self):
        calendar = self._calendar({"id": "NEW", "webLink": ""})

        result = calendar.create_event("Dentist", "2026-09-28 16:00", "2026-09-28 17:00")

        assert calendar.sent[-1][2]["json"]["start"] == {"dateTime": "2026-09-28T16:00:00", "timeZone": "UTC"}
        assert "Start: 2026-09-28 04:00 PM UTC" in result

    def test_a_create_with_an_offset_is_confirmed_in_that_offset(self):
        calendar = self._calendar({"id": "NEW", "webLink": ""})

        result = calendar.create_event("Dentist", "2026-09-28T16:00:00+10:00", "2026-09-28T17:00:00+10:00")

        assert calendar.sent[-1][2]["json"]["start"]["dateTime"] == "2026-09-28T06:00:00"
        assert "Start: 2026-09-28 04:00 PM +10:00" in result

    def test_free_slots_say_their_zone(self):
        calendar = self._calendar({"value": []})

        assert "UTC" in calendar.find_free_slots("2026-09-28")


class TestMicrosoftCalendarBusyDay:
    """Graph pages calendarView ten events at a time, so a full day was read as its first ten."""

    @staticmethod
    def _calendar(events):
        from connectonion.useful_tools.microsoft_calendar import MicrosoftCalendar
        calendar = MicrosoftCalendar.__new__(MicrosoftCalendar)

        def graph(method, endpoint, params=None, **kwargs):
            skip = int(endpoint.partition("$skip=")[2] or 0)
            page = {"value": events[skip:skip + 10]}
            if skip + 10 < len(events):
                page["@odata.nextLink"] = f"{MicrosoftCalendar.GRAPH_API_URL}/me/calendar/calendarView?$skip={skip + 10}"
            return page
        calendar._request = graph
        return calendar

    @staticmethod
    def _event(start, end, **fields):
        return {"id": start, "subject": f"Event {start}", "start": {"dateTime": start}, "end": {"dateTime": end},
                "attendees": [{"emailAddress": {"address": "sam@example.com"}}], **fields}

    def _half_hours(self):
        """Back to back for three days, so 28 December is full in any time zone."""
        times = [(datetime(2026, 12, 27) + timedelta(minutes=30 * i)).isoformat() for i in range(145)]
        return [self._event(start, end) for start, end in zip(times, times[1:])]

    def test_a_fully_booked_day_has_no_free_slot(self):
        assert "No free slots" in self._calendar(self._half_hours()).find_free_slots("2026-12-28")

    def test_today_and_meetings_show_every_event(self):
        calendar = self._calendar(self._half_hours())

        assert calendar.get_today_events().count("Event ") == 144
        assert calendar.get_upcoming_meetings().count("Event ") == 144

    @pytest.mark.parametrize("fields", [{"showAs": "free", "isAllDay": True}, {"showAs": "busy", "isCancelled": True}])
    def test_a_holiday_or_a_cancelled_event_does_not_fill_the_day(self, fields):
        calendar = self._calendar([self._event("2026-12-28T00:00:00.0000000", "2026-12-29T00:00:00.0000000", **fields)])

        assert "09:00 AM - 05:00 PM" in calendar.find_free_slots("2026-12-28")
        assert "FREE" in calendar.check_availability("2026-12-28 10:00")


class TestMicrosoftCalendarAllDay:
    """An all-day event is a date; "12:00 AM UTC" is the morning, or the day before, for most people."""

    # Graph gives the midnight in UTC, or shifted from the zone the event was made in.
    @pytest.mark.parametrize("start, end", [
        ("2026-12-28T00:00:00.0000000", "2026-12-29T00:00:00.0000000"),
        ("2026-12-27T13:00:00.0000000", "2026-12-28T13:00:00.0000000"),
        ("2026-12-28T08:00:00.0000000", "2026-12-29T08:00:00.0000000"),
    ], ids=["UTC", "Sydney", "Los Angeles"])
    def test_every_read_shows_the_date(self, start, end, monkeypatch):
        class ThatDay(datetime):
            now = utcnow = classmethod(lambda cls, tz=None: cls(2026, 12, 28, 12))
        monkeypatch.setattr("connectonion.useful_tools.microsoft_calendar.datetime", ThatDay)
        holiday = {"id": "H", "subject": "Holiday", "isAllDay": True, "attendees": [{"emailAddress": {"address": "sam@example.com"}}],
                   "start": {"dateTime": start}, "end": {"dateTime": end}}
        calendar = TestMicrosoftCalendarSaysWhichZone._calendar({"value": [holiday]})
        read = TestMicrosoftCalendarSaysWhichZone._calendar(holiday).get_event("H")

        for shown in (calendar.list_events(), calendar.get_today_events(), calendar.get_upcoming_meetings()):
            assert "- 2026-12-28 (all day): Holiday" in shown
        assert "Start: 2026-12-28 (all day)\nEnd: 2026-12-29 (not included)" in read
        assert "Holiday at 2026-12-28 (all day)" in calendar.check_availability("2026-12-28 10:00")
        assert all("isAllDay" in sent[2]["params"]["$select"] for sent in calendar.sent)

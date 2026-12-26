"""
Purpose: Microsoft Calendar integration tool for managing events via Microsoft Graph API
LLM-Note:
  Dependencies: imports from [os, datetime, httpx] | imported by [useful_tools/__init__.py] | requires OAuth tokens from 'co auth microsoft' | tested by [tests/unit/test_microsoft_calendar.py]
  Data flow: Agent calls MicrosoftCalendar methods → refresh validates the ambient OpenOnion account before exchanging locally owned Microsoft tokens via oo-api → HTTP calls to Graph API (https://graph.microsoft.com/v1.0) → returns formatted results (event lists, confirmations, free slots)
  State/Effects: reads and locally refreshes MICROSOFT_* OAuth tokens | persists rotated tokens to user keys.env and an existing project .env | makes HTTP calls to Microsoft Graph API | can create/update/delete events, create Teams meetings
  Integration: exposes MicrosoftCalendar class with list_events(), get_today_events(), get_event(), create_event(), update_event(), delete_event(), create_teams_meeting(), get_upcoming_meetings(), find_free_slots(), check_availability() | used as agent tool via Agent(tools=[MicrosoftCalendar()])
  Performance: network I/O per API call | batch fetching for list operations | date parsing for queries
  Errors: raises ValueError if OAuth not configured | Graph 401/403 and other non-2xx responses raise ProviderCredentialError with a status code and a next command, never the response body | returns error strings for display | driven from the terminal by cli/commands/outlook_calendar_commands.py (`co outlook calendar`)

Microsoft Calendar tool for managing calendar events via Microsoft Graph API.

Usage:
    from connectonion import Agent, MicrosoftCalendar

    calendar = MicrosoftCalendar()
    agent = Agent("assistant", tools=[calendar])

    # Agent can now use:
    # - list_events(days_ahead, max_results)
    # - get_today_events()
    # - get_event(event_id)
    # - create_event(title, start_time, end_time, description, attendees, location)
    # - update_event(event_id, title, start_time, end_time, description, attendees, location)
    # - delete_event(event_id)
    # - create_teams_meeting(title, start_time, end_time, attendees, description)
    # - get_upcoming_meetings(days_ahead)
    # - find_free_slots(date, duration_minutes)
    # - check_availability(datetime_str)

Example:
    from connectonion import Agent, MicrosoftCalendar

    calendar = MicrosoftCalendar()
    agent = Agent(
        name="calendar-assistant",
        system_prompt="You are a calendar assistant.",
        tools=[calendar]
    )

    agent.input("What meetings do I have today?")
    agent.input("Schedule a meeting with alice@example.com tomorrow at 2pm")
"""

import os
import re
import shlex
from urllib.parse import urlsplit
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from ..backend import backend_url

# Graph writes event times with seven fractional-second digits
# ("2026-09-28T06:00:00.0000000"); datetime.fromisoformat takes three or six
# before Python 3.11. On 3.10, which pyproject supports, every calendar read
# failed as soon as the calendar held one event (#1717).
_FRACTION = re.compile(r"\.(\d+)")


def _graph_datetime(value: str) -> datetime:
    """Parse a Graph (or ISO) time on every supported Python: fraction to six digits."""
    value = value.replace("Z", "+00:00")
    return datetime.fromisoformat(_FRACTION.sub(lambda m: "." + (m.group(1) + "000000")[:6], value, count=1))
from ..credentials import require_ambient_api_key
from ..provider_credentials import resolve_provider_credentials, refresh_credentials, token_expiry
from .outlook import TIMEOUT


class MicrosoftCalendar:
    """Microsoft Calendar tool for managing events via Microsoft Graph API."""

    GRAPH_API_URL = "https://graph.microsoft.com/v1.0"

    @property
    def _credentials(self):
        if not hasattr(self, "_credential_record"):
            self._credential_record = resolve_provider_credentials("microsoft")
        return self._credential_record

    @_credentials.setter
    def _credentials(self, value):
        self._credential_record = value

    def __init__(self):
        """Initialize Microsoft Calendar tool.

        Validates that Microsoft OAuth is configured with Calendar scopes.
        Raises ValueError if credentials are missing.
        """
        self._credentials = resolve_provider_credentials("microsoft")
        scopes = self._credentials.get("SCOPES") or ""
        if not scopes:
            self._credentials.require_configured()
        if scopes and "Calendars" not in scopes:
            raise ValueError(
                "Missing Microsoft Calendar scopes.\n"
                f"Current scopes: {scopes}\n"
                "Please authorize Microsoft Calendar access:\n"
                "  co auth microsoft"
            )

        self._access_token = None

    _parse_token_expiry = staticmethod(token_expiry)

    def _get_access_token(self) -> str:
        # Mail and Calendar must classify expiry and partial records identically.
        from .outlook import Outlook
        return Outlook._get_access_token(self)

    def _refresh_via_backend(self, refresh_token: str) -> str:
        from ..provider_credentials import ProviderCredentialError
        api_key = require_ambient_api_key()
        if refresh_token and refresh_token != self._credentials.get("REFRESH_TOKEN"):
            raise ProviderCredentialError("record_changed", "Refresh token differs from the selected account.", "co status")
        return refresh_credentials(self._credentials, backend=backend_url(),
                                   api_key=api_key, post=httpx.post)

    def _request(self, method: str, endpoint: str, **kwargs) -> dict:
        """Make authenticated request to Microsoft Graph API."""
        kwargs.setdefault("timeout", TIMEOUT)
        token = self._get_access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            # As Outlook: co rem asks for times in the owner's zone (Prefer: outlook.timezone).
            **kwargs.pop("headers", {}),
        }

        url = f"{self.GRAPH_API_URL}{endpoint}"
        response = httpx.request(method, url, headers=headers, **kwargs)

        if response.status_code == 401:
            refresh_token = self._credentials.get("REFRESH_TOKEN")
            if refresh_token:
                self._access_token = None
                token = self._refresh_via_backend(refresh_token)
                headers["Authorization"] = f"Bearer {token}"
                response = httpx.request(method, url, headers=headers, **kwargs)

        if response.status_code in (401, 403):
            from ..provider_credentials import ProviderCredentialError
            raise ProviderCredentialError("permission_denied" if response.status_code == 403 else "reauth_required",
                "Microsoft permission denied." if response.status_code == 403 else "Microsoft authorization expired.",
                self._credentials.auth_command)
        if response.status_code not in [200, 201, 202, 204]:
            # Same shape as Outlook: the status is the diagnosis, the body is
            # tenant text that must not reach a terminal or an agent transcript.
            from ..provider_credentials import ProviderCredentialError
            raise ProviderCredentialError("provider_unavailable",
                f"Microsoft Graph API error (HTTP {response.status_code}).", "co outlook calendar list")

        if response.status_code == 204:
            return {}
        return response.json()

    def _confirmed_time(self, typed: str, converted: datetime) -> str:
        """The time as the caller wrote it, when they said which zone they meant.

        Same contract as GoogleCalendar (#1755): an input with an offset is
        confirmed in that offset, so the line can be checked against what was
        typed; a naive input was sent to Graph as UTC and is confirmed as UTC.
        """
        try:
            original = _graph_datetime(str(typed))
        except ValueError:
            return self._format_datetime(converted.isoformat())
        if original.tzinfo is None:
            return self._format_datetime(converted.isoformat())
        return self._format_datetime(original.isoformat())

    def _format_datetime(self, dt_str: str) -> str:
        """A readable time that says which zone it is in.

        Graph returns event times as bare wall clock in UTC (no Prefer:
        outlook.timezone header is sent), and every event is written with
        timeZone "UTC". Printed without a zone, a Sydney user read "Client call
        06:00 AM" for a 4 pm meeting (#1755). Naive therefore means UTC here; a
        value carrying its own offset keeps it.
        """
        dt = _graph_datetime(dt_str)
        shown = dt.strftime('%Y-%m-%d %I:%M %p')
        if dt.tzinfo is None or dt.utcoffset() == timedelta(0):
            return f"{shown} UTC"
        offset = dt.strftime('%z')
        return f"{shown} {offset[:3]}:{offset[3:]}"

    def _parse_time(self, time_str: str) -> datetime:
        """Parse a time as naive UTC: offsets are converted, naive means UTC.

        Every event is sent to Graph with timeZone "UTC", so a value carrying
        its own offset ("2026-09-10T20:00:00+10:00") has to be converted before
        it is stripped — passing it through unconverted would book the meeting
        ten hours late. Same contract as GoogleCalendar.
        """
        try:
            parsed = _graph_datetime(time_str)
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
            return parsed.replace(microsecond=0)
        for fmt in ['%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M']:
            try:
                return datetime.strptime(time_str, fmt)
            except ValueError:
                continue

        raise ValueError(f"Cannot parse time: {time_str}. Use format: YYYY-MM-DD HH:MM or ISO format")

    # === Reading Events ===

    def list_events(self, days_ahead: int = 7, max_results: int = 20) -> str:
        """List upcoming calendar events.

        Args:
            days_ahead: Number of days to look ahead (default: 7)
            max_results: Maximum number of events to return (default: 20)

        Returns:
            Formatted string with event list
        """
        now = datetime.utcnow()
        end = now + timedelta(days=days_ahead)

        endpoint = "/me/calendar/calendarView"
        params = {
            "startDateTime": now.isoformat() + 'Z',
            "endDateTime": end.isoformat() + 'Z',
            "$top": max_results,
            "$orderby": "start/dateTime",
            "$select": "id,subject,start,end,attendees,onlineMeeting,onlineMeetingUrl"
        }

        result = self._request("GET", endpoint, params=params)
        events = result.get('value', [])

        if not events:
            return f"No upcoming events in the next {days_ahead} days."

        output = [f"Upcoming events (next {days_ahead} days):\n"]
        for event in events:
            start = event.get('start', {}).get('dateTime', '')
            subject = event.get('subject', 'No title')
            event_id = event['id']

            attendees = event.get('attendees', [])
            attendee_str = ""
            if attendees:
                attendee_emails = [a.get('emailAddress', {}).get('address', '') for a in attendees]
                if attendee_emails:
                    attendee_str = f"\n   Attendees: {', '.join(attendee_emails)}"

            meeting_url = event.get('onlineMeetingUrl', '')
            meeting_str = f"\n   Meeting: {meeting_url}" if meeting_url else ""

            output.append(f"- {self._format_datetime(start)}: {subject}")
            output.append(f"   ID: {event_id}{attendee_str}{meeting_str}\n")

        return "\n".join(output)

    def get_today_events(self) -> str:
        """Get today's calendar events.

        Returns:
            Formatted string with today's events
        """
        now = datetime.utcnow()
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_day = now.replace(hour=23, minute=59, second=59, microsecond=999999)

        endpoint = "/me/calendar/calendarView"
        params = {
            "startDateTime": start_of_day.isoformat() + 'Z',
            "endDateTime": end_of_day.isoformat() + 'Z',
            "$orderby": "start/dateTime",
            "$select": "id,subject,start,end,onlineMeetingUrl"
        }

        result = self._request("GET", endpoint, params=params)
        events = result.get('value', [])

        if not events:
            return "No events scheduled for today."

        output = ["Today's events:\n"]
        for event in events:
            start = event.get('start', {}).get('dateTime', '')
            subject = event.get('subject', 'No title')
            meeting_url = event.get('onlineMeetingUrl', '')
            meeting_str = f" [Meeting: {meeting_url}]" if meeting_url else ""

            output.append(f"- {self._format_datetime(start)}: {subject}{meeting_str}")

        return "\n".join(output)

    def get_event(self, event_id: str) -> str:
        """Get detailed information about a specific event.

        Args:
            event_id: Calendar event ID

        Returns:
            Formatted event details
        """
        endpoint = f"/me/calendar/events/{event_id}"
        params = {
            "$select": "subject,start,end,body,location,attendees,onlineMeeting,onlineMeetingUrl"
        }

        event = self._request("GET", endpoint, params=params)

        subject = event.get('subject', 'No title')
        start = event.get('start', {}).get('dateTime', '')
        end = event.get('end', {}).get('dateTime', '')
        body = event.get('body', {}).get('content', 'No description')
        location = event.get('location', {}).get('displayName', 'No location')

        attendees = event.get('attendees', [])
        attendee_list = []
        for a in attendees:
            email = a.get('emailAddress', {}).get('address', '')
            status = a.get('status', {}).get('response', 'none')
            attendee_list.append(f"{email} ({status})")

        meeting_url = self._meeting_url(event) or 'No meeting link'

        output = [
            f"Event: {subject}",
            f"Start: {self._format_datetime(start)}",
            f"End: {self._format_datetime(end)}",
            f"Description: {body}",
            f"Location: {location}",
            f"Meeting: {meeting_url}",
        ]

        if attendee_list:
            output.append("Attendees:\n  " + "\n  ".join(attendee_list))

        return "\n".join(output)

    # === Creating Events ===

    def create_event(self, title: str, start_time: str, end_time: str,
                     description: str = None, attendees: str = None,
                     location: str = None) -> str:
        """Create a new calendar event.

        Args:
            title: Event title
            start_time: Start time (ISO format or "YYYY-MM-DD HH:MM")
            end_time: End time (ISO format or "YYYY-MM-DD HH:MM")
            description: Optional event description
            attendees: Optional comma-separated email addresses
            location: Optional location

        Returns:
            Confirmation with event ID and details
        """
        start_dt = self._parse_time(start_time)
        end_dt = self._parse_time(end_time)

        event = {
            "subject": title,
            "start": {
                "dateTime": start_dt.isoformat(),
                "timeZone": "UTC"
            },
            "end": {
                "dateTime": end_dt.isoformat(),
                "timeZone": "UTC"
            }
        }

        if description:
            event["body"] = {
                "contentType": "Text",
                "content": description
            }

        if location:
            event["location"] = {"displayName": location}

        if attendees:
            event["attendees"] = [
                {
                    "emailAddress": {"address": email.strip()},
                    "type": "required"
                }
                for email in attendees.split(',')
            ]

        created_event = self._request("POST", "/me/calendar/events", json=event)

        return f"Event created: {title}\nStart: {self._confirmed_time(start_time, start_dt)}\nEvent ID: {created_event['id']}\nLink: {created_event.get('webLink', '')}"

    def create_teams_meeting(self, title: str, start_time: str, end_time: str,
                             attendees: str, description: str = None) -> str:
        """Create a Microsoft Teams meeting.

        Args:
            title: Meeting title
            start_time: Start time (ISO format or "YYYY-MM-DD HH:MM")
            end_time: End time (ISO format or "YYYY-MM-DD HH:MM")
            attendees: Comma-separated email addresses
            description: Optional meeting description

        Returns:
            Confirmation with Teams meeting link
        """
        start_dt = self._parse_time(start_time)
        end_dt = self._parse_time(end_time)
        self._require_teams_provider()

        event = {
            "subject": title,
            "start": {
                "dateTime": start_dt.isoformat(),
                "timeZone": "UTC"
            },
            "end": {
                "dateTime": end_dt.isoformat(),
                "timeZone": "UTC"
            },
            "attendees": [
                {
                    "emailAddress": {"address": email.strip()},
                    "type": "required"
                }
                for email in attendees.split(',')
            ],
            "isOnlineMeeting": True,
            "onlineMeetingProvider": "teamsForBusiness"
        }

        if description:
            event["body"] = {
                "contentType": "Text",
                "content": description
            }

        created_event = self._request("POST", "/me/calendar/events", json=event)

        meeting_url = self._meeting_url(created_event)
        if not meeting_url:
            from ..provider_credentials import ProviderCredentialError
            event_id = created_event.get('id')
            if isinstance(event_id, str) and event_id and not any(ord(c)<32 for c in event_id):
                raise ProviderCredentialError('meeting_link_unconfirmed',
                    f'Event created (ID: {event_id}), but its Teams link is not confirmed. '
                    'Inspect this event; do not repeat creation.',
                    shlex.join(['co','outlook','calendar','read',event_id]))
            raise ProviderCredentialError('creation_unconfirmed',
                'Microsoft accepted the request but returned no confirmed Teams link or usable event ID. '
                'Inspect the calendar before retrying creation.', 'co outlook calendar list')

        return f"Teams meeting created: {title}\nStart: {self._confirmed_time(start_time, start_dt)}\nTeams link: {meeting_url}\nEvent ID: {created_event['id']}"

    def _require_teams_provider(self) -> None:
        """Refuse before the POST when this calendar cannot host Teams (#1719).

        On a personal Microsoft account Graph reports
        allowedOnlineMeetingProviders ['unknown'], silently ignores
        isOnlineMeeting, creates the event anyway, and Outlook mails every
        attendee an invitation with no link. The post-create link check cannot
        undo that, so the only safe place to stop is before anything is written.
        """
        calendar = self._request("GET", "/me/calendar",
                                 params={"$select": "allowedOnlineMeetingProviders"})
        providers = calendar.get("allowedOnlineMeetingProviders")
        if isinstance(providers, list) and "teamsForBusiness" in providers:
            return
        from ..provider_credentials import ProviderCredentialError
        raise ProviderCredentialError('teams_unavailable',
            "This Microsoft account can't create Teams meetings "
            "(Teams meetings need a work or school account; personal accounts aren't supported). "
            "No event was created and no invitation was sent. "
            "To book it anyway, put a link from another service in --description and use create.",
            'co outlook calendar create --help')

    @staticmethod
    def _meeting_url(event: dict) -> str | None:
        """Only a usable HTTPS link confirms the requested meeting outcome."""
        meeting = event.get('onlineMeeting')
        candidates = [meeting.get('joinUrl') if isinstance(meeting, dict) else None,
                      event.get('onlineMeetingUrl')]
        for value in candidates:
            if not isinstance(value, str) or any(c.isspace() for c in value):
                continue
            try:
                parsed = urlsplit(value)
            except ValueError:
                continue
            if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password:
                return value
        return None

    def update_event(self, event_id: str, title: str = None, start_time: str = None,
                     end_time: str = None, description: str = None,
                     attendees: str = None, location: str = None) -> str:
        """Update an existing calendar event.

        Args:
            event_id: Calendar event ID
            title: Optional new title
            start_time: Optional new start time
            end_time: Optional new end time
            description: Optional new description
            attendees: Optional new comma-separated attendees
            location: Optional new location

        Returns:
            Confirmation message
        """
        updates = {}

        if title:
            updates["subject"] = title
        if description:
            updates["body"] = {"contentType": "Text", "content": description}
        if location:
            updates["location"] = {"displayName": location}
        if start_time:
            start_dt = self._parse_time(start_time)
            updates["start"] = {"dateTime": start_dt.isoformat(), "timeZone": "UTC"}
        if end_time:
            end_dt = self._parse_time(end_time)
            updates["end"] = {"dateTime": end_dt.isoformat(), "timeZone": "UTC"}
        if attendees:
            updates["attendees"] = [
                {"emailAddress": {"address": email.strip()}, "type": "required"}
                for email in attendees.split(',')
            ]

        endpoint = f"/me/calendar/events/{event_id}"
        updated_event = self._request("PATCH", endpoint, json=updates)

        return f"Event updated: {updated_event.get('subject', 'Unknown')}\nEvent ID: {event_id}"

    def delete_event(self, event_id: str) -> str:
        """Delete a calendar event.

        Args:
            event_id: Calendar event ID

        Returns:
            Confirmation message
        """
        endpoint = f"/me/calendar/events/{event_id}"
        self._request("DELETE", endpoint)

        return f"Event deleted: {event_id}"

    # === Meeting Management ===

    def get_upcoming_meetings(self, days_ahead: int = 7) -> str:
        """Get upcoming meetings (events with attendees).

        Args:
            days_ahead: Number of days to look ahead (default: 7)

        Returns:
            Formatted list of upcoming meetings
        """
        now = datetime.utcnow()
        end = now + timedelta(days=days_ahead)

        endpoint = "/me/calendar/calendarView"
        params = {
            "startDateTime": now.isoformat() + 'Z',
            "endDateTime": end.isoformat() + 'Z',
            "$orderby": "start/dateTime",
            "$select": "id,subject,start,attendees,onlineMeetingUrl"
        }

        result = self._request("GET", endpoint, params=params)
        events = result.get('value', [])

        meetings = [e for e in events if e.get('attendees')]

        if not meetings:
            return f"No upcoming meetings in the next {days_ahead} days."

        output = [f"Upcoming meetings (next {days_ahead} days):\n"]
        for meeting in meetings:
            start = meeting.get('start', {}).get('dateTime', '')
            subject = meeting.get('subject', 'No title')
            attendees = meeting.get('attendees', [])
            attendee_emails = [a.get('emailAddress', {}).get('address', '') for a in attendees]
            meeting_url = meeting.get('onlineMeetingUrl', '')

            output.append(f"- {self._format_datetime(start)}: {subject}")
            output.append(f"   Attendees: {', '.join(attendee_emails)}")
            if meeting_url:
                output.append(f"   Meeting: {meeting_url}")
            output.append("")

        return "\n".join(output)

    def find_free_slots(self, date: str, duration_minutes: int = 60) -> str:
        """Find free time slots on a specific date.

        Args:
            date: Date to check (YYYY-MM-DD format)
            duration_minutes: Desired meeting duration (default: 60)

        Returns:
            List of available time slots
        """
        target_date = datetime.strptime(date, '%Y-%m-%d')
        start_of_day = target_date.replace(hour=9, minute=0, second=0)
        end_of_day = target_date.replace(hour=17, minute=0, second=0)

        endpoint = "/me/calendar/calendarView"
        params = {
            "startDateTime": start_of_day.isoformat() + 'Z',
            "endDateTime": end_of_day.isoformat() + 'Z',
            "$orderby": "start/dateTime",
            "$select": "start,end"
        }

        result = self._request("GET", endpoint, params=params)
        events = result.get('value', [])

        free_slots = []
        current_time = start_of_day

        for event in events:
            event_start_str = event.get('start', {}).get('dateTime', '')
            event_end_str = event.get('end', {}).get('dateTime', '')

            if not event_start_str or not event_end_str:
                continue

            event_start = _graph_datetime(event_start_str).replace(tzinfo=None)
            event_end = _graph_datetime(event_end_str).replace(tzinfo=None)

            if (event_start - current_time).total_seconds() >= duration_minutes * 60:
                free_slots.append(f"{current_time.strftime('%I:%M %p')} - {event_start.strftime('%I:%M %p')}")

            current_time = max(current_time, event_end)

        if (end_of_day - current_time).total_seconds() >= duration_minutes * 60:
            free_slots.append(f"{current_time.strftime('%I:%M %p')} - {end_of_day.strftime('%I:%M %p')}")

        if not free_slots:
            return f"No free slots available on {date} for {duration_minutes} minute meetings."

        # The day is searched 09:00-17:00 UTC and the slots are UTC wall times.
        return f"Free slots on {date} ({duration_minutes}+ minutes, times in UTC):\n" + "\n".join(f"  - {slot}" for slot in free_slots)

    def check_availability(self, datetime_str: str) -> str:
        """Check if a specific time is free.

        Args:
            datetime_str: DateTime to check (ISO format or "YYYY-MM-DD HH:MM")

        Returns:
            Whether the time slot is available
        """
        target_time = self._parse_time(datetime_str)
        check_end = target_time + timedelta(hours=1)

        endpoint = "/me/calendar/calendarView"
        params = {
            "startDateTime": target_time.isoformat() + 'Z',
            "endDateTime": check_end.isoformat() + 'Z',
            "$select": "subject,start,end"
        }

        result = self._request("GET", endpoint, params=params)
        events = result.get('value', [])

        if not events:
            return f"Time slot {self._format_datetime(target_time.isoformat())} is FREE"

        conflicts = []
        for event in events:
            subject = event.get('subject', 'Untitled')
            start = event.get('start', {}).get('dateTime', '')
            conflicts.append(f"- {subject} at {self._format_datetime(start)}")

        return f"Time slot {self._format_datetime(target_time.isoformat())} is BUSY:\n" + "\n".join(conflicts)

"""`co teams-meeting recent` finds transcripts as the signed-in user, from the calendar.

It used Graph's getAllTranscripts, which accepts only an application token,
never a signed-in user's, so it could not have worked for anyone. It now reads
the calendar's Teams meetings, finds each one's meeting ID from its join link
and lists that meeting's transcripts: meetings you organized and ones you were
invited to.
"""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
JOIN = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%40thread.v2/0"


@pytest.fixture
def graph(monkeypatch):
    calls = []
    answers = {
        "me/calendarView": {"value": [
            {"subject": "Standup", "start": {"dateTime": "2026-12-23T01:00:00"}, "isOnlineMeeting": True,
             "onlineMeeting": {"joinUrl": JOIN}},
            {"subject": "Lunch", "start": {"dateTime": "2026-12-22T03:00:00"}, "isOnlineMeeting": False},
            {"subject": "Zoom call", "onlineMeeting": {"joinUrl": "https://zoom.us/j/1"}},
        ]},
        "me/onlineMeetings": {"value": [{"id": "MEETING-1"}]},
        "me/onlineMeetings/MEETING-1/transcripts": {"value": [{"id": "T-1", "createdDateTime": "2026-12-23T01:40:00Z"}]},
    }

    def respond(method, url, **kwargs):
        path = url.split("/v1.0/", 1)[1]
        calls.append((path, kwargs.get("params") or {}))
        return httpx.Response(200, json=answers[path])

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(api, "oauth_token", lambda provider: "token")
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    return calls


def test_recent_lists_calendar_meetings_that_have_a_transcript(graph):
    result = runner.invoke(app, ["teams-meeting", "recent", "--days", "7"])
    assert result.exit_code == 0, result.output
    answer = json.loads(result.stdout)
    assert answer["meetings"] == [{"subject": "Standup", "start": {"dateTime": "2026-12-23T01:00:00"},
                                   "meetingId": "MEETING-1",
                                   "transcripts": [{"id": "T-1", "createdDateTime": "2026-12-23T01:40:00Z"}]}]
    assert answer["next"] == "co teams-meeting text <meetingId> <transcriptId>"
    paths = [path for path, _ in graph]
    assert paths == ["me/calendarView", "me/onlineMeetings", "me/onlineMeetings/MEETING-1/transcripts"]
    assert not any("getAllTranscripts" in path for path in paths)
    assert graph[1][1]["$filter"] == f"JoinWebUrl eq '{JOIN}'"


def test_recent_skips_a_meeting_graph_no_longer_has(graph, monkeypatch):
    def respond(method, url, **kwargs):
        path = url.split("/v1.0/", 1)[1]
        if path.endswith("/transcripts"):
            return httpx.Response(404, json={"error": {"message": "expired"}})
        return httpx.Response(200, json={"me/calendarView": {"value": [{"subject": "Old", "onlineMeeting": {"joinUrl": JOIN}}]},
                                         "me/onlineMeetings": {"value": [{"id": "M"}]}}[path])

    monkeypatch.setattr(httpx, "request", respond)
    result = runner.invoke(app, ["teams-meeting", "recent"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["meetings"] == []


def test_recent_without_the_transcript_permission_names_the_step(graph, monkeypatch):
    from types import SimpleNamespace

    from connectonion import provider_credentials
    monkeypatch.setattr(provider_credentials, "resolve_provider_credentials",
                        lambda provider: SimpleNamespace(scopes={"Calendars.Read", "OnlineMeetings.Read"}))
    result = runner.invoke(app, ["teams-meeting", "recent"])
    assert isinstance(result.exception, api.ExperimentError)
    assert "co auth microsoft --transcripts" in str(result.exception)
    assert not graph

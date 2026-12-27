"""`co todo create --due` and `co todo today` agree on the day (#4212).

To Do stores midnight in the zone of whoever wrote the date and answers in UTC,
so a date read as it stands can be a day early. The stored values here are what
Microsoft Graph returned for a real list.
"""

import json
import os
import subprocess
import sys
from datetime import date

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()


@pytest.fixture
def graph(monkeypatch):
    """Answers by path; `asked` holds each request."""
    asked, pages = [], {}

    def respond(method, url, **kwargs):
        asked.append((method, url, kwargs))
        answer = pages[url.split("/me/todo/")[1]]
        return httpx.Response(200, json=answer[kwargs["params"]["$skip"]] if method == "GET" else answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(api, "oauth_token", lambda provider: "token")
    monkeypatch.setattr(api, "require_scopes", lambda *args: None)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    return asked, pages


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ignores an IANA name in TZ")
@pytest.mark.parametrize("name, stored, day", [
    ("Australia/Sydney", "2027-01-04T13:00:00.0000000", "2027-01-05"),
    ("America/New_York", "2027-01-05T05:00:00.0000000", "2027-01-05"),
    ("America/New_York", "2027-01-05T00:00:00.0000000", "2027-01-05"),   # written as a bare UTC date
])
def test_the_day_is_the_one_that_was_written(name, stored, day):
    # A process of its own: some Python builds for macOS cannot change zone once started.
    code = f"from connectonion.cli.commands.experiments.microsoft import due_day; print(due_day({{'dateTime': {stored!r}}}))"
    done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "TZ": name}, capture_output=True, text=True)
    assert done.stdout.strip() == day, done.stderr


def test_a_due_date_is_sent_as_midnight_in_this_computers_zone(monkeypatch, graph):
    monkeypatch.setenv("TZ", "Australia/Sydney")
    asked, pages = graph
    pages["lists/list-1/tasks"] = {"id": "task-1"}
    result = runner.invoke(app, ["todo", "create", "list-1", "Pay rent", "--due", "2027-01-05", "--yes"])
    assert result.exit_code == 0, result.output
    assert asked[0][2]["json"] == {"title": "Pay rent", "dueDateTime": {
        "dateTime": "2027-01-05T00:00:00", "timeZone": "Australia/Sydney"}}


def test_a_due_date_that_is_not_a_date_is_refused_before_any_call(graph):
    result = runner.invoke(app, ["todo", "create", "list-1", "Pay rent", "--due", "tomorrow", "--yes"])
    assert result.exit_code == 2
    assert graph[0] == []


def test_today_reads_every_page_of_every_list_and_leaves_out_what_is_not_due(graph):
    asked, pages = graph

    def task(name, day=None):
        due = {"dueDateTime": {"dateTime": f"{day}T00:00:00.0000000", "timeZone": "UTC"}} if day else {}
        return {"id": name, "title": name, "importance": "normal", **due}

    today = date.today().isoformat()
    pages["lists"] = {0: {"value": [{"id": "home", "displayName": "Home"}], "@odata.nextLink": "more"},
                      1: {"value": [{"id": "work", "displayName": "Work"}]}}
    pages["lists/home/tasks"] = {0: {"value": [task("due today", today)], "@odata.nextLink": "more"},
                                 1: {"value": [task("some day"), task("far off", "2999-01-01")]}}
    pages["lists/work/tasks"] = {0: {"value": [task("overdue", "2020-01-01")]}}
    result = runner.invoke(app, ["todo", "today"])
    assert result.exit_code == 0, result.output
    said = json.loads(result.stdout)
    assert said["today"] == today
    assert [(t["title"], t["due"], t["list"], t["list_id"], t["task_id"]) for t in said["tasks"]] == [
        ("overdue", "2020-01-01", "Work", "work", "overdue"), ("due today", today, "Home", "home", "due today")]
    assert all(call[2]["params"]["$filter"] == "status ne 'completed'" for call in asked if call[1].endswith("/tasks"))

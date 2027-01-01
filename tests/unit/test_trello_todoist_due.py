"""#4212: no card could be read or commented on, and nothing could be given a due date."""

import json
import os
import subprocess
import sys

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.main import app

runner = CliRunner()


@pytest.fixture
def asked(monkeypatch):
    requests = []

    def respond(method, url, **kwargs):
        requests.append((method, url.split("/1/")[-1].split("/v1/")[-1], kwargs))
        return httpx.Response(200, json={"id": "1"})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "secret")
    return requests


def test_todoist_today_asks_for_my_tasks_in_every_project(asked):
    assert runner.invoke(app, ["todoist", "today"]).exit_code == 0
    method, path, sent = asked[0]
    assert (method, path) == ("GET", "tasks/filter")
    assert sent["params"] == {"query": "(today | overdue) & !assigned to: others", "limit": 200}


def test_todoist_keeps_the_day_as_it_was_given(asked):
    assert runner.invoke(app, ["todoist", "create", "Call", "--due", "2027-01-08", "--yes"]).exit_code == 0
    assert asked[0][2]["json"] == {"content": "Call", "due_date": "2027-01-08"}


def test_trello_read_brings_the_comments_and_checklists(asked):
    assert runner.invoke(app, ["trello", "read", "card/1"]).exit_code == 0
    method, path, sent = asked[0]
    assert (method, path) == ("GET", "cards/card%2F1")
    assert sent["params"]["actions"] == "commentCard" and sent["params"]["checklists"] == "all"


def test_trello_comment_goes_to_that_card(asked):
    assert runner.invoke(app, ["trello", "comment", "c1", "Sent", "--yes"]).exit_code == 0
    assert asked[0][:2] == ("POST", "cards/c1/actions/comments") and asked[0][2]["json"] == {"text": "Sent"}


def test_a_date_that_is_not_a_date_sends_nothing(asked):
    assert runner.invoke(app, ["trello", "create", "l1", "Fix", "--due", "Friday", "--yes"]).exit_code != 0
    assert asked == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ignores TZ names")
@pytest.mark.parametrize("zone,moment", [
    ("America/New_York", "2027-01-09T04:59:00Z"),
    ("Australia/Sydney", "2027-01-08T12:59:00Z"),
    ("UTC", "2027-01-08T23:59:00Z"),
])
def test_trello_due_is_the_end_of_that_day_where_the_computer_is(zone, moment):
    command = ["trello", "create", "l1", "Fix", "--description", "March", "--due", "2027-01-08"]
    code = f"from connectonion.cli.main import app; app({command!r})"
    done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "TZ": zone},
                          capture_output=True, text=True, timeout=50)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["body"] == {"idList": "l1", "name": "Fix", "desc": "March", "due": moment}

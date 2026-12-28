"""co dingtalk hands the official dws CLI one call per command (#350)."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import native
from connectonion.cli.main import app

runner = CliRunner()


@pytest.fixture
def calls(monkeypatch):
    captured = []
    monkeypatch.setattr(native.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(native.subprocess, "run",
                        lambda args, **kwargs: captured.append(args) or SimpleNamespace(returncode=0))
    return captured


def here(text):
    """A local time with this computer's offset, whichever zone the tests run in."""
    return datetime.fromisoformat(text).astimezone().isoformat()


def flags(call, words):
    """The call's flags as a dict, once its first words are what they should be."""
    assert call[1:1 + len(words)] == words
    rest = call[1 + len(words):]
    yes = rest[-1:] == ["--yes"]
    rest = rest[:-1] if yes else rest
    found = dict(zip(rest[::2], rest[1::2]))
    assert found.pop("--format") == "json"
    return found, yes


@pytest.mark.parametrize("args, words, expected", [
    (["groups", "Launch; no shell"], ["chat", "search"], {"--query": "Launch; no shell", "--limit": "20"}),
    (["bots"], ["chat", "bot", "search"], {"--page": "1"}),
    (["calendar", "--from", "2027-01-04", "--to", "2027-01-08"], ["calendar", "event", "list"],
     {"--start": here("2027-01-04T00:00:00"), "--end": here("2027-01-08T23:59:59"), "--limit": "20"}),
    (["calendar", "--from", "2027-01-04 09:00"], ["calendar", "event", "list"],
     {"--start": here("2027-01-04T09:00:00"), "--end": here("2027-01-04T23:59:59"), "--limit": "20"}),
    (["todos"], ["todo", "task", "list"], {"--status": "false", "--page": "1", "--role-types": "executor"}),
    (["todos", "--done", "--profile", "work"], ["todo", "task", "list"],
     {"--status": "true", "--page": "1", "--role-types": "executor", "--profile": "work"}),
    (["docs", "plan"], ["drive", "search"], {"--query": "plan", "--limit": "10"}),
    (["doc", "D1"], ["doc", "read"], {"--node": "D1"}),
    (["meetings", "--search", "weekly", "--from", "2027-01-04"], ["minutes", "list", "all"],
     {"--query": "weekly", "--start": here("2027-01-04T00:00:00"), "--limit": "20"}),
    (["meeting", "M1"], ["minutes", "get", "summary"], {"--id": "M1"}),
    (["meeting", "M1", "--transcript", "--cursor", "c"], ["minutes", "get", "transcription"],
     {"--id": "M1", "--cursor": "c"}),
])
def test_a_read_is_one_call(args, words, expected, calls):
    result = runner.invoke(app, ["dingtalk", *args])
    assert result.exit_code == 0, result.output
    assert flags(calls[0], words) == (expected, False) and len(calls) == 1


def test_a_time_zone_that_was_given_is_kept(calls):
    args = ["event-create", "x", "--start", "2027-01-05T14:00+08:00", "--end", "2027-01-05T15:00+08:00", "--yes"]
    assert runner.invoke(app, ["dingtalk", *args]).exit_code == 0
    found, _ = flags(calls[0], ["calendar", "event", "create"])
    assert datetime.fromisoformat(found["--start"]) == datetime.fromisoformat("2027-01-05T14:00+08:00")


def test_calendar_alone_is_today(calls):
    runner.invoke(app, ["dingtalk", "calendar"])
    found, _ = flags(calls[0], ["calendar", "event", "list"])
    start, end = (datetime.fromisoformat(found[k]) for k in ("--start", "--end"))
    assert start.date() == end.date() and (start.hour, end.hour) == (0, 23)


@pytest.mark.parametrize("args, words, expected", [
    (["event-create", "Review", "--start", "2027-01-05 14:00", "--end", "2027-01-05 15:00", "--invite", "u1",
      "--invite", "u2", "--input-file", "-"], ["calendar", "event", "create"],
     {"--title": "Review", "--start": here("2027-01-05T14:00:00"), "--end": here("2027-01-05T15:00:00"),
      "--attendees": "u1,u2", "--desc": "details"}),
    (["todo-create", "Send it", "--assign", "u1", "--due", "2027-01-05"], ["todo", "task", "create"],
     {"--title": "Send it", "--executors": "u1", "--due": here("2027-01-05T23:59:59")}),
    (["todo-done", "T1"], ["todo", "task", "done"], {"--task-id": "T1", "--status": "true"}),
    (["todo-done", "T1", "--reopen"], ["todo", "task", "done"], {"--task-id": "T1", "--status": "false"}),
    (["send", "# Done\nAll of it", "--robot", "R", "--group", "G"], ["chat", "message", "send-by-bot"],
     {"--robot-code": "R", "--group": "G", "--title": "Done", "--text": "# Done\nAll of it"}),
    (["send", "--input-file", "-", "--robot", "R", "--user", "u1", "--user", "u2", "--title", "Hi"],
     ["chat", "message", "send-by-bot"], {"--robot-code": "R", "--users": "u1,u2", "--title": "Hi", "--text": "details"}),
])
def test_a_write_previews_and_calls_dws_only_with_yes(args, words, expected, calls):
    preview = runner.invoke(app, ["dingtalk", *args], input="details")
    assert preview.exit_code == 0, preview.output
    assert "preview" in json.loads(preview.stdout) and not calls
    assert runner.invoke(app, ["dingtalk", *args, "--yes"], input="details").exit_code == 0
    assert flags(calls[0], words) == (expected, True) and len(calls) == 1


@pytest.mark.parametrize("args", [
    ["event-create", "x", "--start", "2027-01-05", "--end", "2027-01-05 15:00"],
    ["event-create", "x", "--start", "2027-01-05 15:00", "--end", "2027-01-05 14:00"],
    ["todo-create", "x", "--assign", "u1", "--due", "Tuesday"],
    ["todo-create", "x"],
    ["send", "hi", "--robot", "R"],
    ["send", "hi", "--robot", "R", "--group", "G", "--user", "u1"],
    ["send", " ", "--robot", "R", "--group", "G"],
    ["send", "--robot", "R", "--group", "G"],
])
def test_an_unclear_write_is_refused_before_dws_is_called(args, calls):
    assert runner.invoke(app, ["dingtalk", *args, "--yes"]).exit_code == 2
    assert not calls

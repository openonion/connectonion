"""Apple Notes, Reminders, Calendar and Mail (#4086, #4087, #4089, #4090).

A fake osascript stands in for the apps: these check what reaches it, that no
write runs without --yes, and what a person reads when macOS says no.
"""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, apple
from connectonion.cli.main import app

runner = CliRunner()


@pytest.fixture
def calls(monkeypatch):
    captured = []

    def respond(command, **kwargs):
        captured.append(SimpleNamespace(script=command[4], values=json.loads(command[5]), command=command))
        return SimpleNamespace(returncode=0, stdout='{"title": "买菜"}', stderr="")

    monkeypatch.setattr(apple.shutil, "which", lambda name: "/usr/bin/osascript")
    monkeypatch.setattr(apple.subprocess, "run", respond)
    return captured


@pytest.mark.parametrize("args,name", [
    ("apple-notes check", "Notes"), ("apple-notes folders", "Notes"), ("apple-notes list", "Notes"),
    ("apple-notes search 买菜", "Notes"), ("apple-notes read x-coredata://1", "Notes"),
    ("apple-reminders check", "Reminders"), ("apple-reminders lists", "Reminders"), ("apple-reminders list --all", "Reminders"),
    ("apple-calendar check", "Calendar"), ("apple-calendar calendars", "Calendar"), ("apple-calendar events", "Calendar"),
    ("apple-mail check", "Mail"), ("apple-mail accounts", "Mail"), ("apple-mail list", "Mail"), ("apple-mail read 7", "Mail"),
])
def test_each_read_asks_its_app_and_prints_json(args, name, calls):
    result = runner.invoke(app, args.split())
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["title"] == "买菜"
    assert [call.values["app"] for call in calls] == [name]


HOSTILE = 'x"; ObjC.import("stdlib"); //'
WRITES = [
    ["apple-notes", "create", HOSTILE, "--input-file", "-"],
    ["apple-reminders", "add", HOSTILE, "--due", "2027-01-05T09:00"],
    ["apple-reminders", "complete", HOSTILE],
    ["apple-calendar", "add", HOSTILE, "--calendar", "Home", "--start", "2027-01-05T09:00", "--end", "2027-01-05T10:00"],
    ["apple-mail", "draft", "--to", "alice@example.com", "--subject", HOSTILE, "--input-file", "-"],
]


@pytest.mark.parametrize("args", WRITES, ids=lambda args: " ".join(args[:2]))
def test_every_write_previews_first_and_never_becomes_script(args, calls):
    preview = runner.invoke(app, args, input="hello")
    assert preview.exit_code == 0, preview.output
    assert "preview" in json.loads(preview.stdout) and not calls
    assert runner.invoke(app, args + ["--yes"], input="hello").exit_code == 0
    assert HOSTILE in calls[0].values.values() and HOSTILE not in calls[0].script


def test_times_carry_an_offset_and_the_default_range_is_a_week(calls):
    runner.invoke(app, ["apple-calendar", "events", "--from", "2027-01-04"])
    assert calls[0].values["from"].startswith("2027-01-04T00:00:00") and calls[0].values["to"].startswith("2027-01-11T00:00:00")
    assert calls[0].values["from"][19] in "+-"


def test_a_range_that_ends_before_it_starts_is_refused(calls):
    assert runner.invoke(app, ["apple-calendar", "events", "--from", "2027-01-04", "--to", "2027-01-04"]).exit_code == 2
    assert not calls


def test_missing_permission_names_the_setting(calls, monkeypatch):
    denied = SimpleNamespace(returncode=1, stdout="", stderr="Error: Not authorized to send Apple events to Notes. (-1743)")
    monkeypatch.setattr(apple.subprocess, "run", lambda *a, **k: denied)
    failure = runner.invoke(app, ["apple-notes", "check"]).exception
    assert isinstance(failure, api.ExperimentError)
    assert "Privacy & Security > Automation" in str(failure)


def test_an_unanswered_dialog_is_explained(calls, monkeypatch):
    def hang(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 120)

    monkeypatch.setattr(apple.subprocess, "run", hang)
    assert "dialog" in str(runner.invoke(app, ["apple-mail", "check"]).exception)


def test_other_systems_get_one_line(calls, monkeypatch):
    monkeypatch.setattr(apple.shutil, "which", lambda name: None)
    failure = runner.invoke(app, ["apple-notes", "list"]).exception
    assert isinstance(failure, api.ExperimentError) and "only on macOS" in str(failure)


def test_mail_has_no_way_to_send():
    assert {command.name for command in apple.mail_app.registered_commands} == {"check", "accounts", "list", "read", "draft"}
    assert ".send(" not in open(apple.__file__, encoding="utf-8").read()

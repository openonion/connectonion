"""`co desk` (#4397), offline: when somebody counts as gone and as back. The clock and the keyboard are invented."""

import json
import plistlib
import subprocess
import sys
from datetime import datetime as real_datetime
from datetime import timedelta
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, desk
from connectonion.cli.main import app

runner = CliRunner()
START = real_datetime(2026, 12, 25, 18, 0)


class Desk:
    """Seconds pass only when the command sleeps. inputs are the seconds at which a key was pressed."""

    def __init__(self):
        self.now, self.inputs, self.locked, self.started = 0, [0], [], []

    def look(self):
        last = max(second for second in self.inputs if second <= self.now)
        return self.now - last, any(begin <= self.now < end for begin, end in self.locked)

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def at(monkeypatch):
    at = Desk()
    monkeypatch.setattr(desk, "_look", at.look)
    monkeypatch.setattr(desk, "time", SimpleNamespace(monotonic=lambda: at.now, sleep=at.sleep))
    monkeypatch.setattr(desk, "datetime", SimpleNamespace(now=lambda: START + timedelta(seconds=at.now)))
    monkeypatch.setattr(desk.subprocess, "Popen", lambda command, **_: at.started.append(command))
    return at


def watch(*args):
    result = runner.invoke(app, ["desk", "watch", "--hours", "0.5", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]


def test_a_quiet_keyboard_counts_as_gone_since_the_last_key(at):
    at.inputs = [0, 60]
    [away] = watch("--away", "5")
    assert away == {"event": "away", "time": "2026-12-25T18:06:00", "since": "2026-12-25T18:01:00", "locked": False}


def test_a_quiet_minute_is_no_leaving(at):
    at.inputs = list(range(0, 1800, 240))
    assert watch("--away", "5") == []


def test_a_locked_screen_counts_at_once_and_unlocking_is_being_back(at):
    at.inputs = [0, 100, 700, *range(701, 1800, 60)]
    at.locked = [(100, 700)]
    away, back = watch("--away", "5")
    assert (away["event"], away["time"], away["locked"]) == ("away", "2026-12-25T18:01:40", True)
    assert (back["event"], back["time"], back["away_minutes"]) == ("back", "2026-12-25T18:11:40", 10.0)


def test_typing_the_password_on_a_locked_screen_is_not_yet_back(at):
    at.inputs = [0, *range(100, 1800, 5)]
    at.locked = [(100, 1800)]
    assert [one["event"] for one in watch()] == ["away"]


def test_one_bump_against_the_desk_is_not_somebody_who_is_back(at):
    at.inputs = [0, 600]
    assert [one["event"] for one in watch("--away", "5")] == ["away"]


def test_keys_in_two_looks_are_somebody_who_is_back(at):
    at.inputs = [0, *range(600, 1800, 3)]
    away, back = watch("--away", "5")
    assert (back["event"], back["time"], back["away_minutes"]) == ("back", "2026-12-25T18:10:05", 10.1)


def test_three_breaks_are_three_lines_each_way(at):
    breaks = [(300, 700), (900, 1250), (1400, 1720)]
    at.inputs = [second for second in range(0, 1800, 4) if not any(begin < second < end for begin, end in breaks)]
    assert [one["event"] for one in watch("--away", "5")] == ["away", "back"] * 3


def test_each_command_is_started_once_and_nobody_waits_for_it(at):
    at.inputs = [0, *range(600, 1800, 3)]
    watch("--away", "5", "--on-away", "co gone", "--on-back", "co ai 'What got done?'")
    assert at.started == ["co gone", "co ai 'What got done?'"]


def test_status_says_the_seconds_and_the_lock_and_nothing_else(at):
    at.now = 42
    result = runner.invoke(app, ["desk", "status"])
    assert json.loads(result.stdout) == {"idle_seconds": 42, "locked": False}


def test_nothing_is_written_to_disk(at, monkeypatch):
    def refuse(path, *_, **__):
        raise AssertionError(f"wrote {path}")

    at.inputs = [0, *range(600, 1800, 3)]
    monkeypatch.setattr("builtins.open", refuse)
    monkeypatch.setattr("pathlib.Path.write_text", refuse)
    result = runner.invoke(desk.desk_app, ["watch", "--hours", "0.5"])
    assert result.exit_code == 0 and result.stdout.count('"event"') == 2


def said(monkeypatch, **answers):
    """What gdbus, xprintidle and loginctl answer. A program that is not named here is not installed."""
    monkeypatch.setattr(desk.shutil, "which", lambda name: name if name in answers else None)
    monkeypatch.setattr(desk.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(
        command, 1 if answers[command[0]] is None else 0, answers[command[0]] or "", ""))


def test_gnome_is_asked_first_and_the_lock_comes_from_logind(monkeypatch):
    said(monkeypatch, gdbus="(uint64 8947,)\n", xprintidle="5\n", loginctl="yes\n")
    assert desk._linux() == (8.947, True)


def test_another_x11_desktop_answers_through_xprintidle(monkeypatch):
    said(monkeypatch, gdbus=None, xprintidle="61000\n", loginctl="no\n")
    assert desk._linux() == (61.0, False)


def test_a_desktop_that_does_not_say_is_an_error_and_not_an_empty_chair(monkeypatch):
    said(monkeypatch, gdbus=None, loginctl="no\n")
    with pytest.raises(api.ExperimentError, match="apt install xprintidle"):
        desk._linux()


@pytest.mark.parametrize("user,locked", [({"CGSSessionScreenIsLocked": True}, True), ({"kCGSSessionOnConsoleKey": True}, False)])
def test_the_lock_of_a_mac_is_read_from_its_console_user(monkeypatch, user, locked):
    import ctypes

    graphics = SimpleNamespace(CGEventSourceSecondsSinceLastEventType=type("Call", (), {"__call__": lambda *_: 12.5})())
    monkeypatch.setattr(ctypes, "CDLL", lambda _: graphics)
    monkeypatch.setattr(desk.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=plistlib.dumps({"IOConsoleUsers": [user]})))
    assert desk._mac() == (12.5, locked)


@pytest.mark.skipif(sys.platform not in ("darwin", "win32"), reason="asks the real macOS or Windows")
def test_the_real_system_answers():
    idle, locked = desk._look()
    assert idle >= 0 and isinstance(locked, bool)

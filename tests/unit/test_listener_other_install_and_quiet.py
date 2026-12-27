"""`check` tells the truth about a listener it cannot restart or that has gone quiet.

#3897: a listener started from another venv compared its version against that
venv, never saw the upgrade, and never restarted, while `check` promised it
would within a minute. #2681: a listener stayed "connected" for 17 hours and
delivered nothing, and `check` gave a plain tick.
"""

import json
import os
import sys
import time

import pytest

from connectonion.cli.commands import listen_commands as lc
from connectonion.inbox.store import Inbox


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CO_INBOX_HOME", str(tmp_path / "inbox"))


def _record(inbox, **fields):
    inbox.listener_file.parent.mkdir(parents=True, exist_ok=True)
    inbox.listener_file.write_text(json.dumps({"pid": 4242, **fields}))


def test_a_listener_records_the_environment_it_imports_co_from():
    inbox = Inbox("whatsapp")
    inbox.root.mkdir(parents=True, exist_ok=True)
    inbox.record_listener("1.9.9a5")
    assert json.loads(inbox.listener_file.read_text())["prefix"] == sys.prefix


def test_check_does_not_promise_a_restart_for_a_listener_from_another_install():
    inbox = Inbox("whatsapp")
    _record(inbox, version="1.9.9a1", prefix="/home/me/.co/wa-venv")
    line = lc.version_line("whatsapp", inbox, 4242, installed="1.9.9a5")
    assert "restarts itself" not in line
    assert "another install" in line and "/home/me/.co/wa-venv" in line
    assert "co whatsapp listen --restart" in line


def test_check_does_not_promise_a_restart_when_the_listener_did_not_say_where_it_runs():
    inbox = Inbox("whatsapp")
    _record(inbox, version="1.9.9a1")
    line = lc.version_line("whatsapp", inbox, 4242, installed="1.9.9a5")
    assert "restarts itself" not in line and "co whatsapp listen --restart" in line


def test_check_still_promises_the_restart_for_a_listener_from_this_install():
    inbox = Inbox("whatsapp")
    _record(inbox, version="1.9.9a1", prefix=sys.prefix)
    line = lc.version_line("whatsapp", inbox, 4242, installed="1.9.9a5")
    assert "restarts itself within a minute" in line


def _started(inbox, hours_ago, now):
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - hours_ago * 3600))
    _record(inbox, version="1.9.9a5", started_at=started)


def test_check_warns_when_a_long_running_listener_has_delivered_nothing():
    inbox = Inbox("whatsapp")
    now = time.time()
    _started(inbox, hours_ago=40, now=now)
    inbox.received.write_text('{"id": "m1"}\n')
    os.utime(inbox.received, (now - 17 * 3600, now - 17 * 3600))
    line = lc.quiet_line("whatsapp", inbox, 4242, now=now)
    assert "17 hours" in line and "co whatsapp listen --restart" in line


def test_check_stays_quiet_about_a_listener_that_delivered_recently_or_just_started():
    inbox = Inbox("whatsapp")
    now = time.time()
    _started(inbox, hours_ago=40, now=now)
    inbox.received.write_text('{"id": "m1"}\n')
    os.utime(inbox.received, (now - 3600, now - 3600))
    assert lc.quiet_line("whatsapp", inbox, 4242, now=now) == ""
    _started(inbox, hours_ago=2, now=now)
    inbox.received.unlink()
    assert lc.quiet_line("whatsapp", inbox, 4242, now=now) == ""


def test_check_counts_from_the_start_when_nothing_has_ever_arrived():
    inbox = Inbox("whatsapp")
    now = time.time()
    _started(inbox, hours_ago=20, now=now)
    assert "20 hours" in lc.quiet_line("whatsapp", inbox, 4242, now=now)

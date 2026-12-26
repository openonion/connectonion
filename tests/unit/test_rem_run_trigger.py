"""A run record says what started it (#3412)."""
import ast
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import connectonion.rem as rem
from connectonion.network.host.server import _make_ws_exec
from connectonion.rem import service, sessions, trigger
from connectonion.useful_tools.bash import bash

ASK = f"{sys.executable} -c 'import os; print(os.environ.get(\"CO_REMOTE_CALLER\"), os.environ.get(\"CO_AGENT\"))'"


@pytest.fixture(autouse=True)
def typed(monkeypatch):
    """A person's own shell, whatever shell runs this test."""
    for name in ("CODEX_THREAD_ID", "CLAUDECODE", "CO_AGENT", "CO_REMOTE_CALLER", "CO_REM_TURN_ID", trigger.HANDED_DOWN):
        monkeypatch.delenv(name, raising=False)
    trigger._slot.cache_clear()

    def command(*words):
        monkeypatch.setattr(sys, "argv", ["/usr/local/bin/co", *words])
    command("rem", "--root", "/private/notes", "investigate", "people/ann.md")
    return command


def test_a_typed_command(tmp_path):
    assert trigger.run_trigger(tmp_path) == {"kind": "cli", "via": "co rem investigate people/ann.md", "by": "owner"}


def test_the_night_schedule_names_its_slot(tmp_path, typed, monkeypatch):
    from datetime import datetime, timezone
    slot = datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(service, "_scheduled_slot", lambda root: slot)
    typed("rem", "sync", "--scheduled")
    found = trigger.run_trigger(tmp_path)
    assert (found["kind"], found["slot"]) == ("schedule", slot.isoformat())
    # The round is served, or runs past the next slot: it still belongs to the one it was started for.
    monkeypatch.setattr(service, "_scheduled_slot", lambda root: None)
    assert trigger.run_trigger(tmp_path)["slot"] == slot.isoformat()


@pytest.mark.parametrize("name,value,by", [("CODEX_THREAD_ID", "t1", "codex"), ("CLAUDECODE", "1", "claude-code"),
                                          ("CO_AGENT", "helper", "helper")])
def test_an_agents_shell(tmp_path, monkeypatch, name, value, by):
    monkeypatch.setenv(name, value)
    assert trigger.run_trigger(tmp_path)["kind"] == "agent" and trigger.run_trigger(tmp_path)["by"] == by


def test_the_readers_button_reaches_the_command_it_starts(tmp_path, monkeypatch):
    """The worker is a separate process, whose own command line looks typed."""
    from connectonion.rem import page_runs
    page = tmp_path / "people" / "ann.md"
    page.parent.mkdir()
    page.write_text("# Ann\n")
    started = {}
    monkeypatch.setattr(page_runs.subprocess, "Popen",
                        lambda command, **options: started.update(options["env"]) or SimpleNamespace(pid=1))
    monkeypatch.setattr(page_runs, "status", lambda root, record: {})
    asked = {"kind": "reader", "via": "POST /rem/investigate", "by": "owner"}
    token = trigger.CURRENT.set(asked)
    try:
        page_runs.start(tmp_path, "people/ann.md")
    finally:
        trigger.CURRENT.reset(token)
    monkeypatch.setenv(trigger.HANDED_DOWN, started[trigger.HANDED_DOWN])
    assert trigger.run_trigger(tmp_path) == asked


def test_a_remote_callers_address_reaches_the_command(tmp_path, monkeypatch):
    agent = SimpleNamespace(tools=SimpleNamespace(get=lambda name: bash))
    monkeypatch.setattr(sys.modules[_make_ws_exec.__module__], "current_trust_level", lambda trust, address: "admin")
    from connectonion.useful_plugins.tool_approval.approval import is_tool_permitted
    monkeypatch.setattr(sys.modules[is_tool_permitted.__module__], "is_tool_permitted", lambda *a: (True, ""))
    execute = _make_ws_exec(lambda: agent, {"bash": {"allowed": True}}, None)
    reply = execute("bash", {"command": ASK}, "0xabc")
    assert reply["result"].split() == ["0xabc", "None"], reply
    # The next command on this machine is not the remote caller's.
    assert bash(ASK).split() == ["None", "None"]
    monkeypatch.setenv("CO_REMOTE_CALLER", "0xabc")
    assert trigger.run_trigger(tmp_path) == {"kind": "host-remote", "via": "co rem investigate people/ann.md", "by": "0xabc"}


def test_a_co_agents_shell_carries_its_name():
    assert bash(ASK, agent=SimpleNamespace(name="helper")).split() == ["None", "helper"]


def test_a_saved_record_has_it(tmp_path):
    settings = {"runner": "codex", "model": "m", "speed": "standard", "effort": "low"}
    _, path = sessions._summary_run(tmp_path, settings)
    assert json.loads(path.read_text())["trigger"]["kind"] == "cli"


def test_every_place_that_writes_a_run_record_says_what_started_it():
    folder = Path(rem.__file__).parent
    missing, found = [], 0
    for path in [*folder.glob("*.py"), folder.parent / "cli" / "commands" / "rem_commands.py"]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Dict):
                continue
            keys = {key.value for key in node.keys if isinstance(key, ast.Constant)}
            # worker.json's claim on the slot is not a run record: it has no other field.
            if {"phase", "started_at", "outcome"} < keys:
                found += 1
                if "trigger" not in keys:
                    missing.append(f"{path.name}:{node.lineno}")
    assert found >= 9 and not missing

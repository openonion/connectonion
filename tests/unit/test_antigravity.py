"""Antigravity (agy) as Claude Code is: a delegated harness, a Host model and a REM runner."""

import json
from pathlib import Path

import pytest

import connectonion.useful_tools.antigravity as agy
from connectonion.cli.co_ai import harness as harness_mod


class _Process:
    """A stand-in agy process: answers, or never finishes until killed."""
    pid = 0

    def __init__(self, stdout="", stderr="", returncode=0, hang=False):
        self.out, self.err, self.returncode, self.hang, self.killed = stdout, stderr, returncode, hang, False

    def communicate(self, timeout=None):
        if self.hang and not self.killed:
            raise agy.subprocess.TimeoutExpired("agy", timeout)
        return self.out, self.err

    def kill(self):
        self.killed = True


def _popen(monkeypatch, process, seen=None):
    def start(cmd, **kwargs):
        if seen is not None:
            seen["cmd"] = cmd
        return process
    monkeypatch.setattr(agy.subprocess, "Popen", start)
    monkeypatch.setattr(agy.os, "killpg", lambda pid, sig: process.kill())


def test_an_empty_answer_with_exit_0_is_an_error_not_an_empty_success(monkeypatch):
    _popen(monkeypatch, _Process(stdout=""))
    answer = json.loads(agy._run_antigravity("hi", "."))
    assert answer["status"] == "ERROR" and "printed no answer" in answer["error"]


def test_stop_kills_the_turn_and_says_so(monkeypatch):
    process = _Process(hang=True)
    _popen(monkeypatch, process)
    answer = json.loads(agy._run_antigravity("hi", ".", cancelled=lambda: True))
    assert process.killed and answer["status"] == "CANCELED"
    assert agy.envelope(json.dumps(answer))["status"] == "cancelled"


def test_our_deadline_stands_behind_agys_own(monkeypatch):
    process = _Process(hang=True)
    _popen(monkeypatch, process)
    monkeypatch.setattr(agy, "GRACE_S", 0)
    answer = json.loads(agy._run_antigravity("hi", ".", timeout=0))
    assert process.killed and answer["finished_reason"] == "print_timeout"
    assert agy.envelope(json.dumps(answer))["status"] == "timeout"


def test_envelope_is_the_shape_the_host_and_work_room_read():
    raw = {"conversation_id": "c1", "status": "SUCCESS", "response": "done", "usage": {"input_tokens": 3}}
    assert agy.envelope(json.dumps(raw)) == {"provider": "antigravity", "status": "completed", "session_id": "c1",
                                 "result": "done", "error": None, "usage": {"input_tokens": 3}}


@pytest.mark.parametrize("mode,expected", [("default", "auto"), ("plan", "plan"),
                                           ("acceptEdits", "accept-edits"), ("bypassPermissions", "auto")])
def test_permission_mode_speaks_claude_codes_words_to_agy(monkeypatch, mode, expected):
    seen = {}
    _popen(monkeypatch, _Process(stdout=json.dumps({"status": "SUCCESS", "response": "ok"})), seen)
    assert harness_mod.validate_permission("antigravity", mode) is None
    harness_mod.run("antigravity", "do it", "", permission_mode=mode)
    assert seen["cmd"][seen["cmd"].index("--mode") + 1] == expected


def test_a_claude_only_permission_mode_is_refused_for_antigravity():
    assert "plan, acceptEdits or bypassPermissions" in harness_mod.validate_permission("antigravity", "manual")


def test_the_plugin_runs_read_only_turns_in_plan_mode(monkeypatch, tmp_path):
    from connectonion.plugins import AntigravityPlugin, PermissionMode
    seen = {}
    _popen(monkeypatch, _Process(stdout=json.dumps({"conversation_id": "c", "status": "SUCCESS",
                                                    "response": "ok"})), seen)
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    agent = SimpleNamespace(io=SimpleNamespace(log=MagicMock()), current_session={"_active_tool_call_id": "call-1"})
    plugin = AntigravityPlugin(permission_mode=PermissionMode.READ_ONLY, workspace=tmp_path)
    answer = json.loads(str(plugin.antigravity("look", cwd=str(tmp_path), agent=agent)))
    assert answer["result"] == "ok" and answer["session_id"] == "c"
    assert seen["cmd"][seen["cmd"].index("--mode") + 1] == "plan"


def test_host_model_antigravity_is_a_native_host(tmp_path):
    from connectonion.cli.co_ai.native_host import NATIVE_MODELS, NativeAntigravityHostAgent, native_provider
    assert NATIVE_MODELS["antigravity"] is NativeAntigravityHostAgent
    assert native_provider("antigravity/gemini-4-hydrogen-medium") == ("antigravity", "gemini-4-hydrogen-medium")
    host = NativeAntigravityHostAgent(tmp_path, co_dir=tmp_path / ".co", model="")
    assert host._answer_text({"status": "completed", "result": "hi"}) == "hi"
    assert host._answer_text({"status": "failed", "result": "hi", "error": "x"}) is None
    reply = host._failure_reply("Error: authentication required")
    assert "agy login" in reply


def test_rem_runner_antigravity_runs_through_co_ai_like_claude_code(monkeypatch):
    from connectonion.rem import config as rem_config, funding, models, runner, service
    assert "antigravity" in rem_config.RUNNERS and "antigravity" in models.RUNNER_ORDER
    config = {"runner": "antigravity", "model": "default", "limits": {"timeout_seconds": 600}}
    flags = runner.harness_flags(config, "init")
    assert flags[:4] == ["--harness", "antigravity", "--permission-mode", "bypassPermissions"]
    assert "--model" not in flags
    assert "acceptEdits" in runner.harness_flags(config, "abstract")
    assert funding.for_runner(config)["pays"] == "your Antigravity plan"
    assert "antigravity" in service.MODEL_ROUTE and "antigravity" in runner.PLAN
    monkeypatch.setattr(agy, "installed", lambda: False)
    assert runner.ready(config) == ("Antigravity is not installed", runner.INSTALL["antigravity"])


def test_switching_to_antigravity_drops_another_runners_model_names():
    from connectonion.rem import models
    assert models._follows("antigravity", "gpt-6-luna", "level1") == "default"
    assert models._follows("antigravity", "gemini-4-hydrogen-low", "level1") == "gemini-4-hydrogen-low"


def test_rem_falls_back_to_antigravity_when_only_agy_is_installed(monkeypatch):
    from connectonion.rem import config as rem_config, runner
    monkeypatch.setattr(rem_config, "schedule_runner", lambda: "codex-exec")
    monkeypatch.setattr(runner, "ready", lambda c: ("", "") if c["runner"] == "antigravity" else ("missing", "fix"))
    chosen = rem_config.first_runner(rem_config.default_config())
    assert chosen["runner"] == "antigravity" and set(chosen["models"].values()) == {"default"}


def test_ctrl_c_ends_agy_too_since_it_runs_in_its_own_session(monkeypatch):
    process = _Process(hang=True)
    _popen(monkeypatch, process)

    def interrupt(timeout=None):
        raise KeyboardInterrupt
    process.communicate = interrupt
    with pytest.raises(KeyboardInterrupt):
        agy._run_antigravity("hi", ".", timeout=60)
    assert process.killed


def test_our_deadline_lands_before_co_rem_kills_co_ai():
    from connectonion.rem.runner import ADAPTER_CLEANUP_S

    # co rem's kill of `co ai` cannot reach agy's session; ours has to come first,
    # with room for co ai's own start-up and the kill itself.
    assert agy.GRACE_S + 10 <= ADAPTER_CLEANUP_S


def test_an_empty_agy_cmd_means_the_default_binary(monkeypatch):
    monkeypatch.setenv("AGY_CMD", "")
    assert agy._base_command() == ["agy"]


def test_a_failed_status_with_no_error_text_names_the_status(monkeypatch):
    monkeypatch.setattr("connectonion.useful_tools.antigravity._run_antigravity",
                        lambda **_: json.dumps({"conversation_id": "c1", "status": "ERROR"}))
    answer = harness_mod.run("antigravity", "hi", "", cwd=".")
    assert answer["outcome"] == "error"
    assert answer["error"] == "antigravity ended with ERROR"

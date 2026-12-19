"""Antigravity (agy) as Claude Code is: a delegated harness, a Host model and a REM runner."""

import json
import threading
from pathlib import Path

import pytest

import connectonion.useful_tools.antigravity as agy
from connectonion.cli.co_ai import harness as harness_mod


class _Stream:
    """One pipe of the fake agy: its lines, then (if hanging) nothing until the process is killed."""

    def __init__(self, text, process):
        self.lines, self.process = text.splitlines(keepends=True), process

    def __iter__(self):
        yield from self.lines
        if self.process.hang:
            self.process.gone.wait(10)


class _Process:
    """A stand-in agy process: answers, or never finishes until killed."""
    pid = 0

    def __init__(self, stdout="", stderr="", returncode=0, hang=False):
        self.out, self.err, self.returncode, self.hang, self.killed = stdout, stderr, returncode, hang, False
        self.gone = threading.Event()
        self.stdout, self.stderr = _Stream(stdout, self), _Stream(stderr, self)

    def communicate(self, timeout=None):
        if self.hang and not self.killed:
            raise agy.subprocess.TimeoutExpired("agy", timeout)
        return self.out, self.err

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.killed = True
        self.gone.set()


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
    _popen(monkeypatch, _Process(stdout=_lines({"event": "init", "conversation_id": "c", "init": {}},
                                               {"event": "result", "result": {"status": "SUCCESS", "response": "ok"}})),
           seen)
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
    config = {"runner": "antigravity", "model": "default", "effort": "medium", "limits": {"timeout_seconds": 600}}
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


def _lines(*events):
    return "".join(json.dumps(event) + "\n" for event in events)


def _tool_step(index, state, name="run_command", **info):
    return {"event": "step_update", "step_update": {
        "conversation_id": "c1", "step_index": index, "state": state, "step_type": "tool", "tool_name": name,
        "tool_info": {"name": name, "parameters": {"command": "pytest -q"}, **info}}}


STREAM = _lines(
    {"event": "init", "conversation_id": "c1", "init": {"cwd": ".", "tools": [], "permission_mode": "auto"}},
    {"event": "step_update", "step_update": {"conversation_id": "c1", "step_index": 0, "state": "DONE",
                                             "step_type": "agent_response", "text_delta": "Running tests"}},
    _tool_step(1, "ACTIVE"),
    _tool_step(1, "DONE", output="3 passed"),
    _tool_step(2, "ACTIVE", name="write_to_file"),
    _tool_step(2, "DONE", name="write_to_file", error="permission denied"),
    {"event": "result", "result": {"status": "SUCCESS", "response": "Tests pass.", "num_turns": 2,
                                   "usage": {"input_tokens": 10, "output_tokens": 4}}})


def test_effort_reaches_agy_and_a_codex_only_level_is_refused(monkeypatch):
    seen = {}
    _popen(monkeypatch, _Process(stdout=json.dumps({"status": "SUCCESS", "response": "ok"})), seen)
    harness_mod.run("antigravity", "do it", "", effort="high")
    assert seen["cmd"][seen["cmd"].index("--effort") + 1] == "high"
    assert harness_mod.validate_effort("antigravity", "max") is None
    assert "low, medium, high, xhigh or max" in harness_mod.validate_effort("antigravity", "minimal")
    assert "codex or antigravity" in harness_mod.validate_effort("claude-code", "high")
    refused = json.loads(agy._run_antigravity("hi", ".", effort="minimal"))
    assert refused["status"] == "ERROR" and "effort" in refused["error"]


def test_without_effort_agy_keeps_the_models_own(monkeypatch):
    seen = {}
    _popen(monkeypatch, _Process(stdout=json.dumps({"status": "SUCCESS", "response": "ok"})), seen)
    harness_mod.run("antigravity", "do it", "")
    assert "--effort" not in seen["cmd"] and seen["cmd"][seen["cmd"].index("--output-format") + 1] == "json"


def test_each_tool_step_is_seen_while_agy_runs_and_the_result_line_is_the_answer(monkeypatch):
    seen, steps = {}, []
    _popen(monkeypatch, _Process(stdout=STREAM), seen)
    answer = harness_mod.run("antigravity", "run the tests", "", on_activity=steps.append)
    assert seen["cmd"][seen["cmd"].index("--output-format") + 1] == "stream-json"
    assert [(s["activityId"], s["kind"], s["status"]) for s in steps] == [
        ("agy:c1:1", "command", "running"), ("agy:c1:1", "command", "completed"),
        ("agy:c1:2", "file_change", "running"), ("agy:c1:2", "file_change", "failed")]
    # The OIP step names the phase, never the command line itself.
    assert all("pytest" not in s["title"] + s["summary"] for s in steps)
    assert answer["result"] == "Tests pass." and answer["outcome"] == "natural"
    assert answer["session_id"] == "c1" and answer["usage"]["input_tokens"] == 10


def test_a_stream_with_no_result_line_is_an_error_with_what_agy_said(monkeypatch):
    _popen(monkeypatch, _Process(stdout=_lines(_tool_step(1, "ACTIVE")), stderr="quota exceeded\n"))
    answer = json.loads(agy._run_antigravity("hi", ".", on_activity=lambda step: None))
    assert answer["status"] == "ERROR" and "quota exceeded" in answer["error"]


def test_stop_ends_a_streaming_turn_too(monkeypatch):
    process = _Process(stdout=_lines(_tool_step(1, "ACTIVE")), hang=True)
    _popen(monkeypatch, process)
    steps = []
    answer = json.loads(agy._run_antigravity("hi", ".", cancelled=lambda: bool(steps), on_activity=steps.append))
    assert process.killed and answer["status"] == "CANCELED" and steps[0]["status"] == "running"


def test_the_work_room_shows_agys_steps_live(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from connectonion.plugins import AntigravityPlugin
    _popen(monkeypatch, _Process(stdout=STREAM))
    agent = SimpleNamespace(io=SimpleNamespace(log=MagicMock()), current_session={"_active_tool_call_id": "call-1"})
    answer = json.loads(str(AntigravityPlugin(workspace=tmp_path).antigravity("go", cwd=str(tmp_path), agent=agent)))
    assert answer["status"] == "completed"
    live = [call.kwargs for call in agent.io.log.call_args_list if call.args[0] == "provider_activity"]
    assert [(e["activityId"], e["sequence"], e["status"]) for e in live] == [
        ("agy:c1:1", 1, "running"), ("agy:c1:1", 1, "completed"), ("agy:c1:2", 2, "running"), ("agy:c1:2", 2, "failed")]
    assert {e["invocationId"] for e in live} == {"antigravity:call-1"}


def test_rem_starts_agy_at_the_notebooks_effort():
    from connectonion.rem import runner
    config = {"runner": "antigravity", "model": "default", "effort": "high", "speed": "standard",
              "limits": {"timeout_seconds": 600}}
    flags = runner.harness_flags(config, "maintain")
    assert flags[flags.index("--effort") + 1] == "high"
    assert runner.worker_effort({**config, "effort": "minimal"}) == "low"


def test_a_task_can_be_handed_to_antigravity_and_its_steps_are_written(monkeypatch, tmp_path):
    from connectonion.rem import tasks
    seen = {}

    def run(harness, prompt, model, **kwargs):
        seen.update(harness=harness, model=model, **kwargs)
        kwargs["on_activity"]({"kind": "command", "status": "running", "title": "Run a command", "summary": "x"})
        return {"result": "done", "outcome": "natural", "error": None, "session_id": "c9"}
    monkeypatch.setattr(harness_mod, "run", run)
    assert tasks._agent("antigravity") == "antigravity"
    folder = tmp_path / "task"
    (folder / "tmp").mkdir(parents=True)
    receipt = {"agent": "antigravity", "cwd": str(tmp_path), "log": str(folder / "log.jsonl"),
               "last_message": str(folder / "last.md"), "outcome": "Fix it", "id": "t1"}
    monkeypatch.setattr(tasks, "_prompt", lambda receipt: "Fix it")
    config = {"runner": "antigravity", "model": "gemini-4-hydrogen-high", "effort": "minimal"}
    assert tasks._delegate(receipt, folder, config, 60) == 0
    assert (seen["harness"], seen["model"], seen["effort"]) == ("antigravity", "gemini-4-hydrogen-high", "low")
    assert json.loads((folder / "events.jsonl").read_text())["title"] == "Run a command"
    assert receipt["session_id"] == "c9" and tasks.RESUME["antigravity"] == ("agy", "--conversation")


def test_ctrl_c_ends_a_streaming_agy_too(monkeypatch):
    process = _Process(stdout=_lines(_tool_step(1, "ACTIVE")), hang=True)
    _popen(monkeypatch, process)

    def interrupt(step):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        agy._run_antigravity("hi", ".", timeout=60, on_activity=interrupt)
    assert process.killed


def test_an_explicit_effort_wins_over_the_models_own_suffix(monkeypatch):
    # agy refuses gemini-4-hydrogen-high with --effort low ("conflicts").
    seen = {}
    _popen(monkeypatch, _Process(stdout=json.dumps({"status": "SUCCESS", "response": "ok"})), seen)
    harness_mod.run("antigravity", "do it", "gemini-4-hydrogen-high", effort="low")
    cmd = seen["cmd"]
    assert (cmd[cmd.index("--model") + 1], cmd[cmd.index("--effort") + 1]) == ("gemini-4-hydrogen", "low")


def test_without_effort_the_suffixed_name_goes_through_whole(monkeypatch):
    seen = {}
    _popen(monkeypatch, _Process(stdout=json.dumps({"status": "SUCCESS", "response": "ok"})), seen)
    harness_mod.run("antigravity", "do it", "gemini-4-hydrogen-high")
    assert seen["cmd"][seen["cmd"].index("--model") + 1] == "gemini-4-hydrogen-high"


def test_split_effort_only_takes_an_effort_word_off_the_end():
    assert agy.split_effort("gemini-4-hydrogen-xhigh") == ("gemini-4-hydrogen", "xhigh")
    assert agy.split_effort("gemini-4-flash-lite") == ("gemini-4-flash-lite", "")
    assert agy.split_effort("high") == ("high", "")


def test_models_lists_each_model_once_without_its_efforts(monkeypatch):
    listing = "gemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh\ngemini-4-hydrogen-medium\ngemini-4-hydrogen-low\n"
    monkeypatch.setattr(agy, "installed", lambda: True)
    monkeypatch.setattr(agy.subprocess, "run",
                        lambda *a, **k: agy.subprocess.CompletedProcess(a, 0, stdout=listing, stderr=""))
    assert agy.models() == ["gemini-4-hydrogen"]

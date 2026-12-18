"""The harness axis: which loop runs the task, and what the envelope reports."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer

# The package __init__ re-exports the `codex` function, which shadows the
# submodule of the same name — so both the dotted monkeypatch path and a plain
# `import ... as` hand back the function. sys.modules still holds the module.
import sys

import connectonion.useful_tools.codex  # noqa: F401  (registers the module)

codex_module = sys.modules["connectonion.useful_tools.codex"]

from connectonion.cli.co_ai import harness as harness_mod
from connectonion.cli.commands import ai_commands


def _skill(tmp_path, name="demo", body="# Demo\nDo the demo thing."):
    directory = tmp_path / name
    directory.mkdir()
    path = directory / "SKILL.md"
    path.write_text(body, encoding="utf-8")
    return SimpleNamespace(
        name=name, path=path, requirements=None, load_content=lambda: body
    )


@pytest.fixture
def registry(monkeypatch):
    """Install a fake skill registry the way the loader would have."""
    from connectonion.cli.co_ai.skills import loader

    entries = {}
    monkeypatch.setattr(loader, "SKILLS_REGISTRY", entries)
    monkeypatch.setattr(loader, "get_skill", entries.get)
    monkeypatch.setattr(loader, "load_skills", lambda: entries)
    return entries


def test_our_model_names_are_refused_for_a_delegated_harness():
    problem = harness_mod.validate("codex", "co/gemini-3.8-flash")
    assert "co/gemini-3.8-flash" in problem and "codex" in problem
    # The message must name a model that would work, not just say no.
    assert "gpt-5.6-luna" in problem


def test_each_delegate_is_offered_its_own_models_not_another_delegates():
    assert "opus" in harness_mod.validate("claude-code", "ollama/qwen3")
    assert "gpt-5.6-luna" not in harness_mod.validate("claude-code", "ollama/qwen3")


def test_an_explicit_model_equal_to_our_default_is_still_an_explicit_model():
    """The bug a default-comparison hides: typing our default is not silence."""
    from connectonion.core.usage import DEFAULT_MODEL

    assert harness_mod.validate("codex", DEFAULT_MODEL) is not None
    assert harness_mod.validate("codex", None) is None


def test_unknown_harness_lists_the_ones_that_exist():
    problem = harness_mod.validate("nope", None)
    for name in harness_mod.HARNESSES:
        assert name in problem


def test_our_harness_accepts_any_model():
    assert harness_mod.validate("ours", "co/gemini-3.8-flash") is None
    assert harness_mod.validate("ours", "ollama/qwen3") is None


def test_a_slash_prompt_hands_over_the_instructions_not_the_name(tmp_path, registry):
    """A delegate cannot resolve `/demo`: nothing registers .co/skills with it."""
    registry["demo"] = _skill(tmp_path)

    expanded = harness_mod.expand_skill("/demo run it twice")

    assert "Do the demo thing." in expanded          # the body travelled
    assert str(tmp_path / "demo") in expanded        # so did where it lives
    assert "run it twice" in expanded                # and the arguments
    assert expanded != "/demo run it twice"


def test_a_skill_without_arguments_carries_no_empty_argument_section(tmp_path, registry):
    registry["demo"] = _skill(tmp_path)
    assert "## Arguments" not in harness_mod.expand_skill("/demo")
    assert "## Arguments" in harness_mod.expand_skill("/demo  something ")


def test_a_plain_prompt_is_handed_over_unchanged(registry):
    assert harness_mod.expand_skill("fix the failing tests") == "fix the failing tests"


def test_a_missing_skill_names_what_is_installed(tmp_path, registry):
    registry["demo"] = _skill(tmp_path)
    with pytest.raises(ValueError) as caught:
        harness_mod.expand_skill("/absent do it")
    assert "absent" in str(caught.value) and "demo" in str(caught.value)


def test_a_delegate_that_does_not_answer_in_json_becomes_an_error_not_a_crash(monkeypatch):
    monkeypatch.setattr(
        codex_module, "_run_codex",
        lambda **kwargs: "codex: command not found",
    )
    answer = harness_mod.run("codex", "do it", "")
    assert answer["outcome"] == "error"
    assert "command not found" in answer["error"]


def test_a_nonzero_exit_is_a_failure_even_without_an_error_field(monkeypatch):
    monkeypatch.setattr(
        codex_module, "_run_codex",
        lambda **kwargs: json.dumps({"last_message": "partial", "exit_code": 3}),
    )
    answer = harness_mod.run("codex", "do it", "")
    assert answer["outcome"] == "error" and "3" in answer["error"]


def test_a_completed_delegate_run_reports_its_own_usage(monkeypatch):
    monkeypatch.setattr(
        codex_module, "_run_codex",
        lambda **kwargs: json.dumps({
            "last_message": "done", "exit_code": 0, "session_id": "t1",
            "usage": {"input_tokens": 12, "output_tokens": 3},
        }),
    )
    answer = harness_mod.run("codex", "do it", "")
    assert answer == {"result": "done", "outcome": "natural", "error": None,
                      "usage": {"input_tokens": 12, "output_tokens": 3},
                      "session_id": "t1"}


def test_claude_code_result_and_subscription_cost_survive_shared_adapter(monkeypatch):
    import importlib
    module = importlib.import_module("connectonion.useful_tools.claude_code")
    monkeypatch.setattr(module, "_run_claude_code", lambda **kw: json.dumps({
        "provider": "claude_code", "status": "completed", "result": "Updated Alice",
        "session_id": "cc-1", "exit_code": 0, "error": "",
        "usage": {"input_tokens": 12}, "total_cost_usd": 0.03}))
    answer = harness_mod.run("claude-code", "do it", "")
    assert answer["result"] == "Updated Alice"
    assert answer["usage"] == {"input_tokens": 12, "cost": 0.03}
    assert answer["outcome"] == "natural"


def test_non_object_delegate_json_is_a_reported_error(monkeypatch):
    monkeypatch.setattr(codex_module, "_run_codex", lambda **kw: "[]")
    assert harness_mod.run("codex", "do it", "")["outcome"] == "error"


def test_cli_passes_timeout_to_shared_delegate(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(harness_mod, "run", lambda *a, **kw: seen.append(kw) or {
        "result": "done", "outcome": "natural", "error": None, "usage": None})
    ai_commands.handle_ai(prompt="do it", harness="codex", json_output=True, timeout=37)
    assert seen[0]["timeout"] == 37


@pytest.mark.parametrize("speed", ["fast", "standard"])
def test_cli_speed_reaches_codex_tool(monkeypatch, speed):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    seen = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return json.dumps({"last_message": "done", "exit_code": 0})

    monkeypatch.setattr(codex_module, "_run_codex", fake)
    result = CliRunner().invoke(app, ["ai", "--harness", "codex", "--speed", speed, "--json", "do it"])
    assert result.exit_code == 0, result.output
    assert seen["speed"] == speed


@pytest.mark.parametrize("harness", ["ours", "claude-code"])
@pytest.mark.parametrize("speed", ["fast", "standard"])
def test_cli_rejects_explicit_speed_for_other_harnesses(harness, speed):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    result = CliRunner().invoke(app, ["ai", "--harness", harness, "--speed", speed, "--json", "do it"])
    assert result.exit_code == 2
    assert "--speed applies only to --harness codex" in json.loads(result.stdout)["error"]


def test_cli_effort_reaches_codex_tool_and_none_keeps_the_users_own(monkeypatch):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    seen = []

    def fake(**kwargs):
        seen.append(kwargs)
        return json.dumps({"last_message": "done", "exit_code": 0})

    monkeypatch.setattr(codex_module, "_run_codex", fake)
    assert CliRunner().invoke(app, ["ai", "--harness", "codex", "--effort", "medium", "--json", "do it"]).exit_code == 0
    assert CliRunner().invoke(app, ["ai", "--harness", "codex", "--json", "do it"]).exit_code == 0
    assert [call["effort"] for call in seen] == ["medium", ""]


@pytest.mark.parametrize("harness,effort,said", [
    ("claude-code", "medium", "--effort applies only to --harness codex"),
    ("ours", "medium", "--effort applies only to --harness codex"),
    ("codex", "ultra", "Use minimal, low, medium, high, xhigh or max"),
])
def test_cli_rejects_an_effort_it_cannot_apply(harness, effort, said):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    result = CliRunner().invoke(app, ["ai", "--harness", harness, "--effort", effort, "--json", "do it"])
    assert result.exit_code == 2
    assert said in json.loads(result.stdout)["error"]


def test_cli_rejects_unknown_speed(capsys):
    with pytest.raises(typer.Exit):
        ai_commands.handle_ai(prompt="do it", harness="codex", speed="turbo", json_output=True)
    assert "Use fast or standard" in json.loads(capsys.readouterr().out)["error"]


def test_claude_permission_reaches_native_delegate(monkeypatch):
    import importlib
    module = importlib.import_module("connectonion.useful_tools.claude_code")
    seen = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return json.dumps({"status": "completed", "result": "done", "exit_code": 0})

    monkeypatch.setattr(module, "_run_claude_code", fake)
    answer = harness_mod.run("claude-code", "do it", "", permission_mode="bypassPermissions")
    assert answer["outcome"] == "natural"
    assert seen["permission_mode"] == "bypassPermissions"


def test_cli_passes_claude_permission_mode(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(harness_mod, "run", lambda *a, **kw: seen.append(kw) or {
        "result": "done", "outcome": "natural", "error": None, "usage": None})
    ai_commands.handle_ai(prompt="do it", harness="claude-code", json_output=True,
                          permission_mode="bypassPermissions")
    assert seen[0]["permission_mode"] == "bypassPermissions"


def test_cli_flag_reaches_claude_permission_mode(monkeypatch):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    seen = []
    monkeypatch.setattr(harness_mod, "run", lambda *a, **kw: seen.append(kw) or {
        "result": "done", "outcome": "natural", "error": None, "usage": None})
    result = CliRunner().invoke(app, ["ai", "--harness", "claude-code", "--permission-mode",
                                      "bypassPermissions", "--json", "do it"])
    assert result.exit_code == 0, result.output
    assert seen[0]["permission_mode"] == "bypassPermissions"


def test_claude_permission_is_refused_for_codex():
    assert "only" in harness_mod.validate_permission("codex", "bypassPermissions")


def test_the_requested_model_reaches_the_delegate(monkeypatch):
    seen = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return json.dumps({"last_message": "ok", "exit_code": 0})

    monkeypatch.setattr(codex_module, "_run_codex", fake)
    harness_mod.run("codex", "do it", "gpt-5.6-luna", cwd="/tmp", timeout=30)
    assert seen["model"] == "gpt-5.6-luna"
    assert seen["cwd"] == "/tmp" and seen["timeout"] == 30
    # Nothing is watching a delegated one-shot; a manual approval would hang it.
    assert seen["approval"] == "auto"


def test_delegating_without_a_prompt_is_refused_before_a_process_starts(capsys):
    with pytest.raises(typer.Exit):
        ai_commands.handle_ai(harness="codex", json_output=True)
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["outcome"] == "error"
    assert "one-shot prompt" in envelope["error"]


def _trace_turn(turn, tokens):
    return [
        {"type": "user_input", "turn": turn},
        {"type": "llm_result", "usage": {
            "input_tokens": tokens, "output_tokens": 1, "cost": 0.5,
            "cached_tokens": 0, "cache_write_tokens": 0, "total_tokens": tokens + 1,
        }},
    ]


def test_the_envelope_bills_this_turn_only_not_the_resumed_history():
    """A resumed run carries the earlier turns' llm_result entries in one list."""
    agent = SimpleNamespace(current_session={
        "turn": 2, "trace": _trace_turn(1, 1000) + _trace_turn(2, 7),
    })
    usage = ai_commands._turn_usage(agent)
    assert usage["input_tokens"] == 7
    assert usage["cost"] == 0.5


def test_a_turn_that_measured_nothing_reports_nothing_rather_than_zero():
    """An all-zero usage would read as 'this run was free'."""
    agent = SimpleNamespace(current_session={"turn": 1, "trace": [
        {"type": "user_input", "turn": 1}, {"type": "tool_result"},
    ]})
    assert ai_commands._turn_usage(agent) is None
    assert ai_commands._turn_usage(None) is None


def test_a_delegate_reporting_no_usage_says_nothing_rather_than_zero(monkeypatch):
    """Codex answers `usage: {}` on a small turn; `{}` must not read as free."""
    monkeypatch.setattr(
        codex_module, "_run_codex",
        lambda **kwargs: json.dumps({"last_message": "ok", "exit_code": 0, "usage": {}}),
    )
    assert harness_mod.run("codex", "do it", "")["usage"] is None


def test_the_sandbox_level_reaches_codex(monkeypatch):
    seen = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return json.dumps({"last_message": "ok", "exit_code": 0})

    monkeypatch.setattr(codex_module, "_run_codex", fake)
    harness_mod.run("codex", "do it", "", sandbox="danger-full-access")
    assert seen["sandbox"] == "danger-full-access"


def test_sandbox_is_refused_for_a_harness_that_has_no_such_setting():
    problem = harness_mod.validate_sandbox("claude-code", "danger-full-access")
    assert "claude-code" in problem and "own permissions" in problem
    # The default is not a request, so it never trips this.
    assert harness_mod.validate_sandbox("claude-code", harness_mod.DEFAULT_SANDBOX) is None


def test_an_unknown_sandbox_lists_the_real_ones():
    problem = harness_mod.validate_sandbox("codex", "wide-open")
    for level in harness_mod.SANDBOXES:
        assert level in problem


@pytest.mark.parametrize("harness", ["codex", "claude-code"])
def test_resume_session_reaches_native_delegate(monkeypatch, harness):
    import importlib

    module = importlib.import_module("connectonion.useful_tools." + harness.replace("-", "_"))
    seen = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return json.dumps({"last_message": "done", "result": "done", "exit_code": 0})

    monkeypatch.setattr(module, "_run_codex" if harness == "codex" else "_run_claude_code", fake)
    harness_mod.run(harness, "next turn", "", session_id="abc")
    assert seen["session_id"] == "abc"


def test_cli_resume_reaches_shared_delegate(monkeypatch):
    from typer.testing import CliRunner
    from connectonion.cli.main import app

    seen = []
    monkeypatch.setattr(harness_mod, "run", lambda *a, **kw: seen.append(kw) or {
        "result": "done", "outcome": "natural", "error": None, "usage": None})
    result = CliRunner().invoke(app, ["ai", "--json", "--harness", "codex", "--resume", "abc", "prompt"])
    assert result.exit_code == 0, result.output
    assert seen[0]["session_id"] == "abc"


def test_effort_and_extra_directories_reach_each_delegate(monkeypatch):
    import importlib
    claude = importlib.import_module("connectonion.useful_tools.claude_code")
    seen = {}
    monkeypatch.setattr(codex_module, "_run_codex", lambda **kw: seen.setdefault("codex", kw) and json.dumps(
        {"last_message": "ok", "exit_code": 0}))
    monkeypatch.setattr(claude, "_run_claude_code", lambda **kw: seen.setdefault("claude", kw) and json.dumps(
        {"status": "completed", "result": "ok", "exit_code": 0}))
    harness_mod.run("codex", "do it", "", effort="high", add_dirs=("/work/out",), sandbox="danger-full-access")
    harness_mod.run("claude-code", "do it", "", add_dirs=("/work/out",), permission_mode="bypassPermissions")
    assert seen["codex"]["effort"] == "high" and seen["codex"]["writable_roots"] == ("/work/out",)
    assert seen["codex"]["sandbox"] == "danger-full-access"
    assert seen["claude"]["add_dirs"] == ("/work/out",)
    assert seen["claude"]["permission_mode"] == "bypassPermissions"


@pytest.mark.parametrize("harness,envelope", [
    ("codex", {"status": "timeout", "error": "codex app-server: turn timed out after 2s", "exit_code": -1}),
    ("claude-code", {"status": "timeout", "error": "Claude Code timed out after 2s.", "exit_code": -1}),
])
def test_a_delegate_that_ran_out_of_time_is_a_timeout_not_an_error(monkeypatch, harness, envelope):
    import importlib
    claude = importlib.import_module("connectonion.useful_tools.claude_code")
    monkeypatch.setattr(codex_module, "_run_codex", lambda **kw: json.dumps(envelope))
    monkeypatch.setattr(claude, "_run_claude_code", lambda **kw: json.dumps(envelope))
    answer = harness_mod.run(harness, "do it", "", timeout=2)
    assert answer["outcome"] == "timeout" and "timed out" in answer["error"]


# ---- antigravity (agy print mode) -------------------------------------------

import connectonion.useful_tools.antigravity as agy_module


def _fake_agy(monkeypatch, stdout="", stderr="", returncode=0):
    """Record the agy command line and answer with the given output."""
    seen = {}

    class Process:
        pid = 0

        def __init__(self, cmd, cwd=None, **kwargs):
            seen.update(cmd=cmd, cwd=cwd, stdin=kwargs.get("stdin"))
            self.returncode = returncode

        def communicate(self, timeout=None):
            return stdout, stderr

        def kill(self):
            pass

    monkeypatch.setattr(agy_module.subprocess, "Popen", Process)
    return seen


def test_antigravity_answer_becomes_the_shared_envelope(monkeypatch):
    _fake_agy(monkeypatch, stdout=json.dumps({
        "conversation_id": "conv-1", "status": "SUCCESS", "response": "done",
        "usage": {"input_tokens": 9, "output_tokens": 2}}))
    answer = harness_mod.run("antigravity", "do it", "")
    assert answer == {"result": "done", "outcome": "natural", "error": None,
                      "usage": {"input_tokens": 9, "output_tokens": 2},
                      "session_id": "conv-1"}


def test_antigravity_print_timeout_is_a_timeout_not_a_success(monkeypatch):
    _fake_agy(monkeypatch, stdout=json.dumps({
        "conversation_id": "c", "status": "ERROR", "response": "1\n2",
        "error": "print timeout after 3s with the turn still in progress; the response is partial",
        "finished_reason": "print_timeout"}))
    answer = harness_mod.run("antigravity", "do it", "")
    assert answer["outcome"] == "timeout"
    assert answer["result"] == "1\n2"


def test_antigravity_error_status_is_an_error_even_without_an_error_field(monkeypatch):
    _fake_agy(monkeypatch, stdout=json.dumps({"status": "ERROR", "response": ""}))
    assert harness_mod.run("antigravity", "do it", "")["outcome"] == "error"


def test_antigravity_command_line_runs_unattended_in_cwd(monkeypatch):
    seen = _fake_agy(monkeypatch, stdout=json.dumps({"status": "SUCCESS", "response": "ok"}))
    harness_mod.run("antigravity", "do it", "gemini-4-hydrogen-low", cwd="/tmp/work",
                    timeout=30, session_id="conv-9")
    cmd = seen["cmd"]
    assert seen["cwd"] == "/tmp/work"
    assert cmd[cmd.index("-p") + 1] == "do it"
    # Print mode has no one to ask: auto mode is what lets it run commands.
    assert cmd[cmd.index("--mode") + 1] == "auto"
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--print-timeout") + 1] == "30s"
    assert cmd[cmd.index("--model") + 1] == "gemini-4-hydrogen-low"
    assert cmd[cmd.index("--conversation") + 1] == "conv-9"
    assert "--dangerously-skip-permissions" not in cmd
    # An idle stdin pipe can hold agy's startup forever (antigravity-cli#76).
    assert seen["stdin"] == agy_module.subprocess.DEVNULL


def test_antigravity_unset_model_and_session_pass_nothing(monkeypatch):
    seen = _fake_agy(monkeypatch, stdout=json.dumps({"status": "SUCCESS", "response": "ok"}))
    harness_mod.run("antigravity", "do it", "")
    assert "--model" not in seen["cmd"] and "--conversation" not in seen["cmd"]


def test_antigravity_json_after_other_output_is_still_read(monkeypatch):
    # An unknown --model prints the model list before the JSON line.
    _fake_agy(monkeypatch, stdout="Available models:\n  Gemini 4 Hydrogen (Low)\n"
              + json.dumps({"status": "ERROR", "error": "invalid model selection"}))
    answer = harness_mod.run("antigravity", "do it", "nope")
    assert answer["outcome"] == "error" and "invalid model" in answer["error"]


def test_antigravity_without_json_reports_what_it_said(monkeypatch):
    _fake_agy(monkeypatch, stderr="Error: not signed in; run 'agy login' to sign in", returncode=1)
    answer = harness_mod.run("antigravity", "do it", "")
    assert answer["outcome"] == "error" and "agy login" in answer["error"]


def test_antigravity_missing_binary_says_how_to_install(monkeypatch):
    monkeypatch.setenv("AGY_CMD", "/nonexistent/agy")
    answer = harness_mod.run("antigravity", "do it", "")
    assert answer["outcome"] == "error" and "install.sh" in answer["error"]


def test_antigravity_refuses_our_model_names():
    problem = harness_mod.validate("antigravity", "co/gemini-3.8-flash")
    assert problem and "gemini-4-hydrogen" in problem


def test_a_skill_reaches_antigravity_as_its_instructions(monkeypatch, tmp_path, registry):
    registry["demo"] = _skill(tmp_path)
    seen = _fake_agy(monkeypatch, stdout=json.dumps({"status": "SUCCESS", "response": "ok"}))
    harness_mod.run("antigravity", "/demo now", "")
    prompt = seen["cmd"][seen["cmd"].index("-p") + 1]
    assert "Do the demo thing." in prompt and "now" in prompt

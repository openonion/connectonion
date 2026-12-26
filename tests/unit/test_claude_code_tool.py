"""Unit contract for live Claude Code delegation."""

import importlib
import inspect
import io
import json
import subprocess
import sys
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest

from connectonion import Agent, ClaudeCode
from connectonion import claude_code as root_claude_code
from connectonion.cli.commands.copy_commands import TOOLS
from connectonion.useful_tools import ClaudeCode as UsefulClaudeCode
from connectonion.useful_tools import claude_code

claude_module = importlib.import_module("connectonion.useful_tools.claude_code")
NEW_SESSION = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
OLD_SESSION = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _completed(payload=None, returncode=0, stderr="", invalid_output=""):
    return SimpleNamespace(
        payload=payload
        or {
            "type": "result",
            "result": "done",
            "session_id": NEW_SESSION,
            "is_error": False,
            "usage": {"input_tokens": 4},
            "total_cost_usd": 0.01,
        },
        returncode=returncode,
        stderr=stderr,
        invalid_output=invalid_output,
    )


def _run(tmp_path, completed=None, prompt="fix it", **kwargs):
    completed = completed or _completed()
    permission_mode = kwargs.pop("permission_mode", None)
    tool = (
        ClaudeCode(permission_mode, workspace=tmp_path).claude_code
        if permission_mode is not None
        else claude_code
    )
    with patch.object(claude_module, "_base_command", return_value=["claude"]), patch.object(
        claude_module, "_run_process", return_value=completed
    ) as run:
        result = json.loads(tool(prompt, cwd=str(tmp_path), **kwargs))
    return result, run


def _agent():
    return SimpleNamespace(io=MagicMock(), current_session={})


def test_success_preserves_the_stable_envelope_and_uses_stream_json(tmp_path):
    result, run = _run(
        tmp_path,
        permission_mode="acceptEdits",
        model="sonnet",
        timeout=30,
    )

    assert result == {
        "provider": "claude_code",
        "session_id": NEW_SESSION,
        "resumed": False,
        "status": "completed",
        "result": "done",
        "error": "",
        "exit_code": 0,
        "usage": {"input_tokens": 4},
        "total_cost_usd": 0.01,
        "permission_denials": [],
        "num_turns": None,
        "duration_ms": None,
    }
    assert run.call_args.args[0] == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--forward-subagent-text",
        "--safe-mode",
        "--permission-mode",
        "acceptEdits",
        "--model",
        "sonnet",
        "--",
        "fix it",
    ]
    assert run.call_args.kwargs["cwd"] == str(tmp_path.resolve())
    assert run.call_args.kwargs["timeout"] == 30
    assert callable(run.call_args.kwargs["on_event"])


def test_resume_passes_the_exact_session_id(tmp_path):
    completed = _completed(
        {
            "type": "result",
            "result": "continued",
            "session_id": OLD_SESSION,
            "is_error": False,
        }
    )
    result, run = _run(tmp_path, completed=completed, session_id=OLD_SESSION)

    argv = run.call_args.args[0]
    assert argv[argv.index("--resume") + 1] == OLD_SESSION
    assert result["session_id"] == OLD_SESSION
    assert result["resumed"] is True


def test_public_default_maps_to_current_manual_cli_mode(tmp_path):
    _, run = _run(tmp_path)
    argv = run.call_args.args[0]
    assert argv[argv.index("--permission-mode") + 1] == "manual"
    assert "--safe-mode" in argv


def test_operator_workspace_is_not_model_visible(tmp_path):
    tool = ClaudeCode(workspace=tmp_path).claude_code
    assert "workspace" not in inspect.signature(tool).parameters


def test_agent_cannot_launch_outside_its_runtime_workspace(tmp_path):
    workspace = tmp_path / "customer-secret-workspace"
    outside = tmp_path / "private-host-directory"
    workspace.mkdir()
    outside.mkdir()
    agent = _agent()
    with patch.object(claude_module, "_run_process") as run:
        result = json.loads(
            claude_module._run_claude_code(
                prompt="inspect",
                cwd=str(outside),
                agent=agent,
                workspace=workspace,
            )
        )
    assert result["error"] == "Working directory must stay inside the configured workspace."
    assert str(workspace) not in result["error"]
    assert str(outside) not in result["error"]
    run.assert_not_called()


def test_workspace_rejects_a_symlink_escape(tmp_path):
    workspace = tmp_path / "customer-secret-workspace"
    outside = tmp_path / "private-host-directory"
    workspace.mkdir()
    outside.mkdir()
    link = workspace / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    result = json.loads(
        ClaudeCode(workspace=workspace).claude_code("inspect", cwd="escape")
    )
    assert result["error"] == "Working directory must stay inside the configured workspace."
    assert str(workspace) not in result["error"]
    assert str(outside) not in result["error"]


def test_invalid_operator_workspace_does_not_expose_its_path(tmp_path):
    missing = tmp_path / "customer-secret-missing-workspace"
    with pytest.raises(ValueError) as missing_error:
        ClaudeCode(workspace=missing)
    assert str(missing_error.value) == "Claude Code workspace is unavailable."
    assert str(missing) not in str(missing_error.value)

    private_file = tmp_path / "customer-secret-workspace-file"
    private_file.write_text("private", encoding="utf-8")
    with pytest.raises(ValueError) as file_error:
        ClaudeCode(workspace=private_file)
    assert str(file_error.value) == "Claude Code workspace is not a directory."
    assert str(private_file) not in str(file_error.value)


def test_inner_tool_start_becomes_a_provider_labelled_native_card():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)

    forwarder.handle(
        {
            "type": "assistant",
            "session_id": "session-1",
            "parent_tool_use_id": None,
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Bash",
                        "input": {"command": "pytest -q"},
                    }
                ]
            },
        }
    )

    agent.io.log.assert_called_once_with(
        "tool_call",
        tool_id="claude:toolu_1",
        name="Claude Code › Bash",
        args={"command": "pytest -q"},
        status="in_progress",
        provider="claude_code",
        child_session_id="session-1",
        parent_tool_id=None,
    )


def test_inner_tool_also_emits_a_safe_oip_activity_when_parented():
    agent = SimpleNamespace(
        io=MagicMock(),
        current_session={"_active_tool_call_id": "parent-claude-1"},
    )
    forwarder = claude_module._ClaudeStreamForwarder(agent)

    forwarder.handle(
        {
            "type": "assistant",
            "session_id": "session-1",
            "message": {
                "content": [{
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "Bash",
                    "input": {"command": "pytest -q --token private-value"},
                }]
            },
        }
    )

    typed, legacy = agent.io.log.call_args_list
    assert typed.args == ("provider_activity",)
    assert typed.kwargs == {
        "provider": "claude_code",
        "activityId": "claude:toolu_1",
        "sequence": 1,
        "kind": "command",
        "status": "running",
        "title": "Run the requested tests",
        "summary": "Running the requested tests",
        "invocationId": "claude_code:parent-claude-1",
        "parentToolCallId": "parent-claude-1",
    }
    assert "private" not in json.dumps(typed.kwargs)
    assert legacy.args == ("tool_call",)


def test_parented_claude_stream_emits_attributed_conversation_without_reasoning():
    agent = SimpleNamespace(
        io=MagicMock(),
        current_session={"_active_tool_call_id": "parent-claude-message"},
    )
    forwarder = claude_module._ClaudeStreamForwarder(agent)

    forwarder.emit_user_message("Please inspect the reconnect boundary.")
    assistant = {
        "type": "assistant",
        "message": {
            "id": "msg_01",
            "content": [
                {"type": "thinking", "thinking": "private reasoning"},
                {"type": "text", "text": "I’ll inspect the current flow first."},
            ],
        },
    }
    forwarder.handle(assistant)
    forwarder.handle(assistant)

    assert agent.io.log.call_args_list == [
        call(
            "provider_message",
            provider="claude_code",
            invocationId="claude_code:parent-claude-message",
            parentToolCallId="parent-claude-message",
            messageId="user:initial",
            role="user",
            text="Please inspect the reconnect boundary.",
        ),
        call(
            "provider_message",
            provider="claude_code",
            invocationId="claude_code:parent-claude-message",
            parentToolCallId="parent-claude-message",
            messageId="assistant:msg_01",
            role="assistant",
            text="I’ll inspect the current flow first.",
        ),
    ]
    assert "private reasoning" not in json.dumps(agent.io.log.call_args_list)


def test_direct_claude_turn_uses_request_message_id_and_acknowledges_after_start(tmp_path):
    agent = SimpleNamespace(
        io=MagicMock(),
        current_session={
            "_active_tool_call_id": "parent-claude-direct",
            "_provider_workroom_id": "claude_code:root",
            "_provider_continuation_of": "claude_code:source",
            "_provider_direct_message": "Continue the reconnect work.",
            "_provider_direct_message_id": "request-7",
            "_provider_direct_state_revision": 4,
        },
    )
    with patch.object(claude_module, "_base_command", return_value=["claude"]), patch.object(
        claude_module, "_run_process", return_value=_completed()
    ) as run:
        claude_module._run_claude_code(
            prompt="Continue the reconnect work.",
            cwd=str(tmp_path),
            agent=agent,
            workspace=tmp_path,
        )

    agent.io.log.assert_not_called()
    agent.io.send.assert_not_called()
    run.call_args.kwargs["on_started"]()

    agent.io.log.assert_called_once_with(
        "provider_message",
        provider="claude_code",
        invocationId="claude_code:parent-claude-direct",
        parentToolCallId="parent-claude-direct",
        messageId="user:request-7",
        role="user",
        text="Continue the reconnect work.",
        workroomId="claude_code:root",
        continuationOf="claude_code:source",
    )
    agent.io.send.assert_called_once_with({
        "type": "PROVIDER_INPUT_ACK",
        "requestId": "request-7",
        "invocationId": "claude_code:source",
        "accepted": True,
        "stateRevision": 4,
    })
    assert agent.current_session["_provider_direct_acknowledged"] is True


def test_duplicate_assistant_messages_do_not_duplicate_tool_cards():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    event = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {}}
            ]
        },
    }

    forwarder.handle(event)
    forwarder.handle(event)

    assert agent.io.log.call_count == 1


@pytest.mark.parametrize(("is_error", "status"), [(False, "completed"), (True, "failed")])
def test_inner_tool_result_completes_the_same_card(is_error, status):
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    forwarder.handle(
        {
            "type": "assistant",
            "session_id": "s",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {}}
                ]
            },
        }
    )
    agent.io.log.reset_mock()

    forwarder.handle(
        {
            "type": "user",
            "session_id": "s",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_1",
                        "content": "file contents",
                        "is_error": is_error,
                    }
                ]
            },
        }
    )

    agent.io.log.assert_called_once_with(
        "tool_result",
        tool_id="claude:toolu_1",
        status=status,
        result="file contents",
        provider="claude_code",
        child_session_id="s",
        parent_tool_id=None,
    )


def test_inline_workspace_png_becomes_a_real_revision_bound_provider_artifact():
    thumbnail = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8A"
        "AusB9WlRjyoAAAAASUVORK5CYII="
    )
    agent = SimpleNamespace(
        io=MagicMock(),
        current_session={"_active_tool_call_id": "parent-claude-image"},
    )
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    forwarder.handle({
        "type": "assistant",
        "session_id": "s",
        "message": {"content": [{
            "type": "tool_use", "id": "toolu_image", "name": "Read", "input": {},
        }]},
    })
    agent.io.log.reset_mock()

    forwarder.handle({
        "type": "user",
        "session_id": "s",
        "message": {"content": [{
            "type": "tool_result",
            "tool_use_id": "toolu_image",
            "content": [{
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": thumbnail},
            }],
        }]},
    })

    lifecycle, artifact, activity, result = agent.io.log.call_args_list
    assert lifecycle.args == ("provider_invocation",)
    assert lifecycle.kwargs["stateRevision"] == 1
    assert artifact.args == ("provider_artifact",)
    assert artifact.kwargs["stateRevision"] == lifecycle.kwargs["stateRevision"]
    assert artifact.kwargs["thumbnailDataUrl"] == f"data:image/png;base64,{thumbnail}"
    assert activity.args == ("provider_activity",)
    assert result.args == ("tool_result",)
    assert result.kwargs["result"] == "Provider returned a workspace image."
    assert thumbnail not in json.dumps(result.kwargs)


def test_inline_svg_or_url_content_never_becomes_a_provider_artifact():
    agent = SimpleNamespace(
        io=MagicMock(),
        current_session={"_active_tool_call_id": "parent-claude-image"},
    )
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    forwarder.handle({
        "type": "assistant",
        "message": {"content": [{
            "type": "tool_use", "id": "toolu_image", "name": "Read", "input": {},
        }]},
    })
    agent.io.log.reset_mock()

    forwarder.handle({
        "type": "user",
        "message": {"content": [{
            "type": "tool_result",
            "tool_use_id": "toolu_image",
            "content": [{
                "type": "image",
                "source": {
                    "type": "url",
                    "media_type": "image/svg+xml",
                    "data": "https://example.invalid/private-preview.svg",
                },
            }],
        }]},
    })

    assert [call.args[0] for call in agent.io.log.call_args_list] == [
        "provider_activity", "tool_result",
    ]
    assert "private-preview" not in json.dumps(agent.io.log.call_args_list[-1].kwargs)


def test_subagent_parent_id_is_preserved_for_future_nested_ui():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)

    forwarder.handle(
        {
            "type": "assistant",
            "session_id": "s",
            "parent_tool_use_id": "agent-tool-1",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_nested",
                        "name": "Grep",
                        "input": {"pattern": "TODO"},
                    }
                ]
            },
        }
    )

    assert agent.io.log.call_args.kwargs["parent_tool_id"] == "agent-tool-1"


def test_oversized_tool_arguments_and_results_are_bounded():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    huge = "x" * 20_000

    forwarder.handle(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Write",
                        "input": {"file_path": "a.txt", "content": huge},
                    }
                ]
            },
        }
    )
    start = agent.io.log.call_args.kwargs
    assert start["args"]["file_path"] == "a.txt"
    assert start["args"]["_truncated"] is True
    assert len(json.dumps(start["args"], ensure_ascii=False)) <= claude_module._MAX_ARGUMENT_CHARS

    forwarder.handle(
        {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_1", "content": huge}
                ]
            },
        }
    )
    result = agent.io.log.call_args.kwargs["result"]
    assert result.endswith("…")
    assert len(result) <= claude_module._MAX_RESULT_CHARS


def test_provider_ids_and_metadata_are_bounded_and_active_tools_are_released():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    huge = "海" * 10_000
    forwarder.handle({
        "type": "assistant",
        "session_id": huge,
        "parent_tool_use_id": huge,
        "message": {"content": [{
            "type": "tool_use", "id": huge, "name": huge, "input": {}
        }]},
    })
    start = agent.io.log.call_args.kwargs
    assert start["tool_id"].startswith("claude:sha256:")
    assert start["child_session_id"].startswith("sha256:")
    assert start["parent_tool_id"].startswith("sha256:")
    assert len(start["name"]) <= claude_module._MAX_FIELD_CHARS + len("Claude Code › ")

    forwarder.handle({
        "type": "user",
        "message": {"content": [{
            "type": "tool_result", "tool_use_id": huge, "content": "done"
        }]},
    })
    assert forwarder._tools == {}


def test_provider_event_and_active_tool_counts_are_bounded():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)
    for index in range(claude_module._MAX_LIVE_EVENTS + 100):
        forwarder.handle({
            "type": "assistant",
            "message": {"content": [{
                "type": "tool_use", "id": f"tool-{index}", "name": "Read", "input": {}
            }]},
        })
    assert agent.io.log.call_count <= claude_module._MAX_LIVE_EVENTS
    assert len(forwarder._tools) <= claude_module._MAX_ACTIVE_TOOLS


def test_event_cap_reserves_a_result_for_every_emitted_start(monkeypatch):
    monkeypatch.setattr(claude_module, "_MAX_LIVE_EVENTS", 3)
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)

    for tool_id in ("one", "two"):
        forwarder.handle({
            "type": "assistant",
            "message": {"content": [{
                "type": "tool_use", "id": tool_id, "name": "Read", "input": {}
            }]},
        })

    assert agent.io.log.call_count == 1
    forwarder.handle({
        "type": "user",
        "message": {"content": [{
            "type": "tool_result", "tool_use_id": "one", "content": "done"
        }]},
    })
    assert [call.args[0] for call in agent.io.log.call_args_list] == [
        "tool_call",
        "tool_result",
    ]
    assert forwarder._tools == {}


def test_final_result_usage_and_provider_session_are_bounded():
    completed = _completed({
        "type": "result",
        "result": "x" * 100_000,
        "session_id": "s" * 10_000,
        "usage": {f"counter_{i}": i for i in range(100)},
        "total_cost_usd": float("inf"),
    })
    result = json.loads(claude_module._completed_envelope(completed, ""))
    assert len(result["result"]) <= claude_module._MAX_FINAL_RESULT_CHARS
    assert result["session_id"] == ""
    assert result["status"] == "error"
    assert len(result["usage"]) <= claude_module._MAX_COLLECTION_ITEMS
    assert result["total_cost_usd"] is None


def test_sensitive_tool_arguments_are_redacted_before_they_reach_io():
    agent = _agent()
    forwarder = claude_module._ClaudeStreamForwarder(agent)

    forwarder.handle(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Fetch",
                        "input": {
                            "url": "https://example.com",
                            "headers": {"Authorization": "Bearer private"},
                            "api_key": "private",
                            "deep": {"one": {"two": {"three": {"token": "private"}}}},
                        },
                    }
                ]
            },
        }
    )

    args = agent.io.log.call_args.kwargs["args"]
    assert args["headers"]["Authorization"] == "[redacted]"
    assert args["api_key"] == "[redacted]"
    assert "private" not in json.dumps(args)
    assert args["_redacted"] is True


def test_events_are_silent_without_live_agent_io():
    forwarder = claude_module._ClaudeStreamForwarder(None)
    forwarder.handle(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {}}
                ]
            },
        }
    )


@pytest.mark.parametrize(
    "mode", ["manual", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions"]
)
def test_documented_permission_modes_are_operator_bound(tmp_path, mode):
    _, run = _run(tmp_path, permission_mode=mode)
    argv = run.call_args.args[0]
    assert argv[argv.index("--permission-mode") + 1] == mode


def test_invalid_permission_mode_fails_before_a_provider_can_launch():
    with patch.object(claude_module, "_run_process") as run:
        with pytest.raises(ValueError, match="Invalid permission mode"):
            ClaudeCode("yolo")
    run.assert_not_called()


@pytest.mark.parametrize("tool", [claude_code, ClaudeCode("bypassPermissions")])
def test_agent_schema_never_exposes_provider_permission_policy(tmp_path, tool):
    agent = Agent(
        "schema", llm=MagicMock(), tools=[tool], quiet=True, log=False, co_dir=tmp_path / ".co"
    )
    schemas = [registered.to_function_schema() for registered in agent.tools]
    assert [schema["name"] for schema in schemas] == ["claude_code"]
    assert "permission_mode" not in schemas[0]["parameters"]["properties"]


@pytest.mark.parametrize("timeout", [0, -1, True, 1.5])
def test_timeout_must_be_a_positive_integer(tmp_path, timeout):
    result = json.loads(claude_code("fix", cwd=str(tmp_path), timeout=timeout))
    assert "positive integer" in result["error"]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"session_id": 3}, "Session ID"),
        ({"cwd": 3}, "Working directory"),
        ({"model": 3}, "Model"),
    ],
)
def test_string_arguments_are_validated(tmp_path, kwargs, message):
    if "cwd" not in kwargs:
        kwargs["cwd"] = str(tmp_path)
    result = json.loads(claude_code("fix", **kwargs))
    assert message in result["error"]


def test_request_values_have_hard_upper_bounds(tmp_path):
    assert "1 MiB" in json.loads(claude_code("x" * (1024 * 1024 + 1)))["error"]
    assert "Session ID is too long" in json.loads(
        claude_code("x", session_id="s" * 513)
    )["error"]
    assert "3600" in json.loads(claude_code("x", timeout=3601))["error"]
    assert "canonical UUID" in json.loads(
        claude_code("x", session_id="most recent")
    )["error"]
    assert "canonical UUID" in json.loads(
        claude_code("x", session_id=OLD_SESSION.upper())
    )["error"]


def test_oversized_stream_line_is_not_parsed():
    invalid = []
    assert claude_module._parse_stream_line(
        "x" * (claude_module._MAX_STREAM_LINE_CHARS + 1), invalid
    ) is None
    assert invalid == ["oversized stream line\n"]


def test_cwd_must_exist_and_be_a_directory(tmp_path):
    missing_path = tmp_path / "private-missing-directory"
    missing = json.loads(claude_code("fix", cwd=str(missing_path)))
    file_path = tmp_path / "private-host-file"
    file_path.write_text("x", encoding="utf-8")
    file_result = json.loads(claude_code("fix", cwd=str(file_path)))
    assert missing["error"] == "Working directory is unavailable."
    assert str(missing_path) not in missing["error"]
    assert file_result["error"] == "Working directory is not a directory."
    assert str(file_path) not in file_result["error"]


def test_missing_binary_is_one_structured_result(tmp_path):
    with patch.object(claude_module, "_base_command", return_value=None):
        result = json.loads(claude_code("fix", cwd=str(tmp_path)))
    assert result["status"] == "error"
    assert "CLI not found" in result["error"]


def test_timeout_and_cancellation_are_structured(tmp_path):
    with patch.object(claude_module, "_base_command", return_value=["claude"]), patch.object(
        claude_module, "_run_process", side_effect=subprocess.TimeoutExpired(["claude"], 2)
    ):
        timed_out = json.loads(claude_code("fix", cwd=str(tmp_path), timeout=2))
    with patch.object(claude_module, "_base_command", return_value=["claude"]), patch.object(
        claude_module, "_run_process", side_effect=claude_module._ProviderCancelled
    ):
        cancelled = json.loads(claude_code("fix", cwd=str(tmp_path)))
    assert timed_out["status"] == "timeout"
    assert cancelled["status"] == "error"
    assert "interrupted" in cancelled["error"].lower()


def test_provider_error_and_session_mismatch_stay_structured(tmp_path):
    failed = _completed(
        {
            "type": "result",
            "result": "Authentication required",
            "session_id": NEW_SESSION,
            "is_error": True,
        },
        returncode=1,
    )
    result, _ = _run(tmp_path, completed=failed, session_id=OLD_SESSION)
    assert result["session_id"] == OLD_SESSION
    assert result["status"] == "error"
    assert "different session ID" in result["error"]
    assert "Authentication required" in result["error"]


def test_not_logged_in_says_how_to_log_in(tmp_path):
    """Claude's own text points at /login, which a headless run cannot open."""
    failed = _completed(
        {
            "type": "result",
            "result": "Not logged in · Please run /login",
            "session_id": NEW_SESSION,
            "is_error": True,
        },
        returncode=1,
    )
    result, _ = _run(tmp_path, completed=failed)
    assert result["status"] == "error"
    assert "Not logged in" in result["error"]
    assert "Run `claude` once in a terminal to log in" in result["error"]


@pytest.mark.parametrize("payload", [None, {}, {"type": "assistant"}])
def test_missing_result_object_is_structured(tmp_path, payload):
    completed = _completed()
    completed.payload = payload
    completed.invalid_output = "not json" if payload is None else ""
    result, _ = _run(tmp_path, completed=completed)
    assert result["status"] == "error"
    assert "did not contain a result object" in result["error"]


def test_process_reader_delivers_each_json_line_and_final_result(tmp_path):
    lines = "\n".join(
        json.dumps(event)
        for event in (
            {"type": "system", "subtype": "init", "session_id": "s"},
            {"type": "assistant", "message": {"content": []}},
            {"type": "result", "result": "done", "session_id": "s"},
        )
    ) + "\n"
    process = MagicMock()
    process.stdout = io.StringIO(lines)
    process.stderr = io.StringIO("warning\n")
    process.poll.return_value = 0
    process.wait.return_value = 0
    events = []

    with patch.object(claude_module.subprocess, "Popen", return_value=process):
        completed = claude_module._run_process(
            ["claude"], cwd=str(tmp_path), timeout=2, on_event=events.append
        )

    assert [event["type"] for event in events] == ["system", "assistant", "result"]
    assert completed.payload["result"] == "done"
    assert completed.stderr == "warning\n"


def test_reader_stops_when_a_full_mailbox_is_revoked():
    mailbox = claude_module.queue.Queue(maxsize=1)
    mailbox.put(("stdout", "occupied"))
    stopped = threading.Event()
    thread = claude_module._start_reader(
        io.StringIO("line\n"), "stdout", mailbox, stopped
    )
    stopped.set()
    thread.join(timeout=1)
    assert not thread.is_alive()


def test_process_reader_reaps_claude_when_live_io_rejects_an_event(tmp_path):
    process = MagicMock()
    process.stdout = io.StringIO('{"type":"assistant","message":{"content":[]}}\n')
    process.stderr = io.StringIO("")
    process.poll.return_value = None

    with patch.object(claude_module.subprocess, "Popen", return_value=process), patch.object(
        claude_module, "_kill_process_tree"
    ) as kill:
        with pytest.raises(claude_module._ProviderStreamError, match="lease retired"):
            claude_module._run_process(
                ["claude"],
                cwd=str(tmp_path),
                timeout=2,
                on_event=MagicMock(side_effect=RuntimeError("lease retired")),
            )

    kill.assert_called_once_with(process)


def test_process_reader_kills_the_group_on_cooperative_cancellation(tmp_path):
    process = MagicMock()
    process.stdout = io.StringIO("")
    process.stderr = io.StringIO("")
    process.poll.return_value = None
    cancelled = threading.Event()
    cancelled.set()

    with patch.object(claude_module.subprocess, "Popen", return_value=process), patch.object(
        claude_module, "_kill_process_tree"
    ) as kill:
        with pytest.raises(claude_module._ProviderCancelled):
            claude_module._run_process(
                ["claude"],
                cwd=str(tmp_path),
                timeout=2,
                cancelled=cancelled.is_set,
                on_event=lambda event: None,
            )

    kill.assert_called_once_with(process)


def test_process_reader_reaps_claude_on_terminal_interrupt(tmp_path):
    process = MagicMock()
    process.stdout = io.StringIO("")
    process.stderr = io.StringIO("")
    process.poll.return_value = None

    with patch.object(claude_module.subprocess, "Popen", return_value=process), patch.object(
        claude_module, "_check_process_boundary", side_effect=KeyboardInterrupt
    ), patch.object(claude_module, "_kill_process_tree") as kill:
        with pytest.raises(KeyboardInterrupt):
            claude_module._run_process(
                ["claude"], cwd=str(tmp_path), timeout=2, on_event=lambda event: None
            )

    kill.assert_called_once_with(process)
    assert process.stdout.closed
    assert process.stderr.closed


@pytest.mark.skipif(claude_module.os.name == "nt", reason="POSIX process-group regression")
def test_real_process_is_reaped_on_terminal_interrupt(tmp_path):
    started = []
    start_process = claude_module._start_process

    def capture_process(argv, cwd, extra_env=None):
        process = start_process(argv, cwd, extra_env)
        started.append(process)
        return process

    with patch.object(claude_module, "_start_process", side_effect=capture_process), patch.object(
        claude_module, "_check_process_boundary", side_effect=KeyboardInterrupt
    ):
        with pytest.raises(KeyboardInterrupt):
            claude_module._run_process(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                cwd=str(tmp_path), timeout=2, on_event=lambda event: None,
            )

    assert started[0].poll() is not None


def test_process_runner_is_headless_and_does_not_use_a_shell(tmp_path):
    process = MagicMock()
    process.stdout = io.StringIO('{"type":"result","session_id":"s"}\n')
    process.stderr = io.StringIO("")
    process.poll.return_value = 0
    process.wait.return_value = 0
    with patch.object(claude_module.subprocess, "Popen", return_value=process) as popen:
        claude_module._run_process(
            ["claude", "--", "x"], cwd=str(tmp_path), timeout=2, on_event=lambda event: None
        )
    assert popen.call_args.kwargs["stdin"] is subprocess.DEVNULL
    assert popen.call_args.kwargs["shell"] is False


def test_provider_process_does_not_inherit_unrelated_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("USER", "macos-keychain-user")
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-cross")
    monkeypatch.setenv("GH_TOKEN", "must-not-cross")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "provider-auth")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    process = MagicMock()
    process.stdout = io.StringIO('{"type":"result","session_id":"s"}\n')
    process.stderr = io.StringIO("")
    process.poll.return_value = 0
    process.wait.return_value = 0
    with patch.object(claude_module.subprocess, "Popen", return_value=process) as popen:
        claude_module._run_process(
            ["claude"], cwd=str(tmp_path), timeout=2, on_event=lambda event: None
        )
    environment = popen.call_args.kwargs["env"]
    assert environment["USER"] == "macos-keychain-user"
    assert "OPENAI_API_KEY" not in environment
    assert "GH_TOKEN" not in environment
    assert environment["ANTHROPIC_API_KEY"] == "provider-auth"
    assert environment["CLAUDE_CONFIG_DIR"] == str(tmp_path / "claude")


@pytest.mark.skipif(claude_module.os.name == "nt", reason="POSIX process-group regression")
def test_real_posix_timeout_remains_a_timeout(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        claude_module._run_process(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=str(tmp_path),
            timeout=1,
            on_event=lambda event: None,
        )


def test_command_override_is_parsed_without_a_shell(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_CMD", "'/path with spaces/claude' --flag")
    assert claude_module._base_command() == ["/path with spaces/claude", "--flag"]


def test_tool_is_exported_and_copyable():
    assert root_claude_code is claude_code
    assert ClaudeCode is UsefulClaudeCode
    assert TOOLS["claude_code"] == "claude_code.py"


def test_claude_code_discovers_the_official_user_install(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_CMD", raising=False)
    monkeypatch.setattr(claude_module.shutil, "which", lambda _: None)
    executable = tmp_path / ".local/bin/claude"
    executable.parent.mkdir(parents=True)
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    monkeypatch.setattr(claude_module.Path, "home", lambda: tmp_path)

    assert claude_module._claude_command() == ([str(executable)], "")


def test_claude_code_missing_cli_names_the_search_locations(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_CMD", raising=False)
    monkeypatch.setattr(claude_module.shutil, "which", lambda _: None)
    monkeypatch.setattr(claude_module.Path, "home", lambda: tmp_path)

    command, error = claude_module._claude_command()

    assert command is None
    assert "PATH" in error
    assert str(tmp_path / ".local/bin/claude") in error


def test_claude_code_user_install_must_be_executable(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_CMD", raising=False)
    monkeypatch.setattr(claude_module.shutil, "which", lambda _: None)
    executable = tmp_path / ".local/bin/claude"
    executable.parent.mkdir(parents=True)
    executable.write_text("not executable")
    executable.chmod(0o644)
    monkeypatch.setattr(claude_module.Path, "home", lambda: tmp_path)

    assert claude_module._base_command() is None


FIXTURES = Path(__file__).parents[1] / "fixtures" / "native_runners"


def _replay(tmp_path, monkeypatch, **kwargs):
    """The real runner over a recorded Claude Code stream (fake_claude.py)."""
    monkeypatch.setenv("CLAUDE_CODE_CMD", str(FIXTURES / "fake_claude.py"))
    return json.loads(claude_module._run_claude_code(
        "Add one line to README.md saying hello", cwd=str(tmp_path), timeout=30, **kwargs))


def test_a_headless_default_run_says_which_tools_were_refused(tmp_path, monkeypatch):
    # Real run 2026-11-09: `co claude run` in default mode could not edit and
    # still answered status "completed", exit 0, with no sign of the refusals.
    result = _replay(tmp_path, monkeypatch)
    assert result["status"] == "completed"
    assert result["permission_denials"] == ["Bash", "Edit"]
    assert result["num_turns"] == 4 and result["duration_ms"] > 0
    assert not (tmp_path / "claude-was-here.md").exists()


def test_an_accepted_run_reports_its_cost_turns_and_no_refusals(tmp_path, monkeypatch):
    result = _replay(tmp_path, monkeypatch, permission_mode="acceptEdits")
    assert result["status"] == "completed" and result["permission_denials"] == []
    assert result["total_cost_usd"] == 0.50889575 and result["num_turns"] == 2
    assert result["session_id"] == "bf1b715f-3272-4573-b78d-359571db650a"
    assert (tmp_path / "claude-was-here.md").is_file()


def test_extra_directories_and_bypass_reach_the_cli(tmp_path):
    extra = tmp_path / "deliverables"
    extra.mkdir()
    with patch.object(claude_module, "_base_command", return_value=["claude"]), patch.object(
        claude_module, "_run_process", return_value=_completed()
    ) as run:
        claude_module._run_claude_code("fix it", cwd=str(tmp_path), permission_mode="bypassPermissions",
                                       add_dirs=[str(extra)])
    argv = run.call_args.args[0]
    assert argv[argv.index("--permission-mode") + 1] == "bypassPermissions"
    assert argv[argv.index("--add-dir") + 1] == str(extra)
    assert argv.index("--add-dir") < argv.index("--")


def test_the_child_keeps_its_temporary_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    assert claude_module._claude_environment()["TMPDIR"] == str(tmp_path)


def test_proxy_gateway_bedrock_and_vertex_settings_reach_the_child(monkeypatch):
    # #2905: `claude` worked in the terminal behind a proxy or on Bedrock, but
    # the child co started had none of the settings and could not reach the API.
    routing = {
        "HTTPS_PROXY": "http://proxy.example:3128", "http_proxy": "http://proxy.example:3128",
        "NO_PROXY": "localhost", "all_proxy": "socks5://proxy.example:1080",
        "ANTHROPIC_BASE_URL": "https://gateway.example", "ANTHROPIC_AUTH_TOKEN": "gateway-token",
        "CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "pilot", "AWS_REGION": "us-west-2",
        "CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_VERTEX_PROJECT_ID": "pilot-project",
        "CLOUD_ML_REGION": "us-east5", "GOOGLE_APPLICATION_CREDENTIALS": "/keys/pilot.json",
        "VERTEX_REGION_CLAUDE_HAIKU_4_5": "europe-west1",
    }
    for key, value in routing.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-cross")
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-cross")
    environment = claude_module._claude_environment()
    assert {key: environment.get(key) for key in routing} == routing
    assert "OPENAI_API_KEY" not in environment and "GITHUB_TOKEN" not in environment


def test_bot_token_provider_selects_child_environment(tmp_path):
    agent = _agent()
    agent.token_provider = "bedrock"
    result, run = _run(tmp_path, agent=agent, permission_mode="acceptEdits")
    assert result["status"] == "completed", result
    env = run.call_args.kwargs["extra_env"]
    assert env["CLAUDE_CODE_USE_BEDROCK"] == "1"
    assert env["CLAUDE_CODE_USE_VERTEX"] == env["CLAUDE_CODE_USE_FOUNDRY"] == "0"

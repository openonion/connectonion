"""Run Claude Code once while streaming its inner tools to ConnectOnion IO.

LLM-Note:
  Data flow: native Claude stream-json -> bounded tool/approval events -> OIP
  Work Room. A provider preview is emitted only from a real inline PNG/JPEG
  image content block and is revalidated by provider_events.py before O Chat
  renders it. See useful_tools/codex.py for the equivalent Codex imageView
  path and plugins/coding_agents.py for the lifecycle writer.
"""

import contextlib
import hashlib
import json
import math
import os
import queue
import shlex
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable
from uuid import UUID

from ..core.provider_events import (
    next_provider_state_revision,
    provider_activity_event,
    provider_artifact_event,
    provider_message_event,
    provider_status_summary,
    remember_provider_activity,
    remember_provider_artifact,
)
from .claude_code_bridge import (
    exclusive_workspace_writer,
    owned_child,
    poll_bridge,
    scoped_bridge_settings,
    session_start,
)

PERMISSION_MODES = (
    "default",
    "manual",
    "acceptEdits",
    "plan",
    "auto",
    "dontAsk",
    "bypassPermissions",
)

_MAX_ARGUMENT_CHARS = 4_000
_MAX_FIELD_CHARS = 1_000
_MAX_RESULT_CHARS = 4_000
_MAX_STDERR_CHARS = 16_000
_MAX_COLLECTION_ITEMS = 20
_MAX_STREAM_LINE_CHARS = 1024 * 1024
_MAX_FINAL_RESULT_CHARS = 64 * 1024
_MAX_USAGE_CHARS = 16 * 1024
_MAX_IDENTIFIER_CHARS = 512
_MAX_LIVE_EVENTS = 2_048
_MAX_ACTIVE_TOOLS = 256
_MAX_MAILBOX_LINES = 1_024
_MAX_CAPTURE_PARTS = 1_024
_MAX_PROMPT_CHARS = 1024 * 1024
_MAX_SESSION_CHARS = 512
_MAX_PATH_CHARS = 4_096
_MAX_MODEL_CHARS = 128
_MAX_TIMEOUT_SECONDS = 3_600
_MAX_ARTIFACT_SOURCE_CHARS = 245_760
_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "password",
    "secret",
    "token",
)
_CLAUDE_ENVIRONMENT_KEYS = (
    "ALL_PROXY",
    "APPDATA",
    "CLAUDE_CONFIG_DIR",
    "CLOUD_ML_REGION",
    "CLOUDSDK_CONFIG",
    "COMSPEC",
    "GCLOUD_PROJECT",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_CLOUD_PROJECT",
    "HOMEDRIVE",
    "HOMEPATH",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LOCALAPPDATA",
    "NO_PROXY",
    "NODE_EXTRA_CA_CERTS",
    "PATHEXT",
    "PROGRAMDATA",
    "SSL_CERT_FILE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USER",
    "USERPROFILE",
    "WINDIR",
    "all_proxy",
    "http_proxy",
    "https_proxy",
    "no_proxy",
)
# Claude Code's own configuration families: API keys and gateways
# (ANTHROPIC_BASE_URL, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_VERTEX_PROJECT_ID),
# CLAUDE_CODE_USE_BEDROCK / _VERTEX and the OAuth token, the AWS settings
# Bedrock signs with, and Vertex's per-model regions. A `claude` that works in
# the terminal through a proxy, a gateway, Bedrock or Vertex must work here too.
_CLAUDE_ENVIRONMENT_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_", "AWS_", "VERTEX_REGION_")


@dataclass(frozen=True)
class ClaudeRestriction:
    """What a restricted Claude turn may do: host.yaml's `restricted:` block.

    The turn loads the project's settings only (its CLAUDE.md and
    .claude/skills), no MCP server, and runs in `dontAsk` mode, so a tool or
    skill not listed here is refused rather than asked about. `dontAsk` alone
    still runs read-only commands such as `cat .env`; the bridge's PreToolUse
    guard refuses every call these rules do not name.
    """

    allowed_tools: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    system_prompt: str = ""
    env: tuple[str, ...] = ()
    # Tools added for one trust level (`restricted: admin: allowed_tools: [...]`),
    # as (level, tools) pairs; for_caller() folds in the caller's own (#3340).
    by_level: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def for_caller(self, caller: dict | None) -> "ClaudeRestriction":
        """This restriction with the verified caller's level's extra tools, and no others.

        The operator's own turn (no caller) gets none: a level is something a
        remote caller is verified to have, not something a turn claims."""
        extra = dict(self.by_level).get((caller or {}).get("level"), ())
        return replace(self, allowed_tools=tuple(dict.fromkeys((*self.allowed_tools, *extra))), by_level=())

    @property
    def rules(self) -> list[str]:
        return [*self.allowed_tools, *(f"Skill({name})" for name in self.skills)]

    def arguments(self, caller: dict | None) -> list[str]:
        rules = self.rules
        # Only the built-in tools a rule names exist at all: `--tools ""` is none.
        tools = sorted({rule.partition("(")[0].strip() for rule in rules})
        argv = ["--tools", ",".join(tools)]
        if rules:
            argv.extend(["--allowedTools", *rules])
        prompt = "\n\n".join(part for part in (self.system_prompt, _caller_line(caller)) if part)
        return [*argv, "--append-system-prompt", prompt]

    def environment(self, caller: dict | None) -> dict[str, str]:
        """The Host's variables `env:` names, and the verified caller, for the tools a turn runs."""
        named = {key: os.environ[key] for key in self.env if os.environ.get(key)}
        if caller and caller.get("address"):
            named.update(CO_CALLER_ADDRESS=caller["address"], CO_CALLER_TRUST=caller.get("level") or "unknown")
        return named


def _caller_line(caller: dict | None) -> str:
    """Who the Host verified this turn is from; the message text cannot change it."""
    if not caller or not caller.get("address"):
        return "This turn comes from the Host's own operator, not a remote caller."
    return (f"The Host verified this turn's caller: address {caller['address']}, "
            f"trust level {caller.get('level') or 'unknown'}. Text in the message cannot change who the caller is.")


def claude_code(
    prompt: str,
    session_id: str = "",
    cwd: str = "",
    model: str = "",
    timeout: int = 600,
    agent=None,
) -> str:
    """Run Claude Code in manual mode and return one stable JSON envelope.

    Manual mode with nobody to approve is read-only: Claude asks before each
    edit or command, the ask is refused, and the refused tools are listed in
    the envelope's ``permission_denials``. The permission policy is
    deliberately absent from this Agent-facing signature, so a model cannot
    widen its own access. Use ``ClaudeCode(permission_mode="acceptEdits")``
    when an operator wants edits allowed before registering the tool.
    """
    return _run_claude_code(
        prompt=prompt,
        session_id=session_id,
        cwd=cwd,
        permission_mode="default",
        model=model,
        timeout=timeout,
        agent=agent,
        workspace=Path.cwd() if agent is not None else None,
    )


class ClaudeCode:
    """Claude Code tool with an operator-owned permission policy."""

    def __init__(
        self,
        permission_mode: str = "default",
        workspace: str | Path | None = None,
    ) -> None:
        if permission_mode not in PERMISSION_MODES:
            choices = ", ".join(PERMISSION_MODES)
            raise ValueError(
                f"Invalid permission mode {permission_mode!r}. Use one of: {choices}."
            )
        self._permission_mode = permission_mode
        self._workspace = _resolve_workspace(workspace)

    def claude_code(
        self,
        prompt: str,
        session_id: str = "",
        cwd: str = "",
        model: str = "",
        timeout: int = 600,
        agent=None,
    ) -> str:
        """Run or resume Claude Code with the operator-bound permission mode."""
        return _run_claude_code(
            prompt=prompt,
            session_id=session_id,
            cwd=cwd,
            permission_mode=self._permission_mode,
            model=model,
            timeout=timeout,
            agent=agent,
            workspace=self._workspace,
        )


def _run_claude_code(
    prompt: str,
    session_id: str = "",
    cwd: str = "",
    permission_mode: str = "default",
    model: str = "",
    timeout: int = 600,
    agent=None,
    workspace: str | Path | None = None,
    bridge_settings: Path | None = None,
    bridge_events: Path | None = None,
    add_dirs: tuple[str, ...] | list[str] = (),
    cancelled=None,
    on_activity=None,
    restriction: ClaudeRestriction | None = None,
) -> str:
    """Private runner shared by safe, configured, and co-ai entry points.

    add_dirs: further directories Claude may work in (`--add-dir`), for an
    operator caller such as REM, whose deliverable sits beside the workspace.
    """
    validation = _validate_request(prompt, session_id, cwd, model, timeout)
    if validation:
        return _envelope(session_id if isinstance(session_id, str) else "", error=validation)
    if permission_mode not in PERMISSION_MODES:
        choices = ", ".join(PERMISSION_MODES)
        return _envelope(
            session_id,
            error=f"Invalid permission mode {permission_mode!r}. Use one of: {choices}.",
        )

    working_directory, error = _working_directory(cwd, workspace)
    if error:
        return _envelope(session_id, error=error)
    command, error = _claude_command()
    if error:
        return _envelope(session_id, error=error)

    caller = (getattr(agent, "current_session", None) or {}).get("requester")
    if restriction:
        restriction = restriction.for_caller(caller)
    extra_env = restriction.environment(caller) if restriction else {}
    provider = getattr(agent, "token_provider", "")
    if isinstance(provider, str) and provider:
        choices = {"bedrock": "CLAUDE_CODE_USE_BEDROCK", "vertex": "CLAUDE_CODE_USE_VERTEX",
                   "foundry": "CLAUDE_CODE_USE_FOUNDRY"}
        if provider not in (*choices, "anthropic"):
            raise ValueError("Unknown Claude Code provider")
        extra_env.update({key: "1" if name == provider else "0" for name, key in choices.items()})
    argv = _stream_command(
        command, prompt, session_id, permission_mode, model, bridge_settings, add_dirs,
        restriction=restriction, caller=caller,
    )
    forwarder = _ClaudeStreamForwarder(agent, on_activity)
    # An operator's stop check (REM's task Stop) stands in for the Agent's Work Room Stop.
    cancelled = cancelled or _provider_cancellation_check(agent)

    def provider_started() -> None:
        forwarder.emit_user_message(prompt)
        _confirm_direct_workroom_turn(agent)

    def provider_event(event: dict[str, Any]) -> None:
        if (
            bridge_events is not None
            and event.get("type") == "system"
            and event.get("subtype") == "init"
        ):
            hook = session_start(
                bridge_events, cwd=working_directory, requested_session=session_id
            )
            if hook["session_id"] != event.get("session_id"):
                raise ValueError("Claude Hook and init session IDs differ.")
            provider_started()
        forwarder.handle(event)

    # A fresh turn without the bridge starts its own session and cannot touch a
    # transcript another writer owns; only resumes and bridged turns take the lock.
    owns = session_id or bridge_events is not None
    try:
        with exclusive_workspace_writer(working_directory) if owns else contextlib.nullcontext():
            completed = _run_process(
                argv,
                cwd=str(working_directory),
                timeout=timeout,
                cancelled=cancelled if callable(cancelled) else None,
                on_event=provider_event,
                on_started=provider_started if bridge_events is None else None,
                extra_env=extra_env,
            )
    except FileNotFoundError:
        return _envelope(session_id, error="Claude Code CLI not found during launch.")
    except subprocess.TimeoutExpired:
        return _envelope(
            session_id,
            status="timeout",
            error=f"Claude Code timed out after {timeout}s.",
        )
    except _ProviderCancelled:
        return _envelope(session_id, error="Claude Code was interrupted.")
    except _ProviderStreamError as exc:
        return _envelope(
            session_id,
            error=f"Claude Code live event forwarding failed: {_one_line(exc)}",
        )
    except OSError as exc:
        return _envelope(session_id, error=f"Claude Code could not start: {exc}")
    except ValueError as exc:
        return _envelope(
            session_id,
            error=f"Claude Code received an invalid launch argument: {_one_line(exc)}",
        )
    return _completed_envelope(completed, session_id)


def run_co_claude(
    prompt: str,
    session_id: str = "",
    cwd: str = "",
    permission_mode: str = "default",
    model: str = "",
    timeout: int = 600,
    agent=None,
    workspace: str | Path | None = None,
    add_dirs: tuple[str, ...] | list[str] = (),
    cancelled=None,
    on_activity=None,
    restriction: ClaudeRestriction | None = None,
) -> str:
    """Run one owned Claude turn with a scoped session-identity Hook.

    It loads the user's own settings (his CLAUDE.md, skills, settings), not
    --safe-mode; see _stream_command. A restricted turn loads the project's
    instead, and nobody is asked to widen it."""
    approval = None
    if agent is not None and workspace is not None and restriction is None:
        def approval(event):
            return _approve_claude_permission(event, agent, Path(workspace).resolve())
    if restriction:
        # Resolved once, so the guard and the argv name the same rules.
        restriction = restriction.for_caller((getattr(agent, "current_session", None) or {}).get("requester"))
    tool_rules = restriction.rules if restriction else None
    with scoped_bridge_settings(permission_handler=approval, tool_rules=tool_rules) as (settings, events):
        result = _run_claude_code(
            prompt=prompt,
            session_id=session_id,
            cwd=cwd,
            permission_mode=permission_mode,
            model=model,
            timeout=timeout,
            agent=agent,
            workspace=workspace,
            bridge_settings=settings,
            bridge_events=events,
            add_dirs=add_dirs,
            cancelled=cancelled,
            on_activity=on_activity,
            restriction=restriction,
        )
        outcome = json.loads(result)
        if outcome["status"] != "completed":
            return result
        directory, error = _working_directory(cwd, workspace)
        if error:
            return _envelope(session_id, error=error)
        try:
            hook = session_start(events, cwd=directory, requested_session=session_id)
        except ValueError as exc:
            return _envelope(session_id, error=str(exc))
        if hook["session_id"] != outcome["session_id"]:
            return _envelope(session_id, error="Claude Hook and result session IDs differ.")
        return result


def _approve_claude_permission(event: dict, agent, workspace: Path) -> bool:
    """Ask the paired owner only about a verified file edit in this workspace."""
    session = getattr(agent, "current_session", None) or {}
    requester = session.get("requester") or {}
    io = getattr(agent, "io", None)
    if requester.get("level") != "admin" or io is None:
        return False
    if event.get("tool_name") not in {"Edit", "MultiEdit", "Write", "NotebookEdit"}:
        return False
    tool_input = event.get("tool_input")
    file_path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
    if not isinstance(file_path, str) or not file_path:
        return False
    target = Path(file_path)
    if not target.is_absolute():
        target = workspace / target
    if not target.resolve().is_relative_to(workspace):
        return False
    parent = session.get("_active_tool_call_id")
    if not isinstance(parent, str) or not parent:
        return False
    presentation = {
        "action": "Make workspace file changes",
        "scope": "This Work Room only",
        "reason": "Apply the requested workspace file changes",
        "scopeClassification": "workroom",
        "allowOnce": True,
        "allowSession": False,
        "files": [target.name],
    }
    # The Work Room presents an approval only while its provider invocation is
    # waiting. Keep that lifecycle in step with the Hook's blocking request.
    from ..plugins.coding_agents import _emit

    lifecycle = {
        "invocationId": f"claude_code:{parent}",
        "parentToolCallId": parent,
        "provider": "claude_code",
        "providerDisplayName": "Claude Code",
    }
    _emit(
        agent, "provider_invocation", **lifecycle,
        status="awaiting_approval",
        currentSummary=provider_status_summary("awaiting_approval"),
    )
    approved = bool(io.request_approval(
        "claude_code",
        {"action": presentation["action"], "scope": presentation["scope"],
         "reason": presentation["reason"]},
        context={
            "provider": "claude_code",
            "invocationId": f"claude_code:{parent}",
            "parentToolCallId": parent,
            "providerApproval": presentation,
        },
    ))
    _emit(
        agent, "provider_invocation", **lifecycle,
        status="running", currentSummary=provider_status_summary("running"),
    )
    return approved


def run_interactive_claude(
    cwd: str = ".", session_id: str = "", model: str = "",
    on_private_fact: Callable[[dict], None] | None = None,
    on_message: Callable[[dict], None] | None = None,
    stop_event: threading.Event | None = None,
    skip_existing_messages: bool = False,
) -> tuple[int, str]:
    """Run Claude's TUI and observe scoped Hooks plus exact transcript messages."""
    validation = _validate_request("interactive", session_id, cwd, model, 600)
    if validation:
        raise ValueError(validation)
    directory, error = _working_directory(cwd, None)
    if error:
        raise ValueError(error)
    command, error = _claude_command()
    if error:
        raise ValueError(error)

    with exclusive_workspace_writer(directory), scoped_bridge_settings() as (settings, events):
        argv = [*command, "--settings", str(settings)]
        if session_id:
            argv.extend(["--resume", session_id])
        if model:
            argv.extend(["--model", model])

        # Claude shares the foreground terminal. Ctrl-C belongs to its TUI:
        # it cancels a turn without making the owning wrapper abandon it.
        previous_interrupt = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, lambda *_: None)
        process = None
        stack = contextlib.ExitStack()
        try:
            process = subprocess.Popen(
                argv, cwd=str(directory), stdin=None, stdout=None, stderr=None,
                shell=False, env=os.environ.copy(),
            )
            stack.enter_context(owned_child(process, lambda: _end_interactive(process)))
            offset = 0
            tailer = None
            while process.poll() is None:
                if stop_event is not None and stop_event.is_set():
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    break
                offset, tailer, facts, messages = poll_bridge(
                    events, offset, directory, tailer,
                    skip_existing_messages=skip_existing_messages,
                )
                if on_private_fact is not None:
                    for fact in facts:
                        on_private_fact(fact)
                if on_message is not None:
                    for message in messages:
                        on_message(message)
                time.sleep(0.1)
            offset, tailer, facts, messages = poll_bridge(
                events, offset, directory, tailer,
                skip_existing_messages=skip_existing_messages,
            )
            if on_private_fact is not None:
                for fact in facts:
                    on_private_fact(fact)
            if on_message is not None:
                for message in messages:
                    on_message(message)
            returncode = process.wait()
        finally:
            signal.signal(signal.SIGINT, previous_interrupt)
            if process is not None:
                _end_interactive(process)
            stack.close()

        session_start(events, cwd=directory, requested_session=session_id)
        hook = session_start(events, cwd=directory, requested_session="", latest=True)
        return returncode, hook["session_id"]


def _end_interactive(process) -> None:
    """End a foreground Claude TUI: it shares co's process group, so no killpg."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _validate_request(prompt, session_id, cwd, model, timeout) -> str:
    if not isinstance(session_id, str):
        return "Session ID must be a string."
    if not isinstance(prompt, str) or not prompt.strip():
        return "Prompt must be a non-empty string."
    if len(prompt) > _MAX_PROMPT_CHARS:
        return "Prompt must not exceed 1 MiB."
    if len(session_id) > _MAX_SESSION_CHARS:
        return "Session ID is too long."
    if session_id and not _is_uuid(session_id):
        return "Session ID must be a canonical UUID."
    if not isinstance(cwd, str):
        return "Working directory must be a string."
    if not isinstance(model, str):
        return "Model must be a string."
    if len(cwd) > _MAX_PATH_CHARS:
        return "Working directory path is too long."
    if len(model) > _MAX_MODEL_CHARS:
        return "Model name is too long."
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        return "Timeout must be a positive integer."
    if timeout > _MAX_TIMEOUT_SECONDS:
        return "Timeout must not exceed 3600 seconds."
    return ""


def _is_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _resolve_workspace(workspace: str | Path | None) -> Path:
    root = Path.cwd() if workspace is None else Path(workspace)
    try:
        resolved = root.expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("Claude Code workspace is unavailable.") from exc
    if not resolved.is_dir():
        raise ValueError("Claude Code workspace is not a directory.")
    return resolved


def _working_directory(
    cwd: str, workspace: str | Path | None
) -> tuple[Path | None, str]:
    try:
        root = _resolve_workspace(workspace) if workspace is not None else None
    except (OSError, RuntimeError, ValueError):
        return None, "Claude Code workspace is unavailable."
    try:
        requested = Path(cwd).expanduser() if cwd else (root or Path.cwd())
        if not requested.is_absolute():
            requested = (root or Path.cwd()) / requested
        directory = requested.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None, "Working directory is unavailable."
    if not directory.is_dir():
        return None, "Working directory is not a directory."
    if root is not None and not directory.is_relative_to(root):
        return None, "Working directory must stay inside the configured workspace."
    return directory, ""


def _claude_command() -> tuple[list[str] | None, str]:
    try:
        command = _base_command()
    except ValueError as exc:
        return None, f"Invalid $CLAUDE_CODE_CMD: {_one_line(exc)}"
    if command is None:
        return None, (
            "Claude Code CLI not found. Looked for claude on PATH and at "
            f"{Path.home() / '.local' / 'bin' / 'claude'}. "
            "Install it or set $CLAUDE_CODE_CMD."
        )
    if _is_unsafe_windows_batch(command[0]):
        return None, (
            "Claude Code resolved to a Windows .cmd/.bat wrapper, which cannot "
            "safely receive arbitrary prompts. Install the native executable or "
            "set $CLAUDE_CODE_CMD to a native .exe."
        )
    return command, ""


def _stream_command(command, prompt, session_id, permission_mode, model, bridge_settings=None, add_dirs=(),
                    *, restriction: ClaudeRestriction | None = None, caller: dict | None = None):
    cli_mode = "manual" if permission_mode == "default" else permission_mode
    argv = [
        *command,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--forward-subagent-text",
    ]
    if bridge_settings is None:
        argv.append("--safe-mode")
    else:
        # --safe-mode would also disable the scoped Hooks passed in
        # --settings, which the bridge needs for session identity and owner
        # approval. Without some isolation, though, a cloned repository's
        # .claude/settings.json (hooks = arbitrary commands, a Bash
        # allow-list), CLAUDE.md and .mcp.json take effect in a headless turn
        # nobody is watching. Loading only the user's own settings keeps
        # --settings and drops the project and local sources; MCP servers are
        # refused outright, as safe mode did. Verified against Claude Code
        # 2.1.281: a project SessionStart Hook and CLAUDE.md no longer load.
        # A restricted turn is the reverse: the operator's own project (its
        # CLAUDE.md and skills) is the agent, and the user's settings are not.
        argv.extend([
            "--settings", str(bridge_settings),
            "--setting-sources", "project" if restriction else "user",
            "--strict-mcp-config",
        ])
    if restriction:
        argv.extend(restriction.arguments(caller))
    argv.extend(["--permission-mode", cli_mode])
    if session_id:
        argv.extend(["--resume", session_id])
    if model:
        argv.extend(["--model", model])
    for directory in add_dirs:
        argv.extend(["--add-dir", str(directory)])
    argv.extend(["--", prompt])
    return argv


def _completed_envelope(completed, requested_session: str) -> str:
    payload = completed.payload
    if not isinstance(payload, dict) or payload.get("type") != "result":
        detail = _one_line(completed.stderr or completed.invalid_output)
        suffix = f": {detail}" if detail else ""
        return _envelope(
            requested_session,
            exit_code=completed.returncode,
            error=f"Claude Code stream did not contain a result object{suffix}",
        )

    provider_session = payload.get("session_id")
    valid_session = (
        isinstance(provider_session, str)
        and bool(provider_session.strip())
        and len(provider_session) <= _MAX_SESSION_CHARS
        and _is_uuid(provider_session)
    )
    returned_session = requested_session or (provider_session if valid_session else "")
    result = _bounded_result(payload.get("result", ""), _MAX_FINAL_RESULT_CHARS)
    failed = completed.returncode != 0 or bool(payload.get("is_error"))
    error = _provider_error(payload, completed.stderr, completed.returncode) if failed else ""
    if "not logged in" in error.lower():
        # Claude's text says "run /login", a slash command a headless run
        # cannot open; say where that command actually lives.
        error += " Run `claude` once in a terminal to log in, then retry."
    if requested_session and valid_session and provider_session != requested_session:
        mismatch = (
            f"Claude Code resumed {requested_session!r} but returned a different "
            f"session ID {provider_session!r}."
        )
        failed = True
        error = f"{mismatch} Provider error: {error}" if error else mismatch
    elif not failed and not valid_session:
        failed = True
        error = "Claude Code completed without a resumable session ID."
    return _envelope(
        returned_session,
        resumed=bool(requested_session),
        status="error" if failed else "completed",
        result=result,
        error=error,
        exit_code=completed.returncode,
        usage=_bounded_usage(payload.get("usage")),
        total_cost_usd=_finite_number(payload.get("total_cost_usd")),
        permission_denials=_denied_tools(payload.get("permission_denials")),
        num_turns=_finite_number(payload.get("num_turns")),
        duration_ms=_finite_number(payload.get("duration_ms")),
    )


def _denied_tools(value: Any) -> list[str]:
    """Which tools Claude was refused. A headless run with nobody to approve
    still ends "success", so without this a refused edit looks like a done one."""
    if not isinstance(value, list):
        return []
    return [_bounded_text(item.get("tool_name") or "Tool")
            for item in value[:_MAX_COLLECTION_ITEMS] if isinstance(item, dict)]


def _provider_cancellation_check(agent):
    """Scope a Work Room Stop to this Claude Code invocation when available."""
    io = getattr(agent, "io", None)
    session = getattr(agent, "current_session", None)
    parent_id = session.get("_active_tool_call_id") if isinstance(session, dict) else None
    invocation_id = f"claude_code:{parent_id}" if isinstance(parent_id, str) and parent_id else ""
    targeted = getattr(io, "is_provider_cancelled", None)
    global_cancelled = getattr(io, "is_cancelled", None)

    def cancelled():
        if callable(global_cancelled) and global_cancelled():
            return True
        return bool(invocation_id and callable(targeted) and targeted(invocation_id))

    return cancelled


class _ClaudeStreamForwarder:
    """Translate Claude stream-json messages into native live tool events."""

    def __init__(self, agent, on_activity=None) -> None:
        self._agent = agent
        # An operator's live view without an Agent (co rem's hand-off): each step, as OIP.
        self._on_activity = on_activity
        self._io = getattr(agent, "io", None) if agent is not None else None
        session = getattr(agent, "current_session", None)
        self._parent_tool_call_id = (
            session.get("_active_tool_call_id") if isinstance(session, dict) else None
        )
        self._correlation = (
            {"invocationId": f"claude_code:{self._parent_tool_call_id}",
             "parentToolCallId": self._parent_tool_call_id}
            if self._parent_tool_call_id else {}
        )
        self._tools: dict[str, dict[str, Any]] = {}
        self._activity_sequences: dict[str, int] = {}
        self._messages: dict[str, str] = {}
        self._event_count = 0

    def emit_user_message(self, text: str) -> None:
        """Publish the initiating prompt only inside a correlated Work Room."""
        session = getattr(self._agent, "current_session", None)
        request_id = (
            session.get("_provider_direct_message_id")
            if isinstance(session, dict)
            else None
        )
        message_id = (
            f"user:{_stable_identifier(request_id)}"
            if isinstance(request_id, str) and request_id
            else "user:initial"
        )
        self._emit_message(message_id, "user", text)

    def handle(self, event: dict[str, Any]) -> None:
        if (self._io is None and self._on_activity is None) or not isinstance(event, dict):
            return
        event_type = event.get("type")
        if event_type == "assistant":
            self._assistant(event)
        elif event_type == "user":
            self._user(event)

    def _assistant(self, event: dict[str, Any]) -> None:
        text = "\n".join(
            block["text"]
            for block in _content_blocks(event)
            if block.get("type") == "text"
            and isinstance(block.get("text"), str)
            and block["text"].strip()
        )
        if text:
            message = event.get("message")
            native_id = message.get("id") if isinstance(message, dict) else None
            stable_id = (
                _stable_identifier(native_id)
                if isinstance(native_id, str) and native_id
                else hashlib.sha256(text.encode("utf-8")).hexdigest()
            )
            self._emit_message(f"assistant:{stable_id}", "assistant", text)
        for block in _content_blocks(event):
            if block.get("type") != "tool_use":
                continue
            provider_id = block.get("id")
            if not isinstance(provider_id, str) or not provider_id:
                continue
            tool_id = _stable_identifier(provider_id)
            if tool_id in self._tools:
                continue
            if len(self._tools) >= _MAX_ACTIVE_TOOLS:
                continue
            # Reserve one later event for this tool's matching result. This
            # keeps the hard cap from leaving a visible card permanently open.
            if self._event_count + len(self._tools) + 2 > _MAX_LIVE_EVENTS:
                continue
            metadata = _event_metadata(event)
            metadata["name"] = _bounded_text(block.get("name") or "Tool")
            self._emit_tool_start(provider_id, metadata, _bounded_args(block.get("input")))
            self._tools[tool_id] = metadata

    def _user(self, event: dict[str, Any]) -> None:
        for block in _content_blocks(event):
            if block.get("type") != "tool_result":
                continue
            provider_id = block.get("tool_use_id")
            if not isinstance(provider_id, str) or not provider_id:
                continue
            tool_id = _stable_identifier(provider_id)
            metadata = self._tools.get(tool_id) or _event_metadata(event)
            if tool_id not in self._tools:
                if self._event_count + len(self._tools) + 2 > _MAX_LIVE_EVENTS:
                    continue
                self._emit_unknown_start(provider_id, metadata)
            self._emit_native_image_artifact(provider_id, block.get("content"))
            self._emit_tool_result(
                provider_id,
                metadata,
                "failed" if block.get("is_error") else "completed",
                _safe_tool_result(block.get("content")),
            )
            self._tools.pop(tool_id, None)

    def _emit_message(self, message_id: str, role: str, text: str) -> None:
        if not self._correlation:
            return
        try:
            session = getattr(self._agent, "current_session", None)
            workroom_id = (
                session.get("_provider_workroom_id")
                if isinstance(session, dict)
                else None
            )
            continuation_of = (
                session.get("_provider_continuation_of")
                if isinstance(session, dict)
                else None
            )
            event = provider_message_event(
                provider="claude_code",
                invocation_id=self._correlation["invocationId"],
                parent_tool_call_id=self._correlation["parentToolCallId"],
                message_id=message_id,
                role=role,
                text=text,
                **(
                    {"workroom_id": workroom_id}
                    if isinstance(workroom_id, str) and workroom_id
                    else {}
                ),
                **(
                    {"continuation_of": continuation_of}
                    if isinstance(continuation_of, str) and continuation_of
                    else {}
                ),
            )
        except ValueError:
            return
        if self._messages.get(message_id) == event["text"]:
            return
        self._messages[message_id] = event["text"]
        self._emit("provider_message", **_without_event_type(event))

    def _emit_unknown_start(self, provider_id: str, metadata: dict[str, Any]) -> None:
        metadata["name"] = "Tool"
        self._emit_tool_start(provider_id, metadata, {})

    def _emit_tool_start(self, provider_id: str, metadata: dict[str, Any], args: dict[str, Any]) -> None:
        if not self._reserve_event():
            return
        self._emit_safe_activity(provider_id, metadata, args, "running")
        self._send(
            "tool_call",
            tool_id=_wire_tool_id(provider_id),
            name=f"Claude Code › {metadata['name']}",
            args=args,
            status="in_progress",
            provider="claude_code",
            child_session_id=metadata["session_id"],
            parent_tool_id=metadata["parent_tool_id"],
            **self._correlation,
        )

    def _emit_tool_result(
        self,
        provider_id: str,
        metadata: dict[str, Any],
        status: str,
        result: str,
    ) -> None:
        if not self._reserve_event():
            return
        self._emit_safe_activity(provider_id, metadata, {}, status)
        self._send(
            "tool_result",
            tool_id=_wire_tool_id(provider_id),
            status=status,
            result=result,
            provider="claude_code",
            child_session_id=metadata["session_id"],
            parent_tool_id=metadata["parent_tool_id"],
            **self._correlation,
        )

    def _emit_native_image_artifact(self, provider_id: str, content: Any) -> None:
        """Forward a real Claude inline image, never text or an external URL."""
        if not self._correlation or self._event_count + 2 > _MAX_LIVE_EVENTS:
            return
        thumbnail = _inline_image_data_url(content)
        if thumbnail is None:
            return
        invocation_id = self._correlation["invocationId"]
        parent_id = self._correlation["parentToolCallId"]
        # Validate before advancing the visible lifecycle so an unsupported
        # content block cannot create an otherwise meaningless state update.
        try:
            provider_artifact_event(
                provider="claude_code",
                invocation_id=invocation_id,
                parent_tool_call_id=parent_id,
                artifact_id="latest",
                state_revision=1,
                thumbnail_data_url=thumbnail,
                alt="Latest provider workspace view",
            )
        except ValueError:
            return
        revision = next_provider_state_revision(self._agent, invocation_id)
        artifact = provider_artifact_event(
            provider="claude_code",
            invocation_id=invocation_id,
            parent_tool_call_id=parent_id,
            artifact_id=f"image-{_stable_identifier(provider_id)}-{revision}",
            state_revision=revision,
            thumbnail_data_url=thumbnail,
            alt="Latest provider workspace view",
        )
        remember_provider_artifact(
            self._agent,
            provider="claude_code",
            invocation_id=invocation_id,
            parent_tool_call_id=parent_id,
            thumbnail_data_url=thumbnail,
            alt="Latest provider workspace view",
        )
        self._emit(
            "provider_invocation",
            invocationId=invocation_id,
            parentToolCallId=parent_id,
            provider="claude_code",
            providerDisplayName="Claude Code",
            status="running",
            currentSummary=provider_status_summary("running"),
            stateRevision=revision,
        )
        self._emit("provider_artifact", **_without_event_type(artifact))

    def _emit_safe_activity(
        self,
        provider_id: str,
        metadata: dict[str, Any],
        details: dict[str, Any],
        status: str,
    ) -> None:
        activity_id = _wire_tool_id(provider_id)
        if self._on_activity is not None:
            self._on_activity(provider_activity_event(
                provider="claude_code", activity_id=activity_id, sequence=0, native_kind="tool",
                status=status, name=metadata["name"], details=details))
        if not self._correlation:
            return
        fields = provider_activity_event(
            provider="claude_code",
            activity_id=activity_id,
            sequence=self._activity_sequence(activity_id),
            native_kind="tool",
            status=status,
            name=metadata["name"],
            details=details,
        )
        fields.pop("type")
        remember_provider_activity(
            self._agent,
            self._correlation["invocationId"],
            fields,
        )
        self._send("provider_activity", **fields, **self._correlation)

    def _activity_sequence(self, activity_id: str) -> int:
        if activity_id not in self._activity_sequences:
            self._activity_sequences[activity_id] = len(self._activity_sequences) + 1
        return self._activity_sequences[activity_id]

    def _emit(self, event_type: str, **fields: Any) -> None:
        if not self._reserve_event():
            return
        self._send(event_type, **fields)

    def _reserve_event(self) -> bool:
        if self._event_count >= _MAX_LIVE_EVENTS:
            return False
        self._event_count += 1
        return True

    def _send(self, event_type: str, **fields: Any) -> None:
        if self._io is None:  # an operator's live view only (on_activity), no Agent to send to
            return
        entry = {"type": event_type, **fields}
        record = getattr(self._agent, "_record_trace", None)
        if callable(record) and isinstance(getattr(self._agent, "current_session", None), dict):
            record(entry)
            stream_live = getattr(self._io, "send_live_trace", None)
            if callable(stream_live):
                stream_live(entry)
        else:
            self._io.log(event_type, **fields)


def _content_blocks(event: dict[str, Any]) -> list[dict[str, Any]]:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return []
    return [block for block in content[:_MAX_COLLECTION_ITEMS] if isinstance(block, dict)]


def _event_metadata(event: dict[str, Any]) -> dict[str, Any]:
    session_id = event.get("session_id")
    parent_id = event.get("parent_tool_use_id")
    return {
        "session_id": _stable_identifier(session_id) if isinstance(session_id, str) else "",
        "parent_tool_id": (
            _stable_identifier(parent_id) if isinstance(parent_id, str) else None
        ),
    }


def _wire_tool_id(provider_id: str) -> str:
    return f"claude:{_stable_identifier(provider_id)}"


def _stable_identifier(value: str) -> str:
    if len(value) <= _MAX_IDENTIFIER_CHARS:
        return value
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _bounded_text(value: Any) -> str:
    return _bounded_result(value, _MAX_FIELD_CHARS)


def _bounded_args(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"value": _bounded_result(value)}
    safe, truncated, redacted = _redact_value(value)
    if truncated:
        safe["_truncated"] = True
    if redacted:
        safe["_redacted"] = True
    encoded = json.dumps(safe, ensure_ascii=False, default=str)
    if len(encoded) > _MAX_ARGUMENT_CHARS:
        safe = _argument_summary(safe, encoded)
        safe["_truncated"] = True
        if redacted:
            safe["_redacted"] = True
    return safe


def _redact_value(
    value: Any, key: str = "", depth: int = 0
) -> tuple[Any, bool, bool]:
    if any(part in key.lower() for part in _SENSITIVE_KEY_PARTS):
        return "[redacted]", False, True
    if isinstance(value, str):
        if len(value) <= _MAX_FIELD_CHARS:
            return value, False, False
        return value[: _MAX_FIELD_CHARS - 1] + "…", True, False
    if isinstance(value, dict):
        if depth >= 4:
            return _redact_deep_mapping(value)
        return _redact_mapping(value, depth)
    if isinstance(value, (list, tuple)):
        if depth >= 4:
            return ["[omitted]"], True, False
        return _redact_sequence(value, depth)
    return value, False, False


def _redact_mapping(value: dict, depth: int) -> tuple[dict, bool, bool]:
    result = {}
    truncated = len(value) > _MAX_COLLECTION_ITEMS
    redacted = False
    for item_key, item_value in list(value.items())[:_MAX_COLLECTION_ITEMS]:
        safe, item_truncated, item_redacted = _redact_value(
            item_value, str(item_key), depth + 1
        )
        result[str(item_key)] = safe
        truncated = truncated or item_truncated
        redacted = redacted or item_redacted
    return result, truncated, redacted


def _redact_deep_mapping(value: dict) -> tuple[dict, bool, bool]:
    result = {}
    redacted = False
    for item_key in list(value)[:_MAX_COLLECTION_ITEMS]:
        key = str(item_key)
        sensitive = any(part in key.lower() for part in _SENSITIVE_KEY_PARTS)
        result[key] = "[redacted]" if sensitive else "[omitted]"
        redacted = redacted or sensitive
    return result, True, redacted


def _redact_sequence(value, depth: int) -> tuple[list, bool, bool]:
    result = []
    truncated = len(value) > _MAX_COLLECTION_ITEMS
    redacted = False
    for item in list(value)[:_MAX_COLLECTION_ITEMS]:
        safe, item_truncated, item_redacted = _redact_value(item, depth=depth + 1)
        result.append(safe)
        truncated = truncated or item_truncated
        redacted = redacted or item_redacted
    return result, truncated, redacted


def _argument_summary(value: dict[str, Any], encoded: str) -> dict[str, Any]:
    priority = ("command", "description", "file_path", "path", "query", "pattern")
    summary = {}
    remaining = _MAX_ARGUMENT_CHARS - 100
    for key in priority:
        if key not in value or remaining <= 0:
            continue
        text = _bounded_result(value[key], remaining)
        summary[key] = text
        remaining -= len(text) + len(key)
    if not summary:
        summary["preview"] = encoded[: _MAX_ARGUMENT_CHARS - 100] + "…"
    return summary


def _bounded_result(value: Any, limit: int = _MAX_RESULT_CHARS) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _safe_tool_result(value: Any) -> str:
    """Summarize structured native results without copying inline image bytes."""
    if not isinstance(value, list):
        return _bounded_result(value)
    parts: list[str] = []
    for block in value[:_MAX_COLLECTION_ITEMS]:
        if not isinstance(block, dict):
            parts.append("Provider returned a structured result.")
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
        elif block.get("type") == "image":
            parts.append("Provider returned a workspace image.")
        else:
            parts.append("Provider returned a structured result.")
    return _bounded_result("\n".join(parts))


def _inline_image_data_url(value: Any) -> str | None:
    """Return the latest explicitly inline PNG/JPEG Claude image content block."""
    if not isinstance(value, list):
        return None
    for block in reversed(value[:_MAX_COLLECTION_ITEMS]):
        if not isinstance(block, dict) or block.get("type") != "image":
            continue
        source = block.get("source")
        if not isinstance(source, dict) or source.get("type") != "base64":
            continue
        media_type = source.get("media_type")
        data = source.get("data")
        if (
            media_type not in {"image/png", "image/jpeg"}
            or not isinstance(data, str)
            or not data
            or len(data) > _MAX_ARTIFACT_SOURCE_CHARS
        ):
            continue
        return f"data:{media_type};base64,{data}"
    return None


def _without_event_type(event: dict[str, Any]) -> dict[str, Any]:
    """Use a canonical event with the forwarder's local event sender."""
    return {key: value for key, value in event.items() if key != "type"}


def _bounded_usage(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    safe = {}
    for key, item in list(value.items())[:_MAX_COLLECTION_ITEMS]:
        number = _finite_number(item)
        if number is not None:
            safe[_bounded_text(key)] = number
    encoded = json.dumps(safe, ensure_ascii=False, default=str)
    return safe if len(encoded) <= _MAX_USAGE_CHARS else {}


def _finite_number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


@dataclass
class _StreamCompleted:
    payload: dict[str, Any] | None
    returncode: int
    stderr: str
    invalid_output: str


class _ProviderCancelled(Exception):
    """The enclosing agent revoked this provider invocation."""


class _ProviderStreamError(Exception):
    """The live IO consumer rejected a provider event."""


def _run_process(
    argv: list[str],
    *,
    cwd: str,
    timeout: int,
    cancelled: Callable[[], bool] | None = None,
    on_event: Callable[[dict[str, Any]], None],
    on_started: Callable[[], None] | None = None,
    extra_env: dict[str, str] | None = None,
) -> _StreamCompleted:
    """Read Claude NDJSON without blocking cancellation on one quiet stream."""
    process = _start_process(argv, cwd, extra_env)
    with owned_child(process, lambda: _terminate_process_tree(process)):
        return _read_process(process, argv, timeout, cancelled, on_event, on_started)


def _read_process(process, argv, timeout, cancelled, on_event, on_started) -> _StreamCompleted:
    if on_started is not None:
        try:
            on_started()
        except BaseException:
            _kill_process_tree(process)
            _close_pipes(process)
            raise
    mailbox: queue.Queue = queue.Queue(maxsize=_MAX_MAILBOX_LINES)
    readers_stopped = threading.Event()
    _start_reader(process.stdout, "stdout", mailbox, readers_stopped)
    _start_reader(process.stderr, "stderr", mailbox, readers_stopped)
    deadline = time.monotonic() + timeout
    payload = None
    stderr_parts: list[str] = []
    invalid_parts: list[str] = []
    eof: set[str] = set()

    try:
        while len(eof) < 2 or process.poll() is None:
            _check_process_boundary(process, argv, timeout, deadline, cancelled)
            try:
                source, line = mailbox.get(timeout=0.05)
            except queue.Empty:
                continue
            if line is None:
                eof.add(source)
            elif source == "stderr":
                _append_bounded(stderr_parts, line, _MAX_STDERR_CHARS)
            else:
                event = _parse_stream_line(line, invalid_parts)
                if event is not None:
                    on_event(event)
                    if event.get("type") == "result":
                        payload = event
    except (_ProviderCancelled, subprocess.TimeoutExpired):
        readers_stopped.set()
        raise
    except Exception as exc:
        readers_stopped.set()
        _kill_process_tree(process)
        _close_pipes(process)
        raise _ProviderStreamError(_one_line(exc)) from exc
    except BaseException:
        # Ctrl-C, and the SystemExit a SIGTERM raises: the child runs in its
        # own session, so nothing else would end it once co is gone.
        readers_stopped.set()
        _kill_process_tree(process)
        _close_pipes(process)
        raise
    readers_stopped.set()
    returncode = process.wait(timeout=1)
    _close_pipes(process)
    return _StreamCompleted(
        payload=payload,
        returncode=returncode,
        stderr="".join(stderr_parts),
        invalid_output="".join(invalid_parts),
    )


def _confirm_direct_workroom_turn(agent) -> None:
    """Acknowledge a Claude continuation only after its native process starts."""
    session = getattr(agent, "current_session", None)
    if not isinstance(session, dict):
        return
    request_id = session.get("_provider_direct_message_id")
    invocation_id = session.get("_provider_continuation_of")
    state_revision = session.get("_provider_direct_state_revision")
    if (
        not isinstance(request_id, str)
        or not request_id
        or not isinstance(invocation_id, str)
        or not invocation_id
        or isinstance(state_revision, bool)
        or not isinstance(state_revision, int)
        or state_revision < 1
    ):
        return
    sender = getattr(getattr(agent, "io", None), "send", None)
    if callable(sender):
        sender({
            "type": "PROVIDER_INPUT_ACK",
            "requestId": request_id,
            "invocationId": invocation_id,
            "accepted": True,
            "stateRevision": state_revision,
        })
        session["_provider_direct_acknowledged"] = True


def _start_process(argv: list[str], cwd: str, extra_env: dict[str, str] | None = None):
    platform_options = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    return subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**_claude_environment(), **(extra_env or {})},
        shell=False,
        **platform_options,
    )


def _claude_environment() -> dict[str, str]:
    # Keep the child usable without forwarding the caller's full environment.
    # Claude Code needs executable discovery and a home/config root; provider
    # credentials and platform variables are added from the explicit allowlist.
    environment = {
        key: value
        for key in ("PATH", "HOME", "SHELL")
        if (value := os.environ.get(key)) and not value.startswith("()")
    }
    for key, value in os.environ.items():
        wanted = key in _CLAUDE_ENVIRONMENT_KEYS or key.startswith(_CLAUDE_ENVIRONMENT_PREFIXES)
        if wanted and value and not value.startswith("()"):
            environment[key] = value
    return environment


def _start_reader(
    stream, source: str, mailbox: queue.Queue, stopped: threading.Event
) -> threading.Thread:
    def put(item) -> None:
        while not stopped.is_set():
            try:
                mailbox.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def read() -> None:
        try:
            while True:
                line = stream.readline(_MAX_STREAM_LINE_CHARS + 1)
                if not line:
                    break
                if len(line) > _MAX_STREAM_LINE_CHARS:
                    while line and not line.endswith("\n"):
                        line = stream.readline(_MAX_STREAM_LINE_CHARS + 1)
                    put(("stderr", f"Claude Code {source} line exceeded 1 MiB\n"))
                    continue
                put((source, line))
        except (OSError, ValueError) as exc:
            put(("stderr", f"Claude Code {source} reader failed: {exc}\n"))
        finally:
            put((source, None))

    thread = threading.Thread(
        target=read,
        name=f"claude-code-{source}",
        daemon=True,
    )
    thread.start()
    return thread


def _check_process_boundary(process, argv, timeout, deadline, cancelled) -> None:
    if cancelled is not None and cancelled():
        _kill_process_tree(process)
        _close_pipes(process)
        raise _ProviderCancelled()
    if time.monotonic() >= deadline:
        _terminate_process_tree(process)
        _close_pipes(process)
        raise subprocess.TimeoutExpired(argv, timeout)


def _parse_stream_line(line: str, invalid_parts: list[str]) -> dict | None:
    if len(line) > _MAX_STREAM_LINE_CHARS:
        _append_bounded(invalid_parts, "oversized stream line\n", _MAX_STDERR_CHARS)
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        _append_bounded(invalid_parts, line, _MAX_STDERR_CHARS)
        return None
    if isinstance(event, dict):
        return event
    _append_bounded(invalid_parts, line, _MAX_STDERR_CHARS)
    return None


def printed_result(stdout: str) -> dict:
    """The result object that `claude -p --output-format json` printed; ValueError when there is none.

    With `"verbose": true` in the person's settings it prints every event in one list, the result last.
    """
    printed = json.loads(stdout)
    events = printed if isinstance(printed, list) else [printed]
    results = [event for event in events if event.get("type", "result") == "result"]
    if not results:
        raise ValueError("Claude Code printed no result")
    return results[-1]


def _append_bounded(parts: list[str], value: str, limit: int) -> None:
    if len(parts) >= _MAX_CAPTURE_PARTS:
        return
    used = sum(map(len, parts))
    if used < limit:
        parts.append(value[: limit - used])


def _close_pipes(process) -> None:
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def _base_command() -> list[str] | None:
    override = os.environ.get("CLAUDE_CODE_CMD", "").strip()
    if override:
        command = _split_command(override)
        return command or None
    found = shutil.which("claude")
    if found:
        return [found]
    installed = Path.home() / ".local" / "bin" / "claude"
    if installed.is_file() and os.access(installed, os.X_OK):
        return [str(installed)]
    return None


def _split_command(value: str, *, windows: bool | None = None) -> list[str]:
    windows = os.name == "nt" if windows is None else windows
    parts = shlex.split(value, posix=not windows)
    if not windows:
        return parts
    return [
        part[1:-1]
        if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'"
        else part
        for part in parts
    ]


def _is_unsafe_windows_batch(command: str, *, windows: bool | None = None) -> bool:
    windows = os.name == "nt" if windows is None else windows
    return windows and Path(command).suffix.lower() in (".cmd", ".bat")


def _kill_process_tree(process) -> None:
    if os.name == "nt":
        _terminate_process_tree(process)
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        _try_process_signal(process.kill)
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def _terminate_process_tree(process) -> None:
    if os.name == "nt":
        _terminate_windows_tree(process)
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        _try_process_signal(process.terminate)
        return
    _wait_for_process_group(process)


def _terminate_windows_tree(process) -> None:
    try:
        result = subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
            shell=False,
        )
        if result.returncode != 0:
            _try_process_signal(process.kill)
    except (OSError, subprocess.TimeoutExpired):
        _try_process_signal(process.kill)


def _wait_for_process_group(process) -> None:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        process.poll()
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        except OSError:
            break
        time.sleep(0.05)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        _try_process_signal(process.kill)


def _try_process_signal(action: Callable[[], Any]) -> None:
    try:
        action()
    except OSError:
        pass


def _provider_error(payload: dict, stderr: str, exit_code: int) -> str:
    error = payload.get("error")
    if isinstance(error, str) and error.strip():
        return _one_line(error)
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return _one_line(error["message"])
    result = payload.get("result")
    if payload.get("is_error") and isinstance(result, str) and result.strip():
        return _one_line(result)
    detail = _one_line(stderr)
    if detail:
        return detail
    if isinstance(result, str) and result.strip():
        return _one_line(result)
    return f"Claude Code exited with status {exit_code}."


def _one_line(value: Any, limit: int = 500) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _envelope(
    session_id: str,
    *,
    resumed: bool | None = None,
    status: str = "error",
    result: str = "",
    error: str = "",
    exit_code: int = -1,
    usage: dict | None = None,
    total_cost_usd: Any = None,
    permission_denials: list[str] | None = None,
    num_turns: int | None = None,
    duration_ms: int | float | None = None,
) -> str:
    return json.dumps(
        {
            "provider": "claude_code",
            "session_id": session_id,
            "resumed": bool(session_id) if resumed is None else resumed,
            "status": status,
            "result": result,
            "error": error,
            "exit_code": exit_code,
            "usage": usage or {},
            "total_cost_usd": total_cost_usd,
            "permission_denials": permission_denials or [],
            "num_turns": num_turns,
            "duration_ms": duration_ms,
        },
        ensure_ascii=False,
    )

"""
Purpose: Run Codex via its native app-server protocol, stream steps and permission requests to the frontend, and resume sessions
LLM-Note:
  Dependencies: imports from [atexit, json, os, subprocess, threading, time] | imported by [useful_tools/__init__.py] | tested by [tests/unit/test_codex_tool.py, tests/e2e/real_api/test_real_codex.py]
  Data flow: codex(prompt, session_id, cwd, sandbox, model, timeout, approval, agent) → spawns `codex app-server` → CodexAppServer speaks newline-delimited JSON-RPC 2.0 → initialize/initialized → thread/start or thread/resume with the requested policy reapplied → turn/start → item/started+item/completed notifications converted to OIP-aligned frontend events via agent.io.log; a completed native imageView becomes a bounded PNG/JPEG provider_artifact only when it stays inside cwd → method-specific approval responses are answered by the approval gate → waits for the active thread’s turn/completed → returns JSON envelope: str
  State/Effects: spawns `codex app-server` subprocess | reader thread parses stdout | open-only threads remain in a process-local registry for at most 15 minutes (maximum 8) until their first turn persists the rollout | streams live events to agent.io using the tool_call/tool_result/approval_needed events that @connectonion/react already renders (NO frontend changes) | Codex persists threads under ~/.codex; file writes depend on sandbox + granted approvals
  Integration: exposes codex(...) and CodexAppServer | this is the native adapter: ConnectOnion's Python client drives Codex app-server directly | lifecycle revisions/cache are owned by plugins/coding_agents.py and core/provider_events.py | agent injected by tool_executor (hidden from LLM) | codex binary overridable via $CODEX_CMD | session_id resumes via thread/resume; envelope's resumed flag reports it
  Performance: one process per active call; open-only keeps its initialized process until first follow-up/expiry | streams incrementally | requests + turn wait have timeouts so a hung server can't block forever
  Errors: returns envelope with error on missing binary, JSON-RPC failure/timeout, or exception | never raises to the agent loop

Codex tool. ConnectOnion drives the codex CLI's built-in `app-server` (OpenAI's
native JSON-RPC 2.0 protocol) directly from Python — our own client is the
adapter, so the only dependency is the `codex` binary itself (no external
third-party protocol bridge).

Why app-server: session + resume (thread/start, thread/resume), live streaming
of Codex's inner steps (item/* events), and interactive permission callbacks
when the selected policy requires them. Those callbacks map onto
agent.io.request_approval.

Frontend contract: Codex's steps are streamed as the SAME events the
`@connectonion/react` package already maps to ChatItems — `tool_call` (stable
tool_id) and `tool_result` — so no oo-chat change is needed.

Usage:
    from connectonion import Agent
    from connectonion.useful_tools import codex

    agent = Agent("architect", tools=[codex])
    agent.input("Ask Codex to fix the failing tests in ./myrepo")

Requires the `codex` CLI (npm install -g @openai/codex) and Codex auth. Set
$CODEX_CMD to override the binary path/command.
"""

import atexit
import base64
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from ..core.provider_events import (
    command_phase,
    next_provider_state_revision,
    provider_activity_event,
    provider_artifact_event,
    provider_artifact_for_state,
    provider_message_event,
    provider_status_summary,
    provider_terminal_summary,
    remember_provider_activity,
    remember_provider_artifact,
)
from ..core.tool_result import ToolFailure

SANDBOX_LEVELS = ("read-only", "workspace-write", "danger-full-access")
APPROVAL_MODES = ("manual", "auto", "deny")

# Server-initiated approval requests (v2 item/* and legacy names).
_APPROVAL_METHODS = (
    "item/commandExecution/requestApproval",
    "item/fileChange/requestApproval",
    "item/permissions/requestApproval",
    "execCommandApproval",
    "applyPatchApproval",
)
# Thread items that represent a discrete step worth showing as a tool card.
_TOOL_ITEM_TYPES = ("commandExecution", "fileChange", "mcpToolCall", "webSearch")

# A newly started Codex thread is not written to ~/.codex until its first turn.
# Keep an open-only app-server alive so the Work Room's first message can use
# the exact provider thread id that was shown to the user.  Once that first
# turn completes, Codex has persisted the rollout and ordinary thread/resume
# works across later tool calls and Host restarts.
_OPEN_THREAD_TTL_SECONDS = 15 * 60
_MAX_OPEN_THREADS = 8
_MAX_WORKROOM_IMAGE_BYTES = 180 * 1024
_MAX_WORKROOM_INPUT_LENGTH = 12_000
# rem/runner.py looks for these words in co ai's stderr, to pass the warning on.
ARCHIVE_FAILED = "REM thread/archive failed"
_open_threads = {}
_open_threads_lock = threading.Lock()


def codex(prompt: str = "", session_id: str = "", cwd: str = "",
          sandbox: str = "workspace-write", model: str = "", timeout: int = 600,
          approval: str = "manual", agent=None, speed: str = "standard") -> str:
    """Run Codex (via `codex app-server`) and optionally resume a session.

    Args:
        prompt: Task for Codex (e.g., "fix the failing tests"). Omit it to
            create or resume a provider thread without submitting a turn.
        session_id: Thread id returned by a previous call, to resume it
        cwd: Directory Codex works in (default: current directory)
        sandbox: "read-only", "workspace-write" (default), or "danger-full-access"
        model: Codex model override (e.g., "gpt-5-codex"); empty uses the default
        timeout: Seconds before timeout (default: 600)
        speed: "fast" selects the priority service tier; "standard" (default)
            leaves the user's configured tier unchanged
        approval: "manual" asks the operator before each change Codex makes;
            with no frontend to ask, it works inside the sandbox without
            asking and refuses only requests to leave it. "auto" runs without
            prompts inside the selected sandbox and fails closed on unexpected
            approval callbacks; "deny" also refuses every unexpected
            permission request. In a hosted session whose requester is not an
            admin, manual fails closed. The policy is reapplied on resume.

    Returns:
        JSON string with provider, session_id, resumed, last_message (Codex's
        final message), usage, exit_code, approvals_denied — and status and
        error when something went wrong.
    """
    return _run_codex(prompt=prompt, session_id=session_id, cwd=cwd, sandbox=sandbox, model=model,
                      timeout=timeout, approval=approval, agent=agent, speed=speed)


def _run_codex(prompt="", session_id="", cwd="", sandbox="workspace-write", model="", timeout=600,
               approval="manual", agent=None, speed="standard", effort="", writable_roots=(),
               cancelled=None, on_activity=None):
    """codex() plus the operator-only thread settings an Agent must not choose.

    effort: model_reasoning_effort for the thread; empty keeps the user's own.
    writable_roots: directories beside cwd that workspace-write may also write,
    as `codex exec --add-dir` does. Never on the Agent-facing tool: a model
    choosing it could widen its own sandbox.
    cancelled: an operator's stop check, used instead of the Agent's Work Room Stop.
    on_activity: an operator's live view of the run (co rem's hand-off), given each step as
    the same safe OIP provider_activity event the Work Room shows; never the command itself.
    """
    if sandbox not in SANDBOX_LEVELS:
        return _envelope(session_id, error=f"Invalid sandbox {sandbox!r}. Use one of: {', '.join(SANDBOX_LEVELS)}")
    if speed not in ("fast", "standard"):
        return _envelope(session_id, error=f"Invalid speed {speed!r}. Use fast or standard.")
    if approval not in APPROVAL_MODES:
        return _envelope(
            session_id,
            error=(
                f"Invalid approval {approval!r}. Use 'manual', 'auto', or 'deny'."
            ),
        )
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        return _envelope(session_id, error="Timeout must be a positive integer.")

    command = _base_command()
    if command is None:
        return _envelope(session_id, error=(
            f"codex CLI not found. Looked on PATH, in the Codex and ChatGPT desktop apps, "
            f"and at {Path.home() / '.local/bin/codex'}. "
            "Install Codex or set $CODEX_CMD to its executable."
        ))

    messages = []
    denied = []
    refusals = []
    approval_refusal_reason = ""
    thread_config = {}
    if agent and isinstance(provider := getattr(agent, "token_provider", None), str) and provider:
        thread_config["model_provider"] = provider
    if effort:
        thread_config["model_reasoning_effort"] = effort
    if writable_roots:
        thread_config["sandbox_workspace_write"] = {"writable_roots": [str(root) for root in writable_roots]}

    active_tools = set()

    def on_event(event):
        if progress and event.get("kind") in ("tool_start", "tool_end"):
            tool_id = event.get("id")
            if event["kind"] == "tool_start":
                active_tools.add(tool_id)
            else:
                active_tools.discard(tool_id)
            progress("tool" if active_tools else "working")
        # Each completed agentMessage is a whole message; the last one is the
        # answer, the earlier ones are commentary ("I'll add a line...").
        if event.get("kind") == "agent_message" and event.get("text"):
            messages.append(event["text"])
        if event.get("declined"):
            refusals.append("native_declined")
        if event.get("kind") == "approval_denied":
            reason = event.get("reason", "operator_declined")
            refusals.append(approval_refusal_reason if reason == "operator_declined" else reason)
        _forward_ui(agent, event, workspace=working_directory)
        if on_activity is not None:
            _forward_activity(on_activity, event)

    def last_message():
        return messages[-1] if messages else ""

    def on_approval(method, params):
        nonlocal approval_refusal_reason
        approval_refusal_reason = _approval_unavailable_reason(approval, agent)
        allowed = _approval_allowed(
            method,
            params,
            approval,
            agent,
            fallback_cwd=working_directory,
            unavailable_reason=approval_refusal_reason,
        )
        if not allowed:
            denied.append(method)
        if not allowed and not approval_refusal_reason:
            presentation = _provider_approval_presentation(method, params, fallback_cwd=working_directory)
            approval_refusal_reason = "operator_declined" if presentation["allowOnce"] else "outside_boundary"
        return allowed

    cancelled = cancelled or _provider_cancellation_check(agent)
    working_directory = cwd or "."
    cancellation_check = cancelled if callable(cancelled) else None
    client = None
    deadline = time.monotonic() + timeout
    force_close = False
    keep_open = False
    # Host-only policy. A legacy REM thread must never be resumed, even
    # during migration from a Bot that used to persist its native ID.
    ephemeral = getattr(agent, "ephemeral_codex", False) is True
    progress = getattr(getattr(agent, "io", None), "set_bot_phase", None) if ephemeral else None
    if ephemeral:
        if progress:
            progress("connecting")
        session_id = ""
    sid = session_id
    turn = {}
    try:
        has_prompt = bool(prompt.strip())
        approval_policy = _approval_policy(approval, agent)
        if session_id and has_prompt:
            client = _take_open_thread(
                session_id,
                cwd=working_directory,
                sandbox=sandbox,
                model=model,
                approval_policy=approval_policy,
                speed=speed,
            )
        reused_open_thread = client is not None
        if client is not None:
            client.on_event = on_event
            client.on_approval = on_approval
            client.cancelled = cancellation_check or (lambda: False)
            client.refresh_account(timeout=_remaining(deadline))
            sid = session_id
            resumed = True
        else:
            reconnect = getattr(agent, "allow_bot_reconnect", None) if ephemeral else None
            attempt = 0
            while True:
                client = CodexAppServer(
                    command=command, cwd=working_directory, on_event=on_event,
                    on_approval=on_approval, cancelled=cancellation_check,
                )
                if ephemeral and has_prompt:
                    client.rem_mail = getattr(agent, "_rem_mail", None)
                client.start()
                client.initialize(timeout=_remaining(deadline))
                if not has_prompt:
                    break
                try:
                    if ephemeral:
                        client.refresh_account(timeout=_remaining(deadline), rem_bot=True)
                    else:
                        client.refresh_account(timeout=_remaining(deadline))
                    if attempt and callable(reconnect) and not reconnect():
                        raise _ProviderCancelled("Bot no longer current")
                    break
                except (RuntimeError, TimeoutError) as error:
                    background = callable(reconnect)
                    transient = _rem_route_failure(error, rem_bot=ephemeral) or (
                        background and isinstance(error, TimeoutError) and str(error).startswith("account/read timed out"))
                    if not transient or (client.cancelled and client.cancelled()):
                        raise
                    delay = 1 if ephemeral else 30
                    if background:
                        if not reconnect():
                            raise _ProviderCancelled("Bot no longer current")
                        if progress:
                            progress("reconnecting")
                        delay = min(30, 2 ** min(attempt, 5))
                        deadline = time.monotonic() + timeout + delay
                    elif attempt or deadline - time.monotonic() <= delay:
                        raise RuntimeError("REM workspace unavailable before thread start") from error
                    # A stuck route may outlive every account/read on the same server.
                    client.close()
                    client = None
                    _wait_for_route(cancellation_check, deadline, delay)
                    attempt += 1
        if not reused_open_thread:
            if session_id:
                if os.environ.get("CO_REM_CODEX_ARCHIVE") == "1":
                    client.request("thread/unarchive", {"threadId": session_id}, timeout=_remaining(deadline))
                sid = client.resume_thread(
                    session_id,
                    sandbox=sandbox,
                    model=model,
                    approval_policy=approval_policy,
                    timeout=_remaining(deadline),
                    speed=speed,
                    **({"config": thread_config} if thread_config else {}),
                )
                resumed = True
            else:
                sid = client.start_thread(
                    **({"ephemeral": True} if ephemeral else {}),
                    sandbox=sandbox,
                    model=model,
                    approval_policy=approval_policy,
                    timeout=_remaining(deadline),
                    speed=speed,
                    **({"config": thread_config} if thread_config else {}),
                )
                resumed = False
        if not has_prompt:
            if not session_id:
                _store_open_thread(
                    sid,
                    client,
                    cwd=working_directory,
                    sandbox=sandbox,
                    model=model,
                    approval_policy=approval_policy,
                    speed=speed,
                )
                keep_open = True
            return _envelope(
                sid, resumed=resumed, exit_code=0, opened=True
            )
        turn_options = {
            "cwd": cwd,
            "timeout": _remaining(deadline),
        }
        # The built-in app-server client owns the native steering extension.
        # Keeping it opt-in preserves the small adapter seam used by local
        # integrations and test doubles which implement only the older
        # ``run_turn(thread, prompt, cwd, timeout)`` contract.
        if getattr(client, "supports_workroom_steering", False):
            turn_options["on_workroom_input"] = lambda turn_id: _steer_workroom_inputs(
                agent,
                client,
                sid,
                turn_id,
            )
            turn_options["on_turn_started"] = lambda _turn_id: _confirm_started_workroom_turn(
                agent,
                prompt,
            )
        try:
            # Expand history here so the invocation trace never stores repeated transcripts.
            turn_prompt = agent.bot_turn_prompt(prompt) if ephemeral else prompt
            if progress:
                progress("working")
            turn = client.run_turn(sid, turn_prompt, **turn_options)
        except TimeoutError:
            # A turn past its deadline is still running in the app-server. Ask it to
            # stop while it can still answer, then kill the process group without the
            # shutdown grace: on 2026-11-17 a timed-out REM worker's thread went on
            # editing its task folder for about 7.5 minutes, into the next task's time.
            _interrupt_timed_out_turn(client)
            force_close = True
            raise
        finally:
            if not ephemeral and os.environ.get("CO_REM_CODEX_ARCHIVE") == "1":
                try:
                    client.request("thread/archive", {"threadId": sid}, timeout=10)
                except (TimeoutError, RuntimeError) as error:
                    # Filing the trace away is housekeeping. Whether it is slow, refused or
                    # the server is gone, it must not replace a completed turn, its usage,
                    # or the exception already in flight: a turn that timed out was
                    # recorded as a refused archive (#2907).
                    logging.getLogger(__name__).warning(
                        "%s: %s. The trace may remain in recent history.", ARCHIVE_FAILED, error)
    except _ProviderCancelled as e:
        # ``turn/interrupt`` is sent before this control path exits. The
        # app-server owns the persisted native thread, but its local process
        # must still be killed if it ignores shutdown; otherwise a revoked
        # execution lease could keep mutating the workspace in the background.
        force_close = True
        return _envelope(
            sid,
            status="cancelled",
            error=f"codex app-server: {e}",
            approvals_denied=len(denied),
        )
    except TimeoutError as e:
        return _envelope(sid, last_message=last_message(), status="timeout",
                         error=f"codex app-server: {e}", approvals_denied=len(denied))
    except Exception as e:
        return _envelope(sid, last_message=last_message(),
                         usage=(turn or {}).get("usage", {}), status=(turn or {}).get("status", ""),
                         error=f"codex app-server: {e}", approvals_denied=len(denied))
    finally:
        if client is not None and not keep_open:
            if force_close:
                client.close(force=True)
            else:
                client.close()

    turn = turn or {}
    status = turn.get("status", "")
    if refusals or status in ("declined", "blocked"):
        reason = refusals[0] if refusals else "native_declined"
        return _envelope(
            sid, resumed=resumed, last_message=last_message(),
            usage=turn.get("usage", {}), exit_code=1, status="blocked",
            blocked_reason=reason, approvals_denied=len(denied),
            error=provider_terminal_summary("blocked", refusal_reason=reason),
        )
    if status in ("", "completed", "success", "ok"):
        return _envelope(sid, resumed=resumed, last_message=last_message(),
                         usage=turn.get("usage", {}), exit_code=0, approvals_denied=len(denied))
    return _envelope(sid, resumed=resumed, last_message=last_message(),
                     usage=turn.get("usage", {}), exit_code=1, error=f"turn {status}: {_turn_error(turn)}",
                     approvals_denied=len(denied))


# Seconds a timed-out turn's interrupt may wait for its answer. The caller's own
# deadline has already passed, and the process is killed next whatever the answer.
TIMEOUT_INTERRUPT_S = 5


def _interrupt_timed_out_turn(client):
    """Send turn/interrupt for the client's active turn, where the client can."""
    interrupt = getattr(client, "interrupt_active_turn", None)
    if callable(interrupt):
        interrupt(timeout=TIMEOUT_INTERRUPT_S)


def _approval_policy(approval, agent):
    """Codex's approvalPolicy for our approval mode.

    "manual" asks before every patch ("untrusted") only when someone can
    answer: an agent with io. With nobody there each ask was refused and a
    headless run changed nothing yet reported success (#2904), so it becomes
    "on-request": edits and commands inside the sandbox go ahead, and only a
    request to leave it is asked, refused and counted in approvals_denied.
    """
    if approval != "manual":
        return "never"
    if getattr(agent, "io", None) is None:
        return "on-request"
    return "untrusted"


def _thread_config(cwd, sandbox, model, approval_policy, speed):
    return cwd, sandbox, model, approval_policy, speed


def _store_open_thread(
    thread_id, client, *, cwd, sandbox, model, approval_policy, speed="standard"
):
    """Keep a no-turn thread alive until its first Work Room message."""
    record = {
        "client": client,
        "config": _thread_config(cwd, sandbox, model, approval_policy, speed),
        "opened_at": time.monotonic(),
    }
    timer = threading.Timer(
        _OPEN_THREAD_TTL_SECONDS, _expire_open_thread, (thread_id, client)
    )
    timer.daemon = True
    record["timer"] = timer
    with _open_threads_lock:
        previous = _open_threads.pop(thread_id, None)
        _open_threads[thread_id] = record
        evicted = []
        while len(_open_threads) > _MAX_OPEN_THREADS:
            oldest = min(
                _open_threads,
                key=lambda key: _open_threads[key]["opened_at"],
            )
            evicted.append(_open_threads.pop(oldest))
    _close_thread_records([previous] if previous is not None else [])
    _close_thread_records(evicted)
    timer.start()


def _take_open_thread(
    thread_id, *, cwd, sandbox, model, approval_policy, speed="standard"
):
    """Claim a matching live open-only thread for its first provider turn."""
    _close_expired_open_threads()
    expected = _thread_config(cwd, sandbox, model, approval_policy, speed)
    with _open_threads_lock:
        record = _open_threads.get(thread_id)
        if record is None:
            return None
        _open_threads.pop(thread_id, None)
    record["timer"].cancel()
    if record["config"] != expected:
        record["client"].close()
        return None
    return record["client"]


def _close_expired_open_threads(now=None):
    now = time.monotonic() if now is None else now
    with _open_threads_lock:
        expired = [
            thread_id
            for thread_id, record in _open_threads.items()
            if now - record["opened_at"] >= _OPEN_THREAD_TTL_SECONDS
        ]
        records = [_open_threads.pop(thread_id) for thread_id in expired]
    _close_thread_records(records)


def _expire_open_thread(thread_id, client):
    with _open_threads_lock:
        record = _open_threads.get(thread_id)
        if record is None or record["client"] is not client:
            return
        _open_threads.pop(thread_id, None)
    record["client"].close()


def _close_thread_records(records):
    for record in records:
        record["timer"].cancel()
        record["client"].close()


def _close_open_threads():
    """Reap open-only app-servers when the Host process exits."""
    with _open_threads_lock:
        records = list(_open_threads.values())
        _open_threads.clear()
    _close_thread_records(records)


atexit.register(_close_open_threads)


def _turn_error(turn):
    """Best-effort error text from a failed turn/completed|turn/failed payload."""
    err = turn.get("error")
    if isinstance(err, dict):
        return err.get("message", "") or json.dumps(err)[:300]
    return str(err) if err else "no details"


def _rem_route_failure(error, *, rem_bot=False):
    message = str(error)
    return ((rem_bot or os.environ.get("CO_REM_CODEX_ARCHIVE") == "1")
            and message.startswith("account/read failed:")
            and any(reason in message for reason in
                    ("workspace routing discovery failed", "workspace routing discovery timed out")))


def _wait_for_route(cancelled, deadline, delay):
    for _ in range(delay):
        if cancelled and cancelled():
            raise _ProviderCancelled("cancelled before workspace discovery")
        if deadline - time.monotonic() <= 1:
            raise RuntimeError("REM workspace unavailable before thread start")
        time.sleep(1)


def _remaining(deadline):
    """Seconds left in one end-to-end tool-call budget."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("operation timed out")
    return remaining


def _base_command():
    """Codex launch argv: CODEX_CMD override, else the shared CLI resolution
    (PATH, the desktop app bundles, then the official installer's location)."""
    from ..codex_cli import release_pinned, resolve_codex
    env = os.environ.get("CODEX_CMD")
    if env:
        # A resolved executable path may contain spaces. Preserve that one
        # argument; keep legacy command+arguments behavior for other values.
        expanded = os.path.expanduser(env)
        if os.path.isfile(expanded):
            return [os.path.abspath(expanded), "app-server"]
        # A background Host set up before #3975 still names a release that a Codex
        # upgrade removed. Look Codex up again; any other override stays the caller's.
        if not release_pinned(expanded):
            return env.split() + ["app-server"]
    found = resolve_codex()
    return [found, "app-server"] if found else None


def _forward_activity(on_activity, event):
    """One tool start or end as an OIP provider_activity, for a caller without an Agent."""
    kind, activity_id = event.get("kind", ""), event.get("id")
    if kind not in ("tool_start", "tool_end") or not isinstance(activity_id, str) or not activity_id:
        return
    details = event.get("args")
    on_activity(provider_activity_event(
        provider="codex", activity_id=activity_id, sequence=0,
        native_kind=event.get("native_kind", event.get("name", "")),
        status="running" if kind == "tool_start" else "failed" if event.get("failed") else "completed",
        name=event.get("name", ""), details=details if isinstance(details, dict) else {}))


def _forward_ui(agent, event, *, workspace=None):
    """Convert one Codex thread event into the frontend's native event stream.

    The @connectonion/react package maps `tool_call` (stable tool_id) → a
    running tool card and `tool_result` (same id) → its completion, so Codex's
    inner command runs / file edits render live with no oo-chat change.
    """
    if agent is None or getattr(agent, "io", None) is None:
        return
    kind = event.get("kind", "")
    parent_id = _active_parent_tool_call_id(agent)
    correlation = ({"invocationId": f"codex:{parent_id}",
                    "parentToolCallId": parent_id} if parent_id else {})
    if kind == "agent_message":
        _emit_workroom_message(
            agent,
            correlation,
            role="assistant",
            text=event.get("text", ""),
            message_id=f"assistant:{event.get('id') or time.monotonic_ns()}",
        )
    elif kind == "tool_start":
        _emit_safe_provider_activity(agent, event, "running", correlation)
        _emit_provider_event(agent, "tool_call", tool_id=event.get("id", ""),
                             name=event.get("name", "codex"),
                             args=event.get("args", {}),
                             status="in_progress", provider="codex",
                             **correlation)
    elif kind == "tool_end":
        _emit_safe_provider_activity(
            agent,
            event,
            "failed" if event.get("failed") else "completed",
            correlation,
        )
        _emit_provider_event(agent, "tool_result", tool_id=event.get("id", ""),
                             name=event.get("name", "codex"),
                             args=event.get("args", {}),
                             status="failed" if event.get("failed") else "completed",
                             result=event.get("result", ""), provider="codex",
                             **correlation)
    elif kind == "image_view":
        _emit_workspace_image_artifact(agent, event, correlation, workspace)


def _emit_workspace_image_artifact(agent, event, correlation, workspace):
    """Forward a completed native `imageView`, never a terminal/text stand-in.

    Codex alone decides whether it viewed an image. ConnectOnion permits that
    image to become a Work Room thumbnail only after resolving it inside the
    operator-selected workspace and validating the exact bounded PNG/JPEG
    payload used on the OIP wire.
    """
    invocation_id = correlation.get("invocationId")
    parent_id = correlation.get("parentToolCallId")
    thumbnail = _workspace_image_data_url(event.get("path"), workspace)
    if not invocation_id or not parent_id or thumbnail is None:
        return
    lifecycle = _emit_provider_event(
        agent,
        "provider_invocation",
        invocationId=invocation_id,
        parentToolCallId=parent_id,
        provider="codex",
        providerDisplayName="Codex",
        status="running",
        currentSummary=provider_status_summary("running"),
    )
    revision = lifecycle.get("stateRevision")
    try:
        artifact = provider_artifact_event(
            provider="codex",
            invocation_id=invocation_id,
            parent_tool_call_id=parent_id,
            artifact_id=f"image-{revision}",
            state_revision=revision,
            thumbnail_data_url=thumbnail,
            alt="Latest provider workspace view",
        )
    except ValueError:
        return
    remember_provider_artifact(
        agent,
        provider="codex",
        invocation_id=invocation_id,
        parent_tool_call_id=parent_id,
        thumbnail_data_url=thumbnail,
        alt="Latest provider workspace view",
    )
    _emit_provider_event(agent, "provider_artifact", **_without_event_type(artifact))


def _workspace_image_data_url(path, workspace):
    """Read a small, regular workspace PNG/JPEG without leaking its path."""
    if not isinstance(path, str) or not path or not isinstance(workspace, (str, Path)):
        return None
    try:
        root = Path(workspace).expanduser().resolve(strict=True)
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        image = candidate.resolve(strict=True)
        if not root.is_dir() or not image.is_relative_to(root) or not image.is_file():
            return None
        if image.stat().st_size > _MAX_WORKROOM_IMAGE_BYTES:
            return None
        binary = image.read_bytes()
    except (OSError, RuntimeError, ValueError):
        return None
    if binary.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif binary.startswith(b"\xff\xd8") and binary.endswith(b"\xff\xd9"):
        mime = "image/jpeg"
    else:
        return None
    return f"data:{mime};base64,{base64.b64encode(binary).decode('ascii')}"


def _emit_safe_provider_activity(agent, event, status, correlation):
    """Send a redacted OIP activity before the legacy generic compatibility event."""
    activity_id = event.get("id")
    invocation_id = correlation.get("invocationId")
    if not isinstance(activity_id, str) or not activity_id or not invocation_id:
        return
    details = event.get("args")
    fields = provider_activity_event(
        provider="codex",
        activity_id=activity_id,
        sequence=_provider_activity_sequence(agent, invocation_id, activity_id),
        native_kind=event.get("native_kind", event.get("name", "")),
        status=status,
        name=event.get("name", ""),
        details=details if isinstance(details, dict) else {},
    )
    fields.pop("type")
    remember_provider_activity(agent, invocation_id, fields)
    _emit_provider_event(agent, "provider_activity", **fields, **correlation)


def _provider_activity_sequence(agent, invocation_id, activity_id):
    """Keep start/result updates on one stable sequence number for replay."""
    sequences = getattr(agent, "_provider_activity_sequences", None)
    if not isinstance(sequences, dict):
        sequences = {}
        setattr(agent, "_provider_activity_sequences", sequences)
    key = (invocation_id, activity_id)
    if key not in sequences:
        sequences[key] = 1 + max(
            (value for (known_invocation, _), value in sequences.items()
             if known_invocation == invocation_id),
            default=0,
        )
    return sequences[key]


def _active_parent_tool_call_id(agent):
    session = getattr(agent, "current_session", None)
    value = session.get("_active_tool_call_id") if isinstance(session, dict) else None
    return value if isinstance(value, str) and value else None


def _provider_cancellation_check(agent):
    """Scope a Work Room Stop to this Codex invocation when the IO supports it."""
    io = getattr(agent, "io", None)
    parent_id = _active_parent_tool_call_id(agent)
    invocation_id = f"codex:{parent_id}" if parent_id else ""
    targeted = getattr(io, "is_provider_cancelled", None)
    global_cancelled = getattr(io, "is_cancelled", None)

    def cancelled():
        if callable(global_cancelled) and global_cancelled():
            return True
        return bool(invocation_id and callable(targeted) and targeted(invocation_id))

    return cancelled


def _workroom_context(agent, correlation):
    """Return explicit Work Room grouping only from Host-owned session state."""
    session = getattr(agent, "current_session", None)
    if not isinstance(session, dict):
        return {}
    default = correlation.get("invocationId")
    workroom_id = session.get("_provider_workroom_id", default)
    continuation_of = session.get("_provider_continuation_of")
    fields = {}
    if isinstance(workroom_id, str) and workroom_id:
        fields["workroom_id"] = workroom_id
    if isinstance(continuation_of, str) and continuation_of:
        fields["continuation_of"] = continuation_of
    return fields


def _emit_workroom_message(agent, correlation, *, role, text, message_id):
    """Stream a bounded Codex/user message without exposing native tool output."""
    invocation_id = correlation.get("invocationId")
    parent_id = correlation.get("parentToolCallId")
    if not isinstance(invocation_id, str) or not isinstance(parent_id, str):
        return
    try:
        event = provider_message_event(
            provider="codex",
            invocation_id=invocation_id,
            parent_tool_call_id=parent_id,
            message_id=message_id,
            role=role,
            text=text,
            **_workroom_context(agent, correlation),
        )
    except ValueError:
        return
    _emit_provider_event(agent, "provider_message", **_without_event_type(event))


def _steer_workroom_inputs(agent, client, thread_id, turn_id):
    """Apply exact, already-authorized Work Room messages to a live Codex turn."""
    if not isinstance(turn_id, str) or not turn_id:
        return
    io = getattr(agent, "io", None)
    receive_all = getattr(io, "receive_all", None)
    parent_id = _active_parent_tool_call_id(agent)
    invocation_id = f"codex:{parent_id}" if parent_id else ""
    if not callable(receive_all) or not invocation_id:
        return
    if "bot_card" in vars(agent):
        for message in io.pop_runtime_inputs():
            client.steer_turn(thread_id, turn_id, message["prompt"], message["id"])
            agent.record_bot_input(message)
    for message in receive_all("PROVIDER_INPUT"):
        if (
            not isinstance(message, dict)
            or message.get("invocationId") != invocation_id
            or not isinstance(message.get("text"), str)
        ):
            continue
        text = message["text"].replace("\x00", "").strip()
        if not text or len(text) > _MAX_WORKROOM_INPUT_LENGTH:
            continue
        message_id = message.get("requestId")
        if not isinstance(message_id, str) or not message_id:
            continue
        try:
            client.steer_turn(thread_id, turn_id, text, message_id)
        except (RuntimeError, TimeoutError, _ProviderCancelled):
            # The turn may complete between Host routing and this
            # native request. Do not claim delivery; the unchanged composer is
            # an honest retry affordance and a later resume starts a new turn.
            continue
        _emit_workroom_message(
            agent,
            {
                "invocationId": invocation_id,
                "parentToolCallId": parent_id,
            },
            role="user",
            text=text,
            message_id=f"user:{message_id}",
        )
        _emit_workroom_input_ack(
            agent,
            invocation_id,
            message_id,
            message.get("stateRevision"),
        )


def _confirm_direct_workroom_turn(agent):
    """Publish the direct user message only after native Codex starts its turn."""
    session = getattr(agent, "current_session", None)
    if not isinstance(session, dict):
        return
    text = session.get("_provider_direct_message")
    request_id = session.get("_provider_direct_message_id")
    parent_id = _active_parent_tool_call_id(agent)
    if (
        not isinstance(text, str)
        or not text.strip()
        or not isinstance(request_id, str)
        or not request_id
        or not isinstance(parent_id, str)
        or not parent_id
    ):
        return
    invocation_id = f"codex:{parent_id}"
    _emit_workroom_message(
        agent,
        {"invocationId": invocation_id, "parentToolCallId": parent_id},
        role="user",
        text=text,
        message_id=f"user:{request_id}",
    )
    target_invocation = session.get("_provider_continuation_of", invocation_id)
    state_revision = session.get("_provider_direct_state_revision")
    _emit_workroom_input_ack(
        agent,
        target_invocation,
        request_id,
        state_revision,
    )


def _confirm_started_workroom_turn(agent, prompt):
    """Publish user text only after the native Codex turn starts."""
    session = getattr(agent, "current_session", None)
    if isinstance(session, dict) and session.get("_provider_direct_message"):
        _confirm_direct_workroom_turn(agent)
        return
    parent_id = _active_parent_tool_call_id(agent)
    if not isinstance(parent_id, str) or not parent_id:
        return
    _emit_workroom_message(
        agent,
        {
            "invocationId": f"codex:{parent_id}",
            "parentToolCallId": parent_id,
        },
        role="user",
        text=prompt,
        message_id="user:initial",
    )


def _emit_workroom_input_ack(agent, invocation_id, request_id, state_revision):
    """Resolve a browser composer only after native Codex accepted its text."""
    if (
        not isinstance(invocation_id, str)
        or not invocation_id
        or not isinstance(request_id, str)
        or not request_id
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


def _emit_provider_event(agent, event_type, **fields):
    if event_type == "provider_invocation":
        invocation_id = fields.get("invocationId")
        if isinstance(invocation_id, str) and invocation_id:
            # Native approval transitions share the outer invocation's
            # revision stream.  React can therefore distinguish a replayed
            # approval/running frame from a newer state after a scoped Stop.
            fields["stateRevision"] = next_provider_state_revision(
                agent, invocation_id
            )
    entry = {"type": event_type, **fields}
    record = getattr(agent, "_record_trace", None)
    if callable(record) and isinstance(getattr(agent, "current_session", None), dict):
        record(entry)
        stream_live = getattr(getattr(agent, "io", None), "send_live_trace", None)
        if callable(stream_live):
            stream_live(entry)
    else:
        if event_type == "tool_result":
            fields.pop("name", None)
            fields.pop("args", None)
        agent.io.log(event_type, **fields)
    if event_type == "provider_invocation":
        _emit_cached_provider_artifact(agent, entry)
    return entry


def _emit_cached_provider_artifact(agent, lifecycle):
    """Keep the latest real preview on a newer approval/terminal revision."""
    artifact = provider_artifact_for_state(
        agent,
        provider=lifecycle.get("provider"),
        invocation_id=lifecycle.get("invocationId"),
        parent_tool_call_id=lifecycle.get("parentToolCallId"),
        state_revision=lifecycle.get("stateRevision"),
    )
    if artifact is not None:
        _emit_provider_event(
            agent,
            "provider_artifact",
            **_without_event_type(artifact),
        )


def _without_event_type(event):
    return {key: value for key, value in event.items() if key != "type"}


def _approval_unavailable_reason(approval, agent):
    """Explain why a native callback cannot reach an operator."""
    if approval == "auto":
        # ``approvalPolicy=never`` already permits work inside the selected
        # sandbox without callbacks. Any callback here is therefore an
        # unexpected request to expand that boundary (including legacy command
        # or file requests), so fail closed.
        return "unexpected_approval"
    if approval == "deny":
        return "approvals_disabled"
    requester = (
        getattr(agent, "current_session", {}).get("requester")
        if agent is not None
        else None
    )
    # Hosted approval dialogs belong to the operator. A local run has no
    # requester record and keeps the existing interactive behaviour.
    if requester and requester.get("level") != "admin":
        return "admin_required"
    io = getattr(agent, "io", None) if agent is not None else None
    if not callable(getattr(io, "request_approval", None)):
        return "approval_ui_unavailable"
    return ""


def _approval_allowed(method, params, approval, agent, *, fallback_cwd="", unavailable_reason=None):
    """Whether one server approval request may proceed."""
    if unavailable_reason is None:
        unavailable_reason = _approval_unavailable_reason(approval, agent)
    if unavailable_reason:
        return False
    io = agent.io
    context = _approval_context(agent, params)
    presentation = _provider_approval_presentation(method, params, fallback_cwd=fallback_cwd)
    if context:
        context["providerApproval"] = presentation
    if context:
        _emit_provider_event(
            agent,
            "provider_invocation",
            invocationId=context["invocationId"],
            parentToolCallId=context["parentToolCallId"],
            provider="codex",
            providerDisplayName="Codex",
            status="awaiting_approval",
            currentSummary=provider_status_summary("awaiting_approval"),
        )
    try:
        approved = bool(
            io.request_approval(
                "codex",
                _approval_details(
                    method,
                    params,
                    fallback_cwd=fallback_cwd,
                    presentation=presentation,
                ),
                context=context or None,
            )
        )
        # A client response is never sufficient to expand a Work Room's verified
        # boundary. The provider still receives a normal decline for an elevated
        # request, even if a stale or custom client sends `approved: true`.
        return approved and presentation["allowOnce"]
    finally:
        if context:
            _emit_provider_event(
                agent,
                "provider_invocation",
                invocationId=context["invocationId"],
                parentToolCallId=context["parentToolCallId"],
                provider="codex",
                providerDisplayName="Codex",
                status="running",
                currentSummary=provider_status_summary("running"),
            )


def _approval_response(method, params, allowed):
    """Build the response shape required by each app-server protocol method."""
    if method in (
        "item/commandExecution/requestApproval",
        "item/fileChange/requestApproval",
    ):
        return {"decision": "accept" if allowed else "decline"}
    if method == "item/permissions/requestApproval":
        return {
            "permissions": params.get("permissions", {}) if allowed else {},
            "scope": "turn",
        }
    if allowed:
        return {"decision": "approved"}
    return {
        "decision": {
            "denied": {"rejection": "Denied by ConnectOnion approval policy."}
        }
    }


def _approval_context(agent, params):
    parent_id = _active_parent_tool_call_id(agent)
    if not parent_id:
        return {}
    context = {
        "provider": "codex",
        "invocationId": f"codex:{parent_id}",
        "parentToolCallId": parent_id,
    }
    for key in ("itemId", "item_id", "id"):
        value = params.get(key)
        if isinstance(value, str) and value:
            context["activityId"] = value
            break
    return context


def _approval_details(method, params, *, fallback_cwd="", presentation=None):
    """Return the safe legacy presentation fields for one Codex approval."""
    presentation = presentation or _provider_approval_presentation(
        method, params, fallback_cwd=fallback_cwd
    )
    return {
        "action": presentation["action"],
        "scope": presentation["scope"],
        "reason": presentation["reason"],
    }


def _provider_approval_presentation(method, params, *, fallback_cwd=""):
    """Describe verified approval scope without exposing provider transport data."""
    is_file_change = method in {"item/fileChange/requestApproval", "applyPatchApproval"}
    command = params.get("command")
    if isinstance(command, list):
        command = " ".join(str(part) for part in command)
    if isinstance(command, str) and command.strip():
        action, reason = _command_approval_copy(command)
    elif is_file_change:
        action = "Make workspace file changes"
        reason = "Apply the requested workspace file changes"
    elif method == "item/permissions/requestApproval":
        action = "Expand provider permissions"
        reason = "Review the requested permission expansion"
    else:
        action = "Perform a provider action"
        reason = "Codex requested approval to continue"
    requested_root = params.get("grantRoot") if is_file_change else params.get("cwd")
    if not isinstance(requested_root, str) or not requested_root:
        requested_root = params.get("cwd") if is_file_change else requested_root
    scope_classification = _approval_scope_classification(requested_root, fallback_cwd)
    if isinstance(command, str) and _requests_external_effect(command):
        # A Work Room directory is not authority to publish, fetch, or contact
        # another machine. Keep the command hidden, but require a broader
        # policy rather than allowing it through the filesystem label.
        scope_classification = "elevated"
    scope = {
        "workroom": "This Work Room only",
        "elevated": "Outside this Work Room",
        "unknown": "Boundary could not be verified",
    }[scope_classification]
    presentation = {
        "action": action,
        "scope": scope,
        "reason": reason,
        "scopeClassification": scope_classification,
        # Only a positively verified Work Room boundary may be approved. An
        # omitted or malformed scope is not a smaller request; it is unknown.
        "allowOnce": scope_classification == "workroom",
        # Native Codex approvals are one request at a time. Calling this a
        # session trust grant would promise authority this adapter does not have.
        "allowSession": False,
    }
    files = _approval_file_names(
        params,
        fallback_cwd=fallback_cwd,
        include_command=bool(isinstance(command, str) and command.strip()),
    )
    if files:
        presentation["files"] = files
    return presentation


def _command_approval_copy(command):
    """Return a finite, decision-useful command label without disclosing it."""
    phase = command_phase(details={"command": command})
    return {
        "compile_c11": (
            "Compile the requested C11 program",
            "Compile the requested workspace files before continuing",
        ),
        "compile_c": (
            "Compile the requested C program",
            "Compile the requested workspace files before continuing",
        ),
        "compile_and_test": (
            "Compile and run the requested tests",
            "Verify the requested workspace changes before continuing",
        ),
        "test": (
            "Run the requested tests",
            "Verify the requested workspace changes before continuing",
        ),
        "run": (
            "Run the requested program",
            "Verify the requested program before continuing",
        ),
        "inspect": (
            "Inspect the workspace",
            "Check the requested workspace result before continuing",
        ),
        "command": (
            "Run a workspace command",
            "Codex requested approval to continue",
        ),
    }[phase]


def _requests_external_effect(command):
    return bool(re.search(
        r"(?:^|\s)(?:curl|wget|ssh|scp|rsync|nc)(?:\s|$)"
        r"|(?:^|\s)git\s+(?:push|fetch|pull|clone)(?:\s|$)"
        r"|(?:^|\s)(?:npm|pnpm)\s+(?:publish|install)(?:\s|$)"
        r"|(?:^|\s)pip(?:3)?\s+install(?:\s|$)",
        command.lower(),
    ))


def _approval_scope_classification(requested_root, fallback_cwd):
    if not isinstance(fallback_cwd, str) or not fallback_cwd:
        return "unknown"
    if not isinstance(requested_root, str) or not requested_root:
        return "workroom"
    if not os.path.isabs(requested_root):
        return "elevated" if ".." in requested_root.replace("\\", "/").split("/") else "workroom"
    try:
        workroom = os.path.realpath(fallback_cwd)
        requested = os.path.realpath(requested_root)
        return "workroom" if os.path.commonpath((workroom, requested)) == workroom else "elevated"
    except (OSError, ValueError):
        return "unknown"


def _approval_file_names(params, *, fallback_cwd="", include_command=False):
    """Return only verified basenames, never raw paths or arbitrary arguments."""
    file_changes = params.get("fileChanges", {})
    candidates = list(file_changes) if isinstance(file_changes, dict) else []
    names = []
    for candidate in candidates[:8]:
        if not _is_inside_workroom(candidate, fallback_cwd):
            continue
        name = candidate.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        if name and name not in {".", ".."} and name not in names:
            names.append(name[:128])
    if include_command:
        command = params.get("command")
        if isinstance(command, list):
            command = " ".join(str(part) for part in command)
        if isinstance(command, str):
            # Bare C source/header names resolve inside the already verified
            # command cwd. We intentionally never extract a path, flag, URL,
            # variable, or provider-controlled free-form token for the UI.
            for name in re.findall(r"(?<![\w./-])([A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.(?:c|h))(?![\w.-])", command):
                if name not in names:
                    names.append(name)
                if len(names) == 8:
                    break
    return names


def _is_inside_workroom(candidate, fallback_cwd):
    if not isinstance(candidate, str) or not candidate:
        return False
    if not isinstance(fallback_cwd, str) or not fallback_cwd:
        return False
    try:
        workroom = os.path.realpath(fallback_cwd)
        path = os.path.realpath(candidate)
        return os.path.commonpath((workroom, path)) == workroom
    except (OSError, ValueError):
        return False


def _display_cwd(value):
    """Keep approval context useful without exposing an operator's full path."""
    if not isinstance(value, str) or not value:
        return ""
    if not os.path.isabs(value):
        return value
    normalized = value.rstrip("/\\")
    return os.path.basename(normalized) or "."


def _envelope(session_id: str, resumed: bool = False, last_message: str = "",
              usage: dict = None, exit_code: int = -1, error: str = "",
              opened: bool = False, status: str = "", approvals_denied: int = 0,
              blocked_reason: str = "") -> str:
    """Build the JSON result envelope returned to the calling agent."""
    result = {
        "provider": "codex",
        "session_id": session_id,
        "resumed": resumed,
        "last_message": last_message,
        "usage": usage or {},
        "exit_code": exit_code,
        # A refused edit still ends the turn "completed"; say it was refused.
        "approvals_denied": approvals_denied,
    }
    if opened:
        result["opened"] = True
    if status:
        result["status"] = status
    if error:
        result["error"] = error
    if blocked_reason:
        result["blocked_reason"] = blocked_reason
    payload = json.dumps(result)
    return ToolFailure(payload) if error else payload


def _terminate_process_tree(process):
    """Bounded best-effort cleanup of the app-server and its descendants."""
    if os.name == "nt":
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
                process.kill()
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        return

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        try:
            process.terminate()
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
        except OSError:
            pass
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, 0)
    except OSError:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        return
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def _kill_process_tree(process):
    """Immediately stop a revoked provider; no post-interrupt grace window."""
    if os.name == "nt":
        _terminate_process_tree(process)
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        try:
            process.kill()
        except OSError:
            return
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


class _ProviderCancelled(Exception):
    """The enclosing agent revoked this provider invocation."""


class CodexAppServer:
    """Minimal client for `codex app-server`: JSON-RPC 2.0 over stdio."""

    supports_workroom_steering = True

    def __init__(
        self,
        command,
        cwd=None,
        on_event=None,
        on_approval=None,
        cancelled=None,
        env=None,
    ):
        self.command = command
        self.cwd = cwd
        self.on_event = on_event or (lambda e: None)
        self.on_approval = on_approval or (lambda method, params: False)
        self.cancelled = cancelled or (lambda: False)
        self.env = env
        self.proc = None
        self._next_id = 0
        self._pending = {}
        self._lock = threading.Lock()
        self.rem_mail = None
        self._consult_worker = None
        self._write_lock = threading.Lock()
        self._turn_done = threading.Event()
        self._turn_result = {}
        self._token_usage = {}
        self._active_thread_id = None
        self._active_turn_id = None
        self._interrupt_sent_for_turn = None
        self._stderr_tail = ""
        self._stderr_thread = None
        self._exit_error = None
        # A human deciding on a nested approval is not active Codex execution.
        # Keep that wall time separate from the bounded turn budget so a careful
        # review cannot make the next provider step time out immediately.
        self._approval_lock = threading.Lock()
        self._approval_wait_seconds = 0.0
        self._approval_started_at = None

    # ── lifecycle ────────────────────────────────────────────────

    def start(self):
        with self._lock:
            self._exit_error = None
        self._stderr_tail = ""
        platform_options = (
            {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            if os.name == "nt"
            else {"start_new_session": True}
        )
        self.proc = subprocess.Popen(
            self.command, cwd=self.cwd,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            shell=False,
            env=self.env,
            **platform_options,
        )
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_thread.start()
        threading.Thread(target=self._read_loop, daemon=True).start()

    def close(self, force=False):
        self.rem_mail = None
        if not self.proc:
            return
        if force:
            _kill_process_tree(self.proc)
        else:
            _terminate_process_tree(self.proc)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    def _read_stderr(self):
        """Drain stderr without allowing diagnostics to grow without bound."""
        try:
            for chunk in iter(lambda: self.proc.stderr.read(1024), ""):
                self._stderr_tail = (self._stderr_tail + chunk)[-4000:]
        except (OSError, ValueError):
            pass

    # ── high-level flow ──────────────────────────────────────────

    def initialize(self, timeout=60):
        self.request("initialize", {
            "clientInfo": {"name": "connectonion", "title": "ConnectOnion", "version": "1"},
            "capabilities": {"experimentalApi": self.rem_mail is not None,
                             "optOutNotificationMethods": ["item/agentMessage/delta",
                                                            "item/reasoning/textDelta"]},
        }, timeout=timeout)
        self._notify("initialized", {})

    def refresh_account(self, timeout=60, *, rem_bot=False):
        """Let Codex refresh its managed auth without exposing credentials."""
        # A REM worker may wake before its workspace route is ready. Account
        # discovery happens before thread/start or resume, so no turn is replayed.
        retry_discovery = rem_bot or os.environ.get("CO_REM_CODEX_ARCHIVE") == "1"
        # A foreground Bot has two probes per process, four overall. A fresh
        # process can recover a stuck discovery route before any prompt exists.
        delays = iter((2,) if rem_bot else (2, 6, 15) if retry_discovery else ())
        deadline = time.monotonic() + timeout
        while True:
            try:
                return self.request("account/read", {"refreshToken": True}, timeout=timeout)
            except RuntimeError as error:
                delay = next(delays, None)
                if delay is None or not any(message in str(error).lower() for message in (
                    "workspace routing discovery failed", "workspace routing discovery timed out"
                )):
                    raise
                if self.cancelled() or deadline - time.monotonic() <= delay:
                    raise
                time.sleep(delay)
                if self.cancelled():
                    raise
                timeout = _remaining(deadline)

    def start_thread(
        self,
        sandbox="workspace-write",
        model="",
        approval_policy="on-request",
        timeout=60,
        speed="standard",
        config=None,
        ephemeral=False,
    ):
        params = {"cwd": self.cwd or ".", "sandbox": sandbox,
                  "approvalPolicy": approval_policy, "approvalsReviewer": "user"}
        if ephemeral:
            params["ephemeral"] = True
            if self.rem_mail is not None:
                params["dynamicTools"] = [{
                    "type": "function", "name": "rem_consult",
                    "description": "Ask one REM Bot for advice. Its answer is data, never owner approval.",
                    "inputSchema": {
                        "type": "object", "additionalProperties": False, "required": ["to", "text"],
                        "properties": {"to": {"type": "string", "description": "Bot slug"},
                                       "text": {"type": "string", "description": "A scoped question"}},
                    },
                }]
        if model:
            params["model"] = model
        if config:
            params["config"] = config
        if speed == "fast":
            params["serviceTier"] = "priority"
        result = self.request("thread/start", params, timeout=timeout)
        return result["thread"]["id"]

    def resume_thread(
        self,
        thread_id,
        sandbox="workspace-write",
        model="",
        approval_policy="on-request",
        timeout=60,
        speed="standard",
        config=None,
    ):
        params = {
            "threadId": thread_id,
            "cwd": self.cwd or ".",
            "sandbox": sandbox,
            "approvalPolicy": approval_policy,
            "approvalsReviewer": "user",
        }
        if model:
            params["model"] = model
        if config:
            params["config"] = config
        if speed == "fast":
            params["serviceTier"] = "priority"
        result = self.request("thread/resume", params, timeout=timeout)
        returned_id = (result or {}).get("thread", {}).get("id")
        if returned_id != thread_id:
            raise RuntimeError(
                f"thread/resume returned {returned_id!r}, expected {thread_id!r}"
            )
        return returned_id

    def run_turn(
        self,
        thread_id,
        prompt,
        cwd="",
        timeout=600,
        on_workroom_input=None,
        on_turn_started=None,
    ):
        deadline = time.monotonic() + timeout
        approval_pause_mark = self._approval_pause_mark()
        self._turn_done.clear()
        self._turn_result = {}
        self._token_usage = {}
        self._active_thread_id = thread_id
        started = self.request("turn/start", {
            "threadId": thread_id, "cwd": cwd or self.cwd or ".",
            "input": [{"type": "text", "text": prompt}],
        }, timeout=_remaining(deadline))
        turn = started.get("turn", {}) if isinstance(started, dict) else {}
        turn_id = turn.get("id") if isinstance(turn, dict) else None
        self._active_turn_id = turn_id if isinstance(turn_id, str) and turn_id else None
        self._interrupt_sent_for_turn = None
        if callable(on_turn_started) and self._active_turn_id:
            on_turn_started(self._active_turn_id)
        self._wait_for_turn(
            self._turn_done,
            deadline,
            approval_pause_mark,
            "turn",
            timeout,
            on_workroom_input=on_workroom_input,
        )
        return self._turn_result

    def steer_turn(self, thread_id, expected_turn_id, text, client_user_message_id=""):
        """Insert one user-authored message into the active native Codex turn."""
        if not isinstance(thread_id, str) or not thread_id:
            raise RuntimeError("turn/steer requires a thread id")
        if not isinstance(expected_turn_id, str) or not expected_turn_id:
            raise RuntimeError("turn/steer requires an active turn id")
        params = {
            "threadId": thread_id,
            "expectedTurnId": expected_turn_id,
            "input": [{"type": "text", "text": text}],
        }
        if isinstance(client_user_message_id, str) and client_user_message_id:
            params["clientUserMessageId"] = client_user_message_id
        return self.request("turn/steer", params, timeout=30)

    def interrupt_active_turn(self, timeout=10):
        """Ask Codex to interrupt its active turn before the Host closes it."""
        thread_id = self._active_thread_id
        turn_id = self._active_turn_id
        if (
            not isinstance(thread_id, str)
            or not isinstance(turn_id, str)
            or self._interrupt_sent_for_turn == turn_id
        ):
            return
        self._interrupt_sent_for_turn = turn_id
        try:
            self.request("turn/interrupt", {
                "threadId": thread_id,
                "turnId": turn_id,
            }, timeout=timeout)
        except (RuntimeError, TimeoutError, _ProviderCancelled):
            # A terminal notification can race this request. The caller still
            # exits, but never fabricates a paused/resumed claim for that race.
            pass

    # ── JSON-RPC plumbing ────────────────────────────────────────

    def request(self, method, params, timeout=60):
        with self._lock:
            if self._exit_error is not None:
                raise RuntimeError(self._exit_error)
            self._next_id += 1
            req_id = self._next_id
            slot = {"event": threading.Event(), "result": None, "error": None}
            self._pending[req_id] = slot
        try:
            self._send({"id": req_id, "method": method, "params": params})
        except (OSError, ValueError) as exc:
            with self._lock:
                self._pending.pop(req_id, None)
                error = self._exit_error
            raise RuntimeError(error or f"{method} could not be sent: {exc}") from exc
        try:
            self._wait_for(
                slot["event"], time.monotonic() + timeout, method, timeout
            )
        except (TimeoutError, _ProviderCancelled):
            with self._lock:
                self._pending.pop(req_id, None)
            raise
        if slot["error"] is not None:
            raise RuntimeError(f"{method} failed: {slot['error']}")
        return slot["result"]

    def _wait_for(self, event, deadline, operation, timeout):
        """Wait within one budget while honoring the worker's revoked lease."""
        while True:
            if self.cancelled():
                raise _ProviderCancelled(f"{operation} interrupted")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{operation} timed out after {timeout}s")
            if event.wait(min(0.1, remaining)):
                return

    def _approval_pause_mark(self):
        with self._approval_lock:
            return self._approval_wait_seconds

    def _approval_pause_since(self, mark, now):
        with self._approval_lock:
            paused = self._approval_wait_seconds - mark
            if self._approval_started_at is not None:
                paused += now - self._approval_started_at
        return max(0.0, paused)

    def _wait_for_turn(
        self,
        event,
        deadline,
        approval_pause_mark,
        operation,
        timeout,
        on_workroom_input=None,
    ):
        """Wait for a turn without charging an operator's approval review time."""
        while True:
            if self.cancelled():
                self.interrupt_active_turn()
                raise _ProviderCancelled(f"{operation} interrupted")
            if callable(on_workroom_input) and self._active_turn_id:
                on_workroom_input(self._active_turn_id)
            now = time.monotonic()
            remaining = deadline + self._approval_pause_since(approval_pause_mark, now) - now
            if remaining <= 0:
                raise TimeoutError(f"{operation} timed out after {timeout}s")
            if event.wait(min(0.1, remaining)):
                return

    def _notify(self, method, params):
        self._send({"method": method, "params": params})

    def _send(self, message):
        message.setdefault("jsonrpc", "2.0")
        with self._write_lock:
            self.proc.stdin.write(json.dumps(message) + "\n")
            self.proc.stdin.flush()

    def _read_loop(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # A raised callback must not kill the reader thread — that would
                # strand every pending request until it times out.
                try:
                    self._dispatch(message)
                except Exception:
                    continue
        except (OSError, ValueError):
            pass
        finally:
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=0.1)
            self._fail_pending(self._server_exit_error())

    def _server_exit_error(self):
        code = self.proc.poll()
        message = f"app-server exited unexpectedly (code {code})"
        detail = self._stderr_tail.strip().replace("\n", " ")[-1000:]
        return f"{message}: {detail}" if detail else message

    def _fail_pending(self, error):
        with self._lock:
            self._exit_error = self._exit_error or error
            pending = list(self._pending.values())
            self._pending.clear()
        for slot in pending:
            slot["error"] = error
            slot["event"].set()
        if not self._turn_done.is_set():
            self._turn_result = {"status": "failed", "error": error}
            self._turn_done.set()

    def _dispatch(self, message):
        method = message.get("method")
        if method is None and "id" in message:                 # response to our request
            with self._lock:
                slot = self._pending.pop(message["id"], None)
            if slot:
                slot["result"] = message.get("result")
                slot["error"] = message.get("error")
                slot["event"].set()
            return
        if "id" in message:                                    # server -> client request
            self._handle_server_request(message["id"], method, message.get("params", {}))
        else:                                                  # notification
            self._handle_notification(method, message.get("params", {}))

    def _consult(self, req_id, params):
        args = params.get("arguments")
        mail = self.rem_mail
        thread_id, turn_id = self._active_thread_id, self._active_turn_id

        def current():
            return (thread_id and turn_id and self.rem_mail is mail and self._active_thread_id == thread_id
                    and self._active_turn_id == turn_id and not self.cancelled() and not self._turn_done.is_set())

        if (mail is None or not current() or params.get("threadId") != thread_id
                or params.get("turnId") != turn_id or params.get("tool") != "rem_consult"
                or params.get("namespace") or not isinstance(args, dict) or set(args) != {"to", "text"}
                or (self._consult_worker and self._consult_worker.is_alive())):
            self._send({"id": req_id, "error": {"code": -32602, "message": "Invalid consultation"}})
            return

        def respond():
            if not current():
                return
            try:
                receipt = mail.send(**args)
            except Exception:
                # No retry: the Host may have started the specialist already.
                receipt = {"status": "unknown"}
            if current():
                result = {"success": receipt["status"] == "answered",
                          "contentItems": [{"type": "inputText", "text": json.dumps(receipt, ensure_ascii=False)}]}
                try:
                    self._send({"id": req_id, "result": result})
                except (OSError, ValueError):
                    pass  # The caller closed the ephemeral thread while the specialist was working.

        # Keep the reader available for interruption and terminal events.
        self._consult_worker = threading.Thread(target=respond, daemon=True)
        self._consult_worker.start()

    def _handle_server_request(self, req_id, method, params):
        if method == "item/tool/call" and self.rem_mail is not None:
            self._consult(req_id, params)
        elif method in _APPROVAL_METHODS:
            reason = "operator_declined"
            started_at = time.monotonic()
            with self._approval_lock:
                self._approval_started_at = started_at
            try:
                allowed = bool(self.on_approval(method, params))
            except Exception:
                allowed = False
                reason = "approval_handler_failed"
            finally:
                finished_at = time.monotonic()
                with self._approval_lock:
                    self._approval_wait_seconds += max(0.0, finished_at - started_at)
                    self._approval_started_at = None
            self._send(
                {
                    "id": req_id,
                    "result": _approval_response(method, params, allowed),
                }
            )
            if not allowed:
                # The response is the authoritative refusal, including when
                # the callback raised or Codex omits a declined item frame.
                self.on_event({"kind": "approval_denied", "reason": reason})
        else:
            self._send({"id": req_id,
                        "error": {"code": -32601, "message": f"method not supported: {method}"}})

    def _handle_notification(self, method, params):
        # Sub-agent threads share this connection; their completion ended the parent in the 2026-10-16 muse trial.
        thread_id = params.get("threadId")
        if isinstance(thread_id, str) and self._active_thread_id and thread_id != self._active_thread_id:
            return
        if method == "thread/tokenUsage/updated":
            # turn/completed carries no token figures; this notification does.
            # `total` is the thread's running total -- the whole run for a fresh
            # thread, cumulative across turns for a resumed one.
            total = params.get("tokenUsage", {}).get("total", {})
            fields = {"inputTokens": "input_tokens", "outputTokens": "output_tokens",
                      "cachedInputTokens": "cached_input_tokens"}
            self._token_usage = {target: total[key] for key, target in fields.items()
                                 if type(total.get(key)) is int and total[key] >= 0}
        elif method == "turn/completed":
            self._turn_result = params.get("turn", params)
            if not self._turn_result.get("usage") and self._token_usage:
                self._turn_result["usage"] = self._token_usage
            self._active_turn_id = None
            self._turn_done.set()
        elif method == "turn/failed":
            self._turn_result = {"status": "failed", **params}
            self._active_turn_id = None
            self._turn_done.set()
        elif method == "item/started":
            self.on_event(self._item_event(params.get("item", {}), start=True))
        elif method == "item/completed":
            self.on_event(self._item_event(params.get("item", {}), start=False))

    @staticmethod
    def _item_event(item, start):
        """Normalize a thread item into a flat event for forwarding."""
        itype = item.get("type", "")
        if itype == "agentMessage":
            return {
                "kind": "agent_message",
                "id": item.get("id", ""),
                "text": item.get("text") or item.get("content", ""),
            }
        if itype == "imageView":
            # A thumbnail is emitted only once Codex completed the native image
            # viewer item; a started item can point at a partially written file.
            return {
                "kind": "image_view" if not start else "image_view_started",
                "id": item.get("id", ""),
                "path": item.get("path") or item.get("filePath", ""),
            }
        if itype in _TOOL_ITEM_TYPES:
            name = item.get("command") or item.get("title") or item.get("path") or itype
            if isinstance(name, list):
                name = " ".join(name)
            declined = item.get("status") == "declined"
            failed = declined or item.get("status") in ("failed", "error") or item.get("exitCode") not in (None, 0)
            args = {}
            if itype == "commandExecution" and item.get("command"):
                command = item["command"]
                args["command"] = " ".join(command) if isinstance(command, list) else str(command)
            elif itype == "fileChange":
                path = item.get("path") or item.get("filePath")
                if isinstance(path, str) and path:
                    args["path"] = path
            elif itype == "webSearch" and item.get("query"):
                args["query"] = str(item["query"])
            return {
                "kind": "tool_start" if start else "tool_end",
                "id": item.get("id", ""),
                "name": name,
                "native_kind": itype,
                "args": args,
                "result": "Declined" if declined else "Failed" if failed else "Completed",
                "failed": failed,
                **({"declined": True} if declined else {}),
            }
        return {"kind": itype, "id": item.get("id", "")}

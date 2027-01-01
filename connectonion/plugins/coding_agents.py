"""Provider plugins for bounded Codex, Claude Code and Antigravity delegation.

LLM-Note:
  This is the lifecycle writer for the OIP Work Room: it creates the monotonic
  provider state revisions consumed by @connectonion/react and O Chat. Native
  event producers live in useful_tools/codex.py and useful_tools/claude_code.py;
  image validation/cache rules live in core/provider_events.py.
"""

from __future__ import annotations

import json
import time
from enum import Enum
from pathlib import Path
from typing import Any

from ..core.host_context import begin_auto_run, finish_auto_run
from ..core.events import on_agent_ready
from ..core.mode import AUTO, FULL_ACCESS, READ_ONLY, mode_of
from ..core.tool_result import ToolFailure
from ..core.provider_events import (
    clear_provider_activity_history,
    clear_provider_artifact,
    next_provider_state_revision,
    provider_artifact_for_state,
    provider_status_summary,
    provider_task_title,
    provider_terminal_summary,
    remember_provider_activity,
    take_provider_activity_history,
)
from ..core.provider_permissions import (
    default_provider_permission_option,
    provider_permission_option,
    provider_permission_state,
    selected_provider_permission_option,
)
from ..useful_tools.antigravity import _run_antigravity, envelope as _antigravity_envelope
from ..useful_tools.claude_code import ClaudeRestriction, run_co_claude
from ..useful_tools.codex import codex as _run_codex


class PermissionMode(str, Enum):
    """The three authority choices exposed to operators and user interfaces."""

    READ_ONLY = READ_ONLY
    AUTO = AUTO
    FULL_ACCESS = FULL_ACCESS


def _permission_mode(value: PermissionMode | str) -> PermissionMode:
    if isinstance(value, PermissionMode):
        return value
    try:
        return PermissionMode(value)
    except ValueError as exc:
        choices = ", ".join(mode.value for mode in PermissionMode)
        raise ValueError(f"Unknown permission mode {value!r}; use {choices}.") from exc


class _CodingAgentPlugin(list):
    """Event-plugin lifecycle plus a model-callable provider tool.

    Subclassing ``list`` preserves the existing event-plugin protocol while
    making installation explicit and configurable. The registered tool is a
    bound method, so operator state never appears in its model-visible schema.
    """

    provider: str
    display_name: str

    def __init__(
        self,
        *,
        permission_mode: PermissionMode | str = PermissionMode.AUTO,
        workspace: str | Path | None = None,
    ) -> None:
        self.permission_mode = _permission_mode(permission_mode)
        self.workspace = Path(workspace or Path.cwd()).expanduser().resolve()
        if not self.workspace.is_dir():
            raise ValueError(f"Plugin workspace is not a directory: {self.workspace}")
        super().__init__([self._install])

    @on_agent_ready
    def _install(self, agent) -> None:
        agent.add_tool(getattr(self, self.provider))
        installed = getattr(agent, "installed_plugins", None)
        if installed is None:
            installed = []
            agent.installed_plugins = installed
        installed.append(self)

    def _cwd(self, cwd: str) -> tuple[Path | None, str]:
        try:
            candidate = Path(cwd).expanduser() if cwd else self.workspace
            if not candidate.is_absolute():
                candidate = self.workspace / candidate
            candidate = candidate.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return None, "Working directory is unavailable."
        try:
            candidate.relative_to(self.workspace)
        except ValueError:
            return None, "Working directory must stay inside the configured workspace."
        if not candidate.is_dir():
            return None, "Working directory is not a directory."
        return candidate, ""

    def _invoke(
        self,
        agent,
        prompt: str,
        run,
        permission_mode: PermissionMode | None = None,
        automatic: bool = False,
    ) -> str:
        started = time.monotonic()
        effective_mode = permission_mode or self.permission_mode
        parent_id = _parent_tool_call_id(agent)
        invocation_id = f"{self.provider}:{parent_id}" if parent_id else f"{self.provider}:untracked"
        task_title = provider_task_title(prompt)
        context = begin_auto_run(agent, self.provider, prompt) if automatic and prompt.strip() else None
        notice = context.get("notice", "") if context else ""
        clear_provider_activity_history(agent, invocation_id)
        clear_provider_artifact(agent, invocation_id)
        _emit(
            agent,
            "provider_invocation",
            invocationId=invocation_id,
            parentToolCallId=parent_id,
            provider=self.provider,
            providerDisplayName=self.display_name,
            # Legacy readers use taskSummary, so make that compatibility field
            # safe too. Raw provider instructions never belong in a Work Room.
            taskTitle=task_title,
            taskSummary=task_title,
            currentSummary=provider_status_summary("running"),
            permissionMode=effective_mode.value,
            status="running",
        )
        try:
            result = run()
        except BaseException as exc:
            take_provider_activity_history(agent, invocation_id)
            _emit(
                agent,
                "provider_invocation",
                invocationId=invocation_id,
                parentToolCallId=parent_id,
                provider=self.provider,
                providerDisplayName=self.display_name,
                status="cancelled" if exc.__class__.__name__ == "UserInterrupt" else "failed",
                elapsedMs=round((time.monotonic() - started) * 1000),
                currentSummary=provider_status_summary(
                    "cancelled" if exc.__class__.__name__ == "UserInterrupt" else "failed"
                ),
                errorSummary=provider_terminal_summary(
                    "cancelled" if exc.__class__.__name__ == "UserInterrupt" else "failed"
                ),
            )
            finish_auto_run(agent, context, "cancelled" if exc.__class__.__name__ == "UserInterrupt" else "failed")
            raise
        envelope = _envelope(result)
        error = envelope.get("error")
        status = envelope.get("status")
        io = getattr(agent, "io", None)
        cancelled = getattr(type(io), "is_cancelled", None)
        if (callable(cancelled) and cancelled(io)) or status == "cancelled" or (isinstance(error, str) and "interrupt" in error.lower()):
            terminal = "cancelled"
        elif status in {"blocked", "declined", "failed", "error"} or error or envelope.get("exit_code") not in (None, 0):
            terminal = "failed"
        else:
            terminal = "completed"
        terminal_summary = provider_terminal_summary(
            terminal,
            take_provider_activity_history(agent, invocation_id),
        )
        if status in {"blocked", "declined"}:
            terminal_summary = provider_terminal_summary(
                status, refusal_reason=envelope.get("blocked_reason")
            )
        _emit(
            agent,
            "provider_invocation",
            invocationId=invocation_id,
            parentToolCallId=parent_id,
            provider=self.provider,
            providerDisplayName=self.display_name,
            status=terminal,
            sessionId=_bounded(envelope.get("session_id", ""), 512),
            elapsedMs=round((time.monotonic() - started) * 1000),
            currentSummary=terminal_summary,
            resultSummary=terminal_summary,
            **(
                {"errorSummary": terminal_summary}
                if terminal == "failed"
                else {}
            ),
        )
        finish_auto_run(agent, context, terminal)
        if notice:
            result = json.dumps({**envelope, "notice": notice})
        return ToolFailure(result) if terminal == "failed" or error else result


def _internal_consultation(agent) -> bool:
    return getattr(agent, "_rem_consultation", False) is True


class CodexPlugin(_CodingAgentPlugin):
    """Install a Codex tool whose workspace and authority are operator-owned."""

    provider = "codex"
    display_name = "Codex"

    def __init__(
        self,
        *,
        permission_mode: PermissionMode | str = PermissionMode.AUTO,
        workspace: str | Path | None = None,
        use_host_permissions: bool = False,
    ) -> None:
        self.use_host_permissions = use_host_permissions
        super().__init__(permission_mode=permission_mode, workspace=workspace)

    def codex(
        self,
        prompt: str = "",
        cwd: str = "",
        session_id: str = "",
        model: str = "",
        timeout: int = 1800,
        agent=None,
    ) -> str:
        """Run, open, or resume Codex inside the operator-configured workspace."""
        working_directory, error = self._cwd(cwd)
        if error:
            return json.dumps({"provider": "codex", "session_id": session_id, "error": error})
        sandbox, approval, effective_mode = self._policy(agent)
        if getattr(agent, "drafting_reply", False) is True:
            sandbox, approval, effective_mode = "read-only", "manual", PermissionMode.READ_ONLY
        return self._invoke(
            agent,
            prompt,
            lambda: _run_codex(
                prompt=prompt,
                cwd=str(working_directory),
                session_id=session_id,
                model=model,
                timeout=timeout,
                sandbox=sandbox,
                approval=approval,
                agent=agent,
            ),
            permission_mode=effective_mode,
            automatic=approval != "manual" and sandbox != "read-only",
        )

    def _policy(self, agent) -> tuple[str, str, PermissionMode]:
        if _internal_consultation(agent):
            return "read-only", "deny", PermissionMode.READ_ONLY
        if not self.use_host_permissions:
            sandbox, approval = {
                PermissionMode.READ_ONLY: ("read-only", "manual"),
                PermissionMode.AUTO: ("workspace-write", "auto"),
                PermissionMode.FULL_ACCESS: ("danger-full-access", "auto"),
            }[self.permission_mode]
            return sandbox, approval, self.permission_mode

        session = getattr(agent, "current_session", {}) or {}
        current = mode_of(session)
        selected = _selected_workroom_permission(session)
        if selected:
            try:
                option = provider_permission_option("codex", selected, current)
            except ValueError:
                option = None
            if option:
                return {
                    "codex:read-only": ("read-only", "manual", PermissionMode.READ_ONLY),
                    "codex:workspace-ask": ("workspace-write", "manual", PermissionMode.AUTO),
                    "codex:workspace-auto": ("workspace-write", "auto", PermissionMode.AUTO),
                    "codex:full-access": ("danger-full-access", "auto", PermissionMode.FULL_ACCESS),
                }[option["id"]]
        return {
            READ_ONLY: (
                "read-only", "manual", PermissionMode.READ_ONLY
            ),
            AUTO: (
                "workspace-write", "auto", PermissionMode.AUTO
            ),
            FULL_ACCESS: (
                "danger-full-access", "deny", PermissionMode.FULL_ACCESS
            ),
        }[current]


class ClaudeCodePlugin(_CodingAgentPlugin):
    """Install a Claude Code tool with an operator-owned permission ceiling."""

    provider = "claude_code"
    display_name = "Claude Code"

    def __init__(
        self,
        *,
        permission_mode: PermissionMode | str = PermissionMode.AUTO,
        workspace: str | Path | None = None,
        use_host_permissions: bool = False,
        ask_owner: bool = False,
        restriction: ClaudeRestriction | None = None,
    ) -> None:
        self.use_host_permissions = use_host_permissions
        # restriction pins Claude to `dontAsk` with only the operator's listed
        # tools and skills; no caller choice in the Work Room widens it.
        self.restriction = restriction
        # ask_owner pins Claude to its manual mode, so every action that needs
        # permission reaches our PermissionRequest Hook (owner approval for a
        # workspace edit, refusal for shell and anything unknown). Native
        # `auto` would let Claude's own classifier run Bash without asking.
        self.ask_owner = ask_owner
        super().__init__(permission_mode=permission_mode, workspace=workspace)

    def claude_code(
        self,
        prompt: str,
        cwd: str = ".",
        session_id: str = "",
        model: str = "",
        timeout: int = 600,
        agent=None,
    ) -> str:
        """Run or resume Claude Code inside the configured workspace."""
        provider_mode, effective_mode = self._policy(agent)
        working_directory, error = self._cwd(cwd)
        if error:
            return json.dumps({"provider": "claude_code", "session_id": session_id, "error": error})
        return self._invoke(
            agent,
            prompt,
            lambda: run_co_claude(
                prompt=prompt,
                cwd=str(working_directory),
                session_id=session_id,
                permission_mode=provider_mode,
                model=model,
                timeout=timeout,
                agent=agent,
                workspace=self.workspace,
                restriction=self.restriction,
            ),
            permission_mode=effective_mode,
            automatic=provider_mode in {"auto", "acceptEdits", "bypassPermissions"},
        )

    def _policy(self, agent) -> tuple[str, PermissionMode]:
        if _internal_consultation(agent):
            return "manual", PermissionMode.READ_ONLY
        if self.restriction is not None:
            return "dontAsk", self.permission_mode
        if self.ask_owner:
            return "default", self.permission_mode
        if not self.use_host_permissions:
            return {
                PermissionMode.READ_ONLY: "manual",
                PermissionMode.AUTO: "acceptEdits",
                PermissionMode.FULL_ACCESS: "auto",
            }[self.permission_mode], self.permission_mode

        session = getattr(agent, "current_session", {}) or {}
        current = mode_of(session)
        selected = _selected_workroom_permission(session)
        if selected:
            try:
                option = provider_permission_option("claude_code", selected, current)
            except ValueError:
                option = None
            if option:
                effective = (
                    PermissionMode.READ_ONLY
                    if option["id"] == "claude:plan"
                    else PermissionMode.FULL_ACCESS
                    if option["id"] == "claude:bypass-permissions"
                    else PermissionMode.AUTO
                )
                return option["nativeProfileId"], effective
        return {
            READ_ONLY: ("manual", PermissionMode.READ_ONLY),
            AUTO: ("auto", PermissionMode.AUTO),
            FULL_ACCESS: ("auto", PermissionMode.FULL_ACCESS),
        }[current]

class AntigravityPlugin(_CodingAgentPlugin):
    """Install an Antigravity (`agy`) tool whose workspace and authority are operator-owned.

    agy's print mode has no approval channel, so the three modes map onto its
    own --mode: read-only plans without changing anything, auto and full
    access run with --mode auto (irreversible commands are refused, never asked).
    """

    provider = "antigravity"
    display_name = "Antigravity"

    def __init__(
        self,
        *,
        permission_mode: PermissionMode | str = PermissionMode.AUTO,
        workspace: str | Path | None = None,
        use_host_permissions: bool = False,
    ) -> None:
        self.use_host_permissions = use_host_permissions
        super().__init__(permission_mode=permission_mode, workspace=workspace)

    def antigravity(
        self,
        prompt: str,
        cwd: str = ".",
        session_id: str = "",
        model: str = "",
        timeout: int = 600,
        agent=None,
    ) -> str:
        """Run or resume Antigravity inside the configured workspace."""
        working_directory, error = self._cwd(cwd)
        if error:
            return json.dumps({"provider": "antigravity", "session_id": session_id, "error": error})
        effective_mode = self._policy(agent)
        if getattr(agent, "drafting_reply", False) is True:
            effective_mode = PermissionMode.READ_ONLY
        mode = "plan" if effective_mode == PermissionMode.READ_ONLY else "auto"
        stop = _stop_check(agent, "antigravity")
        return self._invoke(
            agent,
            prompt,
            lambda: json.dumps(_antigravity_envelope(_run_antigravity(
                # Expand only at the CLI boundary so session traces do not duplicate the transcript.
                prompt=agent.bot_turn_prompt(prompt) if hasattr(agent, 'bot_card') else prompt,
                cwd=str(working_directory), model=model, timeout=timeout,
                session_id=session_id, mode=mode, cancelled=stop,
                on_activity=_work_room_steps(agent, "antigravity"),
            ))),
            permission_mode=effective_mode,
            automatic=mode == "auto",
        )

    def _policy(self, agent) -> PermissionMode:
        if _internal_consultation(agent):
            return PermissionMode.READ_ONLY
        if not self.use_host_permissions:
            return self.permission_mode
        session = getattr(agent, "current_session", {}) or {}
        return {READ_ONLY: PermissionMode.READ_ONLY, AUTO: PermissionMode.AUTO,
                FULL_ACCESS: PermissionMode.FULL_ACCESS}[mode_of(session)]


def _stop_check(agent, provider: str):
    """True once the Work Room's Stop names this invocation, or the whole turn."""
    io = getattr(agent, "io", None)
    parent_id = _parent_tool_call_id(agent)
    invocation_id = f"{provider}:{parent_id}" if parent_id else ""
    targeted = getattr(io, "is_provider_cancelled", None)
    everything = getattr(io, "is_cancelled", None)

    def stopped() -> bool:
        if callable(everything) and everything():
            return True
        return bool(invocation_id and callable(targeted) and targeted(invocation_id))

    return stopped


def _work_room_steps(agent, provider: str):
    """Each step of a delegate's run into this invocation's Work Room, as Claude Code's stream does.

    None when there is no Work Room to show it in (no io, or no tool call to group under).
    """
    parent_id = _parent_tool_call_id(agent)
    if not parent_id or getattr(agent, "io", None) is None:
        return None
    invocation_id = f"{provider}:{parent_id}"
    sequences: dict[str, int] = {}

    def forward(activity: dict) -> None:
        fields = {key: value for key, value in activity.items() if key != "type"}
        fields["sequence"] = sequences.setdefault(fields["activityId"], len(sequences) + 1)
        remember_provider_activity(agent, invocation_id, fields)
        _emit(agent, "provider_activity", **fields, invocationId=invocation_id, parentToolCallId=parent_id)

    return forward


def _parent_tool_call_id(agent) -> str | None:
    session = getattr(agent, "current_session", None)
    value = session.get("_active_tool_call_id") if isinstance(session, dict) else None
    return value if isinstance(value, str) and value else None


def _emit(agent, event_type: str, **fields: Any) -> dict[str, Any]:
    if event_type == "provider_invocation":
        invocation_id = fields.get("invocationId")
        if isinstance(invocation_id, str) and invocation_id:
            # The same entry is later sent through the live and durable lanes;
            # assign once, before either lane observes it.
            fields["stateRevision"] = next_provider_state_revision(
                agent, invocation_id
            )
            fields.update(_provider_workroom_fields(agent, invocation_id))
            permission = _provider_permission_for_event(
                agent,
                fields.get("provider"),
                fields["workroomId"],
                fields["stateRevision"],
            )
            if permission is not None:
                fields["providerPermission"] = permission
    entry = {"type": event_type, **fields}
    record = getattr(agent, "_record_trace", None)
    if callable(record) and isinstance(getattr(agent, "current_session", None), dict):
        record(entry)
        stream_live = getattr(getattr(agent, "io", None), "send_live_trace", None)
        if callable(stream_live):
            stream_live(entry)
    else:
        io = getattr(agent, "io", None)
        if io is not None:
            io.log(event_type, **fields)
    if event_type == "provider_invocation":
        _emit_cached_provider_artifact(agent, entry)
    return entry


def _provider_workroom_fields(agent, invocation_id: str) -> dict[str, str]:
    """Attach a stable, Host-owned conversation grouping to provider lifecycle."""
    session = getattr(agent, "current_session", None)
    if not isinstance(session, dict):
        return {"workroomId": invocation_id}
    workroom_id = session.get("_provider_workroom_id", invocation_id)
    fields = {
        "workroomId": workroom_id
        if isinstance(workroom_id, str) and workroom_id
        else invocation_id,
    }
    continuation_of = session.get("_provider_continuation_of")
    if isinstance(continuation_of, str) and continuation_of:
        fields["continuationOf"] = continuation_of
    return fields


def _selected_workroom_permission(session: object) -> str | None:
    if not isinstance(session, dict):
        return None
    workroom_id = session.get("_provider_workroom_id")
    return selected_provider_permission_option(session, workroom_id)


def _provider_permission_for_event(
    agent,
    provider: object,
    workroom_id: object,
    state_revision: int,
) -> dict[str, Any] | None:
    if provider not in {"codex", "claude_code"} or not isinstance(workroom_id, str):
        return None
    if provider == "claude_code" and workroom_id.startswith("claude_code:station:"):
        # Station pins the native mode to default for owner approval. Its
        # selectable profile catalog would claim that Auto can take effect.
        return None
    if provider == "claude_code" and _restricted(agent):
        # The same holds for a restricted Host: its mode is fixed at dontAsk.
        return None
    session = getattr(agent, "current_session", None)
    if not isinstance(session, dict):
        return None
    host_mode = mode_of(session)
    selected = (
        selected_provider_permission_option(session, workroom_id)
        or default_provider_permission_option(provider, host_mode)
    )
    try:
        return provider_permission_state(
            provider,
            selected,
            host_mode,
            state_revision=state_revision,
        )
    except ValueError:
        return provider_permission_state(
            provider,
            default_provider_permission_option(provider, host_mode),
            host_mode,
            state_revision=state_revision,
        )


def _restricted(agent) -> bool:
    return any(getattr(plugin, "restriction", None) is not None
               for plugin in getattr(agent, "installed_plugins", None) or ())


def _emit_cached_provider_artifact(agent, lifecycle: dict[str, Any]) -> None:
    """Keep a real latest preview attached after a lifecycle revision changes."""
    artifact = provider_artifact_for_state(
        agent,
        provider=lifecycle.get("provider"),
        invocation_id=lifecycle.get("invocationId"),
        parent_tool_call_id=lifecycle.get("parentToolCallId"),
        state_revision=lifecycle.get("stateRevision"),
    )
    if artifact is not None:
        _emit(agent, "provider_artifact", **_without_type(artifact))


def _without_type(event: dict[str, Any]) -> dict[str, Any]:
    """Pass a canonical event through the local emitter without a duplicate type."""
    return {key: value for key, value in event.items() if key != "type"}


def _envelope(result: Any) -> dict[str, Any]:
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
            return parsed if isinstance(parsed, dict) else {"result": result}
        except json.JSONDecodeError:
            return {"result": result}
    return result if isinstance(result, dict) else {"result": str(result)}


def _bounded(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"

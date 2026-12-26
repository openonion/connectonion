"""
Purpose: Which coding agent is running this code, and whether it can answer a question here
LLM-Note:
  Dependencies: imports from [contextlib, os; lazily psutil, codex_cli, useful_tools/claude_code, cli/codex_setup] | imported by [llm_do.py, handoff/opener.py] | tested by [tests/unit/test_llm_do_uses_the_agent_running_it.py, tests/unit/test_handoff.py]
  State/Effects: calling_agent() reads two environment variables, and the parent processes when both are set | signed_in_here() asks the tool for its sign-in status; no model runs
"""
import contextlib
import os


def calling_agent() -> str | None:
    """"codex" or "claude-code", from the variable each sets in the shells it opens; None for any other."""
    codex, claude = os.environ.get("CODEX_THREAD_ID"), os.environ.get("CLAUDE_CODE_SESSION_ID")
    if codex and claude:
        return _nearest_agent()
    return "codex" if codex else "claude-code" if claude else None


def _nearest_agent() -> str:
    """The closer parent of the two: a Claude Code opened from Codex, or the reverse, inherits both variables."""
    import psutil
    with contextlib.suppress(psutil.Error, OSError):  # a sandbox may hide other processes
        for parent in psutil.Process().parents():
            # Claude Code's own process can be called by its version number, so it names its pid.
            if str(parent.pid) == os.environ.get("CLAUDE_PID") or "claude" in parent.name().lower():
                return "claude-code"
            if "codex" in parent.name().lower():
                return "codex"
    return "codex"


def signed_in_here(agent: str) -> bool:
    """Whether `agent` has a command on this machine that is signed in on its own account.

    Its desktop app can run code without either, and Claude Code can run on an
    ANTHROPIC_API_KEY, which llm_do never spends for it.
    """
    if agent == "codex":
        from .codex_cli import resolve_codex, signed_in
        codex = resolve_codex()
        return bool(codex) and signed_in([codex])
    from .cli.codex_setup import claude_ready
    from .useful_tools.claude_code import _claude_command
    return bool(_claude_command()[0]) and claude_ready()  # not a Windows .cmd: cmd.exe breaks the JSON schema

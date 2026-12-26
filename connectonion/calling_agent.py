"""
Purpose: Which coding agent is running this code, and whether it can answer a question here
LLM-Note:
  Dependencies: imports from [os; lazily codex_cli, useful_tools/claude_code, cli/codex_setup] | imported by [llm_do.py, handoff/opener.py] | tested by [tests/unit/test_llm_do_uses_the_agent_running_it.py, tests/unit/test_handoff.py]
  State/Effects: calling_agent() reads two environment variables | signed_in_here() asks the tool for its sign-in status; no model runs
"""
import os


def calling_agent() -> str | None:
    """"codex" or "claude-code", from the variable each sets in the shells it opens; None for any other."""
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    return "claude-code" if os.environ.get("CLAUDE_CODE_SESSION_ID") else None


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

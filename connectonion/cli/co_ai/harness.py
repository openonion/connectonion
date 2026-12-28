"""Which agent loop runs the task — our own, or a native coding agent's.

`--model` answers "who supplies the tokens". It was also answering "who runs
the loop", which is a different question with different answers: Ollama is a
provider with no loop of its own, while Codex and Claude Code are loops that
come with their own tools, sandbox and approval vocabulary. One flag cannot
carry both, and conflating them is why the only way to reach Codex was to pay
for a full turn of our own model first, just to have it decide to delegate.

So: `--harness` picks the loop, `--model` picks the tokens. For a delegated
harness the model name is the provider's own (`gpt-5.6-luna`), because the
delegate is talking to its own account, not through ours.

What each harness does NOT share is normalised here rather than at every call
site, so a caller — co rem runner, a script, CI — only ever speaks one
protocol: `co ai --json --harness X /skill args` in, one envelope out.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

OURS = "ours"
DELEGATED = ("codex", "claude-code", "antigravity")
HARNESSES = (OURS, *DELEGATED)

# A delegated harness reaches its own account and knows only its own catalogue.
# `co/gemini-3.8-flash` names nothing there; passing it through would surface as
# the delegate's own opaque model error, several seconds and one process later.
OUR_MODEL_PREFIXES = ("co/", "ollama/", "groq/", "openrouter/", "grok/", "mistral/", "bedrock/", "azure/")

# Measured 2026-09-12 against codex-cli 0.147.x, verified on disk rather than
# taken from the model's own report: `workspace-write` reads ANYWHERE (it opened
# ~/.co/keys.env), writes only inside cwd and TMPDIR ($HOME and ~/projects were
# both refused with "operation not permitted"), and has no network. So the level
# is not the broad guard it sounds like — it scopes writes, nothing else.
SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
DEFAULT_SANDBOX = "workspace-write"


def validate_sandbox(harness: str, sandbox: str) -> str | None:
    """Codex is the only delegate that takes a sandbox level from us."""
    if sandbox == DEFAULT_SANDBOX:
        return None
    if sandbox not in SANDBOXES:
        return f"Unknown sandbox {sandbox!r}. Use one of: {', '.join(SANDBOXES)}."
    if harness != "codex":
        return (f"--sandbox is a Codex setting; --harness {harness} manages its own "
                f"permissions. Drop --sandbox.")
    return None


def validate_speed(harness: str, speed: str | None) -> str | None:
    """An explicit speed selects a Codex service tier only."""
    if speed is None:
        return None
    if harness != "codex":
        return "--speed applies only to --harness codex. Drop --speed."
    if speed not in ("fast", "standard"):
        return f"Unknown speed {speed!r}. Use fast or standard."
    return None


# Codex's own names (`codex debug models`, 0.162): max is every model's deepest.
# "ultra" is not offered: it hands the turn to further agents.
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")


def validate_effort(harness: str, effort: str | None) -> str | None:
    """An explicit effort sets a Codex thread's model_reasoning_effort, or agy's --effort."""
    if effort is None:
        return None
    if harness == "antigravity":
        from ...useful_tools.antigravity import EFFORTS as AGY_EFFORTS
        if effort in AGY_EFFORTS:
            return None
        return f"Unknown Antigravity effort {effort!r}. Use low, medium, high, xhigh or max."
    if harness != "codex":
        return "--effort applies only to --harness codex or antigravity. Drop --effort."
    if effort not in EFFORTS:
        return f"Unknown effort {effort!r}. Use minimal, low, medium, high, xhigh or max."
    return None


# Antigravity's --mode for the Claude Code permission mode a caller already speaks, so
# co rem and a script ask both delegates the same thing. Unset stays auto: print mode
# has no one to ask, so a narrower mode refuses every command the turn tries.
ANTIGRAVITY_MODES = {"default": "auto", "plan": "plan", "acceptEdits": "accept-edits",
                     "bypassPermissions": "auto"}


def validate_permission(harness: str, mode: str) -> str | None:
    """Claude's headless permission choice must be explicit at the caller."""
    from ...useful_tools.claude_code import PERMISSION_MODES

    if harness == "antigravity":
        if mode in ANTIGRAVITY_MODES:
            return None
        return ("Antigravity takes --permission-mode plan, acceptEdits or bypassPermissions "
                "(agy's plan, accept-edits and auto).")
    if mode not in PERMISSION_MODES:
        return f"Unknown Claude Code permission mode {mode!r}. Use one of: {', '.join(PERMISSION_MODES)}."
    if mode != "default" and harness != "claude-code":
        return "--permission-mode applies only to --harness claude-code or antigravity."
    return None


def validate(harness: str, model: str | None) -> str | None:
    """The reason this combination cannot run, or None.

    `model` is None when the flag was not given — a real sentinel, not a
    comparison against our default: typing `--model co/gemini-3.6-flash`
    produces the same string our default does, so a comparison reads an
    explicit choice as silence and forwards nothing.
    """
    if harness not in HARNESSES:
        return f"Unknown harness {harness!r}. Use one of: {', '.join(HARNESSES)}."
    if harness == OURS or model is None:
        return None
    if model.startswith(OUR_MODEL_PREFIXES):
        example = {"codex": "gpt-6-luna, gpt-6-sol, gpt-5.6-luna",
                   "claude-code": "opus, sonnet",
                   "antigravity": "gemini-4-hydrogen-medium (see agy models)"}[harness]
        return (
            f"--model {model} is one of our providers, but --harness {harness} runs on "
            f"its own subscription and its own model catalogue. Drop --model to use its "
            f"default, or name one of its models ({example})."
        )
    return None


def expand_skill(prompt: str) -> str:
    """Turn a leading `/name args` into the skill's own instructions, inline.

    A delegated harness cannot resolve `/name` itself: `.co/skills/` is
    ConnectOnion's convention and nothing registers it with Codex or Claude
    Code. Handing over the name alone hands over nothing.

    So the body travels in the prompt. The directory travels with it because a
    skill may reference a sibling script, and reads outside cwd are permitted
    (measured — see SANDBOXES above), so naming the directory is enough for the
    delegate to open what sits beside the SKILL.md.
    """
    if not prompt.startswith("/"):
        return prompt

    from ...skill_preflight import format_preflight_report, preflight_skills
    from .skills.loader import SKILLS_REGISTRY, get_skill, load_skills

    name, _, args = prompt[1:].partition(" ")
    if not SKILLS_REGISTRY:
        load_skills()
    info = get_skill(name)
    if not info:
        available = ", ".join(sorted(SKILLS_REGISTRY)) or "none are installed"
        raise ValueError(f"Skill '{name}' not found. Available: {available}")

    report = preflight_skills([(info.name, info.requirements)])
    if report.missing_required:
        raise ValueError(format_preflight_report(report) + "\nSkill did not start.")

    directory = Path(info.path).parent
    body = (
        f"Follow these instructions exactly. They are the skill `{info.name}`, "
        f"installed at {directory} — read sibling files there if the instructions "
        f"reference them.\n\n{info.load_content()}"
    )
    return f"{body}\n\n---\n## Arguments\n{args.strip()}" if args.strip() else body


def run(harness: str, prompt: str, model: str, *, cwd: str = "", timeout: int = 600,
        sandbox: str = DEFAULT_SANDBOX, permission_mode: str = "default", speed: str = "standard",
        session_id: str = "", effort: str = "", add_dirs: tuple[str, ...] = (),
        user_setup: bool = False, cancelled=None, on_activity=None) -> dict:
    """Hand the task to a native coding agent; return our envelope's fields.

    effort (Codex and Antigravity) and add_dirs, further directories the delegate may
    write beside cwd, are for operator callers such as co rem's owed tasks.
    user_setup (Claude only) runs as `co claude run` does, with the user's own
    CLAUDE.md, skills and settings instead of --safe-mode. cancelled, a
    no-argument callable, ends the run cleanly once it returns True.
    on_activity, a one-argument callable, receives each step as the OIP
    provider_activity event co ai's Work Room shows (core/provider_events), so
    a caller with no Agent, such as co rem's hand-off, can follow the run live.

    Each delegate answers in its own JSON shape and with its own idea of what
    "finished" means — Codex reports `exit_code`, Claude Code does not,
    Antigravity says `status` and `finished_reason`, and
    neither uses our `natural` / `max_iterations` vocabulary. Translating here
    is what lets one caller read one envelope whichever harness ran.
    """
    cwd = cwd or str(Path.cwd())
    text = expand_skill(prompt)

    if harness == "codex":
        from ...useful_tools.codex import _run_codex
        # approval="auto": nothing is watching a delegated one-shot, and the
        # tool fails closed on an unexpected approval callback rather than
        # hanging on a prompt nobody will answer.
        raw = _run_codex(prompt=text, cwd=cwd, sandbox=sandbox, model=model,
                         timeout=timeout, approval="auto", speed=speed, session_id=session_id,
                         effort=effort, writable_roots=add_dirs, cancelled=cancelled, on_activity=on_activity)
    elif harness == "antigravity":
        from ...useful_tools.antigravity import _run_antigravity
        raw = _run_antigravity(prompt=text, cwd=cwd, model=model, timeout=timeout,
                               session_id=session_id, mode=ANTIGRAVITY_MODES[permission_mode],
                               cancelled=cancelled, effort=effort, on_activity=on_activity)
    else:
        from ...useful_tools.claude_code import _run_claude_code, run_co_claude
        claude = run_co_claude if user_setup else _run_claude_code
        raw = claude(prompt=text, cwd=cwd, model=model, timeout=timeout,
                     permission_mode=permission_mode, session_id=session_id, add_dirs=add_dirs,
                     cancelled=cancelled, on_activity=on_activity)

    try:
        answer = json.loads(raw)
        if not isinstance(answer, dict):
            raise ValueError("Delegate result is not an object")
    except (TypeError, ValueError):
        # A delegate that did not answer in its own format is a failure to
        # report, not a result to parse: keep what it did say.
        return {"result": None, "outcome": "error", "error": str(raw)[:2000], "usage": None}

    error = answer.get("error")
    exit_code = answer.get("exit_code")
    # agy says "status": "ERROR" (or CANCELED, INTERRUPTED, INVALID) and ends a
    # timed-out turn with finished_reason "print_timeout"; the others say it as below.
    from ...useful_tools.antigravity import FAILED
    failed = (bool(error) or (isinstance(exit_code, int) and exit_code != 0)
              or (harness == "antigravity" and answer.get("status") in FAILED))
    usage = dict(answer["usage"]) if isinstance(answer.get("usage"), dict) else {}
    cost = answer.get("total_cost_usd")
    if type(cost) in (int, float) and math.isfinite(cost) and cost >= 0:
        usage["cost"] = cost
    timed_out = answer.get("status") == "timeout" or answer.get("finished_reason") == "print_timeout"
    return {
        "result": answer.get({"codex": "last_message", "antigravity": "response"}.get(harness, "result")),
        "outcome": "timeout" if timed_out else "error" if failed else "natural",
        "error": error or (None if not failed else f"{harness} exited {exit_code}" if harness != "antigravity"
                           else f"antigravity ended with {answer.get('status') or 'no status'}"),
        # An empty usage means the delegate reported nothing, which is what
        # `null` says. Passing `{}` on lets a caller read "no tokens" out of it.
        "usage": usage or None,
        "session_id": answer.get("session_id") or answer.get("conversation_id"),
    }

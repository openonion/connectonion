"""
Purpose: Run one turn of Google's Antigravity CLI (`agy`) in print mode and return its JSON answer
LLM-Note:
  Dependencies: imports from [json, os, re, shlex, shutil, signal, subprocess, time] | imported by [cli/co_ai/harness.py, plugins/coding_agents.py, rem/runner.py, rem/models.py] | tested by [tests/unit/test_co_ai_harness.py, tests/unit/test_antigravity.py]
  Data flow: _run_antigravity(prompt, cwd, model, timeout, session_id, mode, cancelled) → `agy -p <prompt> --output-format json --mode <mode> --print-timeout <timeout>s [--model] [--conversation]` in cwd → agy's own JSON object as a string
  State/Effects: spawns one agy process per call (stdin closed) | agy keeps its conversations under ~/.gemini | file and shell effects are whatever the turn does in cwd
  Integration: the antigravity delegate of `co ai --harness`, the Host's `model: antigravity`, REM's `runner: antigravity` | envelope() is the shape the Work Room plugin and the native Host read | binary overridable via $AGY_CMD
  Errors: a missing binary, a process that prints no JSON, a turn past its deadline and a Stop all come back as an {"status": ..., "error": ...} string

agy's print mode already answers in one JSON object:
    {"conversation_id", "status": "SUCCESS" | "ERROR" | "CANCELED" | ..., "response",
     "error"?, "finished_reason"?, "usage": {...}}
so the adapter mostly builds the command line. `--mode auto` is what lets an
unattended turn run shell commands: print mode has no one to ask.

Three things agy's own print mode does not guarantee, as its users measured
(google-antigravity/antigravity-cli#76): an idle stdin pipe can hold startup
forever, `--print-timeout` does not always end the run, and a failed request
can exit 0 with nothing printed. So stdin is closed, our own deadline stands
behind agy's, and an empty answer is an error, not an empty success.
"""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time

# agy's --mode values: plan reads and proposes, accept-edits edits but asks
# before commands, auto also runs commands (irreversible ones still ask, and
# print mode refuses what it would have asked).
MODES = ("plan", "accept-edits", "auto")
# How long after agy's own --print-timeout we stop waiting for it. co rem kills
# `co ai` ADAPTER_CLEANUP_S (30s) after the same timeout, and that kill cannot
# reach agy's own session, so our deadline and the kill must land well inside it.
GRACE_S = 10
INSTALL = "curl -fsSL https://antigravity.google/cli/install.sh | bash"
LOGIN = "agy login"
FAILED = ("ERROR", "CANCELED", "INTERRUPTED", "INVALID")


def _run_antigravity(prompt: str, cwd: str, model: str = "", timeout: int = 600, session_id: str = "",
                     mode: str = "auto", cancelled=None) -> str:
    """One print-mode turn; agy's JSON object as a string.

    cancelled, a no-argument callable, ends the turn once it returns True
    (REM's task Stop, the Work Room's Stop).
    """
    if mode not in MODES:
        return json.dumps({"status": "ERROR",
                           "error": f"Unknown Antigravity mode {mode!r}. Use one of: {', '.join(MODES)}."})
    cmd = [*_base_command(), "-p", prompt, "--output-format", "json", "--mode", mode,
           "--print-timeout", f"{timeout}s"]
    if model:
        cmd += ["--model", model]
    if session_id:
        cmd += ["--conversation", session_id]
    try:
        process = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                   start_new_session=os.name != "nt")
    except FileNotFoundError:
        return json.dumps({"status": "ERROR", "error": f"{cmd[0]} not found. Install the Antigravity CLI: "
                           f"{INSTALL}, then {LOGIN}."})
    stdout, stderr, ended = _wait(process, time.monotonic() + timeout + GRACE_S, cancelled)
    if ended == "cancelled":
        return json.dumps({"status": "CANCELED", "error": "Stopped before Antigravity finished."})
    if ended == "deadline":
        return json.dumps({"status": "ERROR", "finished_reason": "print_timeout",
                           "error": f"agy did not finish within {timeout}s and was stopped."})
    # A bad --model prints its help text on stderr and the JSON on the last stdout line.
    lines = stdout.strip().splitlines()
    if lines and lines[-1].startswith("{"):
        return lines[-1]
    said = (stderr or stdout).strip()[-2000:]
    if not said and process.returncode == 0:
        said = "agy exited 0 and printed no answer. Update agy, or run it once in a terminal to see why."
    return json.dumps({"status": "ERROR", "error": said or f"agy exited {process.returncode}"})


def _wait(process, deadline: float, cancelled) -> tuple[str, str, str]:
    """(stdout, stderr, how it ended): "" when agy exited, else "cancelled" or "deadline".

    agy runs in a session of its own, so Ctrl-C (or the SystemExit a SIGTERM
    handler raises) never reaches it: it is ended here before the exception goes on.
    """
    try:
        return _wait_for(process, deadline, cancelled)
    except BaseException:
        _kill(process)
        raise


def _wait_for(process, deadline: float, cancelled) -> tuple[str, str, str]:
    while True:
        step = max(0.0, min(1.0, deadline - time.monotonic()))
        try:
            stdout, stderr = process.communicate(timeout=step)
            return stdout or "", stderr or "", ""
        except subprocess.TimeoutExpired:
            pass
        stopped = "cancelled" if cancelled and cancelled() else "deadline" if time.monotonic() >= deadline else ""
        if stopped:
            _kill(process)
            stdout, stderr = process.communicate()
            return stdout or "", stderr or "", stopped


def _kill(process) -> None:
    """The whole process group: agy's own tool processes too, not only agy."""
    try:
        if os.name != "nt":
            os.killpg(process.pid, signal.SIGKILL)
            return
    except OSError:
        pass
    process.kill()


def envelope(raw: str) -> dict:
    """agy's answer as the provider envelope the Work Room and the native Host read.

    status is completed, failed, cancelled or timeout; result is the answer text;
    session_id is the conversation to resume.
    """
    try:
        answer = json.loads(raw)
    except (TypeError, ValueError):
        answer = None
    if not isinstance(answer, dict):
        return {"provider": "antigravity", "status": "failed", "session_id": "", "result": None,
                "error": str(raw)[:2000] or "Antigravity returned no answer.", "usage": None}
    status = str(answer.get("status") or "")
    error = answer.get("error") if isinstance(answer.get("error"), str) else ""
    if answer.get("finished_reason") == "print_timeout":
        state = "timeout"
    elif status in ("CANCELED", "INTERRUPTED"):
        state = "cancelled"
    elif status != "SUCCESS" or error:
        state = "failed"
    else:
        state = "completed"
    return {"provider": "antigravity", "status": state, "session_id": str(answer.get("conversation_id") or ""),
            "result": answer.get("response") if isinstance(answer.get("response"), str) else None,
            "error": error or (None if state == "completed" else f"Antigravity ended with {status or 'no status'}"),
            "usage": answer.get("usage") if isinstance(answer.get("usage"), dict) else None}


def installed() -> bool:
    """Is there an agy to run, on PATH or named by $AGY_CMD?"""
    command = _base_command()
    return bool(command) and bool(shutil.which(command[0]))


_SLUG = re.compile(r"^[a-z0-9][a-z0-9.]*(?:-[a-z0-9.]+)+$")


def models() -> list[str]:
    """agy's own model names (`agy models`), or [] when agy cannot be asked."""
    if not installed():
        return []
    try:
        done = subprocess.run([*_base_command(), "models"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if done.returncode:
        return []
    words = (word.strip("`,()") for line in done.stdout.splitlines() for word in line.replace("|", " ").split())
    return list(dict.fromkeys(word for word in words if _SLUG.match(word)))


def _base_command() -> list[str]:
    # An empty $AGY_CMD means unset: otherwise the first flag would be run as the binary.
    return shlex.split(os.environ.get("AGY_CMD") or "agy")

"""
Purpose: Run one turn of Google's Antigravity CLI (`agy`) in print mode and return its JSON answer
LLM-Note:
  Dependencies: imports from [json, os, queue, re, shlex, shutil, signal, subprocess, threading, time, core/provider_events] | imported by [cli/co_ai/harness.py, plugins/coding_agents.py, rem/runner.py, rem/models.py] | tested by [tests/unit/test_co_ai_harness.py, tests/unit/test_antigravity.py]
  Data flow: _run_antigravity(prompt, cwd, model, timeout, session_id, mode, cancelled, effort, on_activity) → `agy -p <prompt> --output-format json|stream-json --mode <mode> --print-timeout <timeout>s [--model] [--effort] [--conversation]` in cwd → agy's own JSON object as a string | with on_activity, each tool step of the stream-json run reaches it as an OIP provider_activity while the turn runs
  State/Effects: spawns one agy process per call (stdin closed) | agy keeps its conversations under ~/.gemini | file and shell effects are whatever the turn does in cwd
  Integration: the antigravity delegate of `co ai --harness`, the Host's `model: antigravity`, REM's `runner: antigravity` | envelope() is the shape the Work Room plugin and the native Host read | binary overridable via $AGY_CMD
  Errors: a missing binary, a process that prints no JSON, a turn past its deadline and a Stop all come back as an {"status": ..., "error": ...} string

agy's print mode already answers in one JSON object:
    {"conversation_id", "status": "SUCCESS" | "ERROR" | "CANCELED" | ..., "response",
     "error"?, "finished_reason"?, "usage": {...}}
so the adapter mostly builds the command line. A caller that follows the
run live (on_activity) gets `--output-format stream-json` instead: one JSON
line per event, each tool step as a `step_update`, and the same answer object
as the closing `result` line. `--mode auto` is what lets an
unattended turn run shell commands: print mode has no one to ask.

Three things agy's own print mode does not guarantee, as its users measured
(google-antigravity/antigravity-cli#76): an idle stdin pipe can hold startup
forever, `--print-timeout` does not always end the run, and a failed request
can exit 0 with nothing printed. So stdin is closed, our own deadline stands
behind agy's, and an empty answer is an error, not an empty success.
"""

import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time

from ..core.provider_events import provider_activity_event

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
# agy's --effort values. Which ones a model takes is the model's own: most take
# low, medium and high, some also xhigh and max, a fixed-budget model none.
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def split_effort(model: str) -> tuple[str, str]:
    """gemini-4-hydrogen-high → (gemini-4-hydrogen, high): agy's names are a model and an effort.

    agy refuses a suffixed name with a different --effort, so an explicit effort
    sends the bare model; a name without an effort suffix comes back whole."""
    base, _, suffix = model.rpartition("-")
    return (base, suffix) if base and suffix in EFFORTS else (model, "")


def effort_for(level: str) -> str:
    """A Codex-scale effort (minimal..max, REM's config) in agy's words: agy starts at low."""
    return "low" if level == "minimal" else level


def _run_antigravity(prompt: str, cwd: str, model: str = "", timeout: int = 600, session_id: str = "",
                     mode: str = "auto", cancelled=None, effort: str = "", on_activity=None) -> str:
    """One print-mode turn; agy's JSON object as a string.

    cancelled, a no-argument callable, ends the turn once it returns True
    (REM's task Stop, the Work Room's Stop). effort is agy's --effort; empty
    keeps the model's own. on_activity, a one-argument callable, receives each
    tool step as an OIP provider_activity event while the turn runs.
    """
    if mode not in MODES:
        return json.dumps({"status": "ERROR",
                           "error": f"Unknown Antigravity mode {mode!r}. Use one of: {', '.join(MODES)}."})
    if effort and effort not in EFFORTS:
        return json.dumps({"status": "ERROR",
                           "error": f"Unknown Antigravity effort {effort!r}. Use one of: {', '.join(EFFORTS)}."})
    cmd = [*_base_command(), "-p", prompt, "--output-format", "stream-json" if on_activity else "json",
           "--mode", mode, "--print-timeout", f"{timeout}s"]
    if effort:
        model = split_effort(model)[0]
    for flag, value in (("--model", model), ("--effort", effort), ("--conversation", session_id)):
        cmd += [flag, value] if value else []
    try:
        process = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                   start_new_session=os.name != "nt")
    except FileNotFoundError:
        return json.dumps({"status": "ERROR", "error": f"{cmd[0]} not found. Install the Antigravity CLI: "
                           f"{INSTALL}, then {LOGIN}."})
    deadline = time.monotonic() + timeout + GRACE_S
    if on_activity:
        answer, said, ended = _stream(process, deadline, cancelled, _Steps(on_activity))
    else:
        stdout, said, ended = _wait(process, deadline, cancelled)
        # A bad --model prints its help text on stderr and the JSON on the last stdout line.
        lines = stdout.strip().splitlines()
        answer = lines[-1] if lines and lines[-1].startswith("{") else ""
        said = said or stdout
    return _answer(answer, said, ended, process.returncode, timeout)


def _answer(answer: str, said: str, ended: str, returncode, timeout: int) -> str:
    """agy's answer object, or the error object for a turn that gave none."""
    if ended == "cancelled":
        return json.dumps({"status": "CANCELED", "error": "Stopped before Antigravity finished."})
    if ended == "deadline":
        return json.dumps({"status": "ERROR", "finished_reason": "print_timeout",
                           "error": f"agy did not finish within {timeout}s and was stopped."})
    if answer:
        return answer
    said = said.strip()[-2000:]
    if not said and returncode == 0:
        said = "agy exited 0 and printed no answer. Update agy, or run it once in a terminal to see why."
    return json.dumps({"status": "ERROR", "error": said or f"agy exited {returncode}"})


class _Steps:
    """Read agy's stream-json lines: tool steps go to on_activity, the result line is the answer."""

    def __init__(self, on_activity) -> None:
        self.on_activity = on_activity
        self.answer = ""
        self.other = []  # lines that were not agy's JSON, for the error when no answer came
        self.conversation_id = ""

    def read(self, line: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict):
            self.other = [*self.other[-20:], line]
            return
        kind = event.get("event")
        payload = event.get(kind) if isinstance(kind, str) else None
        if kind == "init":
            self.conversation_id = str(event.get("conversation_id") or "")
        elif kind == "result" and isinstance(payload, dict):
            self.answer = json.dumps({"conversation_id": self.conversation_id, **payload})
        elif kind == "step_update" and isinstance(payload, dict) and payload.get("step_type") == "tool":
            self.on_activity(_activity(payload))


def _activity(step: dict) -> dict:
    """One agy tool step as an OIP provider_activity (status from its state and error)."""
    info = step.get("tool_info") if isinstance(step.get("tool_info"), dict) else {}
    name = str(step.get("tool_name") or info.get("name") or "")
    done = step.get("state") == "DONE"
    status = "failed" if done and info.get("error") else "completed" if done else "running"
    parameters = info.get("parameters")
    return provider_activity_event(
        provider="antigravity", activity_id=f"agy:{step.get('conversation_id', '')}:{step.get('step_index', '')}",
        sequence=0, native_kind=name, status=status, name=name,
        details=parameters if isinstance(parameters, dict) else {})


def _stream(process, deadline: float, cancelled, steps: _Steps) -> tuple[str, str, str]:
    """(answer, what agy said, how it ended) while each stdout line reaches steps as it comes.

    As in _wait, Ctrl-C or a failing on_activity ends agy before the exception goes on.
    """
    try:
        return _stream_for(process, deadline, cancelled, steps)
    except BaseException:
        _kill(process)
        raise


def _stream_for(process, deadline: float, cancelled, steps: _Steps) -> tuple[str, str, str]:
    lines, said = queue.Queue(), []
    readers = [threading.Thread(target=_pump, args=(process.stdout, lines.put), daemon=True),
               threading.Thread(target=_pump, args=(process.stderr, said.append), daemon=True)]
    for reader in readers:
        reader.start()
    ended = ""
    while True:
        try:
            line = lines.get(timeout=max(0.0, min(1.0, deadline - time.monotonic())))
        except queue.Empty:
            line = ""
        if line is None:
            break
        if line.strip():
            steps.read(line.strip())
        ended = "cancelled" if cancelled and cancelled() else "deadline" if time.monotonic() >= deadline else ""
        if ended:
            _kill(process)
            break
    process.wait()
    for reader in readers:
        reader.join(timeout=5)
    return steps.answer, "".join(part for part in said if part) or "\n".join(steps.other), ended


def _pump(stream, put) -> None:
    """Every line of one pipe, then None once it closes."""
    for line in stream:
        put(line)
    put(None)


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
    """agy's own models (`agy models`), effort suffix folded away, or [] when agy cannot be asked.

    agy lists gemini-4-hydrogen-low ... -xhigh: one model at four efforts, and
    the effort is chosen on its own (--effort, REM's efforts.levelN)."""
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
    return list(dict.fromkeys(split_effort(word)[0] for word in words if _SLUG.match(word)))


def _base_command() -> list[str]:
    # An empty $AGY_CMD means unset: otherwise the first flag would be run as the binary.
    return shlex.split(os.environ.get("AGY_CMD") or "agy")

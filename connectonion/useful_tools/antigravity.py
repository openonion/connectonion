"""
Purpose: Run one turn of Google's Antigravity CLI (`agy`) in print mode and return its JSON answer
LLM-Note:
  Dependencies: imports from [json, os, shlex, subprocess] | imported by [cli/co_ai/harness.py] | tested by [tests/unit/test_co_ai_harness.py]
  Data flow: _run_antigravity(prompt, cwd, model, timeout, session_id) → `agy -p <prompt> --output-format json --mode auto --print-timeout <timeout>s [--model] [--conversation]` in cwd → agy's own JSON object as a string
  State/Effects: spawns one agy process per call | agy keeps its conversations under ~/.gemini | file and shell effects are whatever the turn does in cwd
  Integration: the antigravity delegate of `co ai --harness`; harness.run maps the JSON onto the shared envelope | binary overridable via $AGY_CMD
  Errors: a missing binary or a process that prints no JSON comes back as an {"status": "ERROR", "error": ...} string

agy's print mode already answers in one JSON object:
    {"conversation_id", "status": "SUCCESS" | "ERROR", "response", "error"?,
     "finished_reason"?, "usage": {...}}
so the adapter only builds the command line. `--mode auto` is what lets an
unattended turn run shell commands: print mode has no one to ask.
"""

import json
import os
import shlex
import subprocess


def _run_antigravity(prompt: str, cwd: str, model: str = "", timeout: int = 600, session_id: str = "") -> str:
    """One print-mode turn; agy's JSON object as a string."""
    cmd = [*_base_command(), "-p", prompt, "--output-format", "json", "--mode", "auto",
           "--print-timeout", f"{timeout}s"]
    if model:
        cmd += ["--model", model]
    if session_id:
        cmd += ["--conversation", session_id]
    try:
        # agy ends the turn itself at --print-timeout.
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    except FileNotFoundError:
        return json.dumps({"status": "ERROR", "error": f"{cmd[0]} not found. Install the Antigravity CLI: "
                           "curl -fsSL https://antigravity.google/cli/install.sh | bash, then agy login."})
    # A bad --model prints its help text on stderr and the JSON on the last stdout line.
    lines = done.stdout.strip().splitlines()
    if lines and lines[-1].startswith("{"):
        return lines[-1]
    return json.dumps({"status": "ERROR",
                       "error": (done.stderr or done.stdout).strip()[-2000:] or f"agy exited {done.returncode}"})


def _base_command() -> list[str]:
    return shlex.split(os.environ.get("AGY_CMD", "agy"))

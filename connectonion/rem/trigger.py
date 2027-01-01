"""What started a run (#3412): the night schedule, the reader, the command line, a remote caller or an agent.

A run is often written by a process several steps away from what asked for it: the reader's
button starts a worker, which starts the CLI. So the first process works it out and hands it
down, in a context variable inside the Host and in an environment variable to a child process.
"""

import json
import os
import sys
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

HANDED_DOWN = "CO_REM_TRIGGER"
CURRENT = ContextVar("rem_trigger", default=None)  # set by the Host for one reader request


def run_trigger(root) -> dict:
    """`{kind, via, by}` for a run record; a scheduled run also names its slot."""
    if CURRENT.get():
        return CURRENT.get()
    if os.environ.get(HANDED_DOWN):
        return json.loads(os.environ[HANDED_DOWN])
    via = _command()
    if caller := os.environ.get("CO_REMOTE_CALLER"):  # set by the bash tool for a remote EXEC
        return {"kind": "host-remote", "via": via, "by": caller}
    if "--scheduled" in sys.argv or os.environ.get("CO_REM_TURN_ID"):
        return {"kind": "schedule", "via": via, "by": "owner", "slot": _slot(Path(root))}
    if agent := _agent():
        return {"kind": "agent", "via": via, "by": agent}
    return {"kind": "cli", "via": via, "by": "owner"}


def _command() -> str:
    """The command as typed, without the notebook's path: `rem investigate people/ann.md`."""
    words = list(sys.argv[1:])
    if "--root" in words:
        at = words.index("--root")
        del words[at:at + 2]
    return " ".join(["co", *words])[:300]


def _agent() -> str:
    """The coding agent whose shell this is, or ""."""
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("CLAUDECODE"):
        return "claude-code"
    return os.environ.get("CO_AGENT", "")  # set by the bash tool


@lru_cache  # the slot this process was started for, even when the round outlasts it
def _slot(root: Path) -> str:
    from .service import _scheduled_slot
    slot = _scheduled_slot(root)
    return slot.isoformat() if slot else ""

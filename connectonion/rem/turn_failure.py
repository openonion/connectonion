"""Only named terminal diagnostics may cross from private Codex output to status."""
import json
import os
import re
import stat
from pathlib import Path

from .files import RemError, state_path


def failure_code(root: Path, turn: dict) -> str | None:
    if turn.get("result") != "failed" or turn.get("reason") or turn.get("blocked") or turn.get("exit_code") != 1:
        return None
    if turn.get("failure_code") == "workspace_routing":
        return "workspace_routing"

    # Older receipts contain an arbitrary log path. Only use the local turn ID.
    key = turn.get("turn_id")
    if not isinstance(key, str) or not re.fullmatch(r"[0-9]{8}T[0-9]{6}\.[0-9]{6}Z", key):
        return None
    try:
        path = state_path(root, f"turns/{key}.jsonl")
        if not stat.S_ISREG(path.stat().st_mode):
            return None
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - 8192))
            tail = stream.read(8192)
        line = tail.rstrip(b"\r\n").rsplit(b"\n", 1)
        if size > 8192 and len(line) == 1:
            return None
        event = json.loads(line[-1])
    except (OSError, RemError, ValueError, RecursionError):
        return None
    if isinstance(event, dict) and event.get("type") == "turn.failed":
        error = event.get("error")
        if isinstance(error, dict) and error.get("message") == "workspace routing discovery failed":
            return "workspace_routing"
    return None

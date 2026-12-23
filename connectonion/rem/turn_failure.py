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


def routing_only_attempt(path: Path) -> bool:
    """Require a complete startup transcript. A terminal error alone cannot prove no work ran."""
    route = "workspace routing discovery failed"
    try:
        with path.open("rb") as stream:
            data = stream.read(32769)
        if len(data) > 32768:
            return False
        events = []
        for line in data.decode().splitlines():
            diagnostic = re.sub(r"\x1b\[[0-9;]*m", "", line)
            if diagnostic.startswith("Reading additional input from stdin.") or re.match(
                r"^\d{4}-\d\d-\d\dT[\d:.]+Z +(?:WARN|ERROR) codex_[a-z_:]+:", diagnostic
            ):
                continue
            event = json.loads(line)
            if not isinstance(event, dict):
                return False
            events.append(event)
    except (OSError, ValueError, RecursionError):
        return False
    if [e.get("type") for e in events[:2]] != ["thread.started", "turn.started"]:
        return False
    error = events[-1].get("error")
    if events[-1].get("type") != "turn.failed" or not isinstance(error, dict) or error.get("message") != route:
        return False
    saw_route = False
    for event in events[2:-1]:
        item = event.get("item")
        if event.get("type") == "item.completed" and isinstance(item, dict):
            if item.get("type") == "error" and item.get("severity") == "warning":
                continue
        message = event.get("message")
        if event.get("type") != "error" or not isinstance(message, str):
            return False
        if message != route and not re.fullmatch(r"Reconnecting\.\.\. \d+/\d+ \(" + route + r"\)", message):
            return False
        saw_route = True
    return saw_route

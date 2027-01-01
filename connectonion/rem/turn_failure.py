"""Only named terminal diagnostics may cross from private Codex output to status."""
import json
import os
import re
import stat
from pathlib import Path

from .files import RemError, state_path
from .runner import QUOTA_SPENT

ROUTE = "workspace routing discovery failed"

# What status may say about each cause, and what to do about it. The code is all a receipt keeps.
FAILURES = {
    "workspace_routing": ("Codex could not find a route to the workspace",
                          "Check that Codex can connect to this workspace."),
    "usage_limit": ("Codex reached its usage limit", "REM continues when the limit resets. Check it in Codex with /status."),
    "sign_in": ("Codex is signed out", "Run codex login."),
    "connection": ("Codex lost its connection", "Check the network. REM retries by itself."),
    "tls": ("A secure connection failed while preparing the work",
            "Check the network, VPN or proxy. REM retries by itself."),
}

SIGNED_OUT = re.compile(r"\bsign in again\b|\b401 unauthorized\b|authentication failed|invalid_api_key|"
                        r"\btoken (?:has )?expired\b", re.I)
# Codex says "stream disconnected before completion" for a dropped line, and also when the model's answer was
# cut short ("Incomplete response returned, reason: content_filter"). Only the first is the network.
DISCONNECTED = re.compile(r"^stream disconnected before completion(?!.*incomplete response)|^connection failed\b|"
                          r"error sending request|\bconnection (?:reset|refused|timed out)\b", re.I | re.S)


def _cause(message) -> str | None:
    """The named cause in Codex's own final error, or None. An unknown message is never guessed at."""
    if not isinstance(message, str):
        return None
    if message == ROUTE:
        return "workspace_routing"
    return next((code for code, words in (("usage_limit", QUOTA_SPENT), ("sign_in", SIGNED_OUT),
                                          ("connection", DISCONNECTED)) if words.search(message)), None)


def failure_code(root: Path, turn: dict) -> str | None:
    if turn.get("result") == "failed" and turn.get("error_class") == "SSLError":
        return "tls"  # REM's own preparation, so it has a reason; Codex may even have exited 0
    if turn.get("result") != "failed" or turn.get("reason") or turn.get("blocked") or turn.get("exit_code") != 1:
        return None
    if turn.get("failure_code") in FAILURES:
        return turn["failure_code"]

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
        return _cause(error.get("message")) if isinstance(error, dict) else None
    return None


def routing_only_attempt(path: Path) -> bool:
    """Require a complete startup transcript. A terminal error alone cannot prove no work ran."""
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
    if events[-1].get("type") != "turn.failed" or not isinstance(error, dict) or error.get("message") != ROUTE:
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
        if message != ROUTE and not re.fullmatch(r"Reconnecting\.\.\. \d+/\d+ \(" + ROUTE + r"\)", message):
            return False
        saw_route = True
    return saw_route

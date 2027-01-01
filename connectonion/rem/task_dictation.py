"""Separate ASR acknowledgement from editing. No audio or task dispatch here."""
import hashlib
import re
import secrets
import time
from collections import OrderedDict
from concurrent.futures import Future
from pathlib import Path
from threading import Lock

from . import task_outline
from .files import RemError

_tickets = OrderedDict()
_lock = Lock()


def _binding(root, owner, text):
    return root, owner, hashlib.sha256(text.strip().encode()).digest()


def recognize(root: Path, owner: str, text: str) -> str:
    ticket = secrets.token_hex(16)
    with _lock:
        _tickets[ticket] = (_binding(root, owner, text), time.monotonic(), Future())
        while len(_tickets) > 32:
            _tickets.popitem(last=False)
    return ticket


def edit(root: Path, owner: str, request: dict) -> dict:
    text, ticket = request.get("text"), request.get("ticket")
    if (not isinstance(text, str) or not text.strip() or len(text.encode()) > 128000
            or not isinstance(ticket, str) or not re.fullmatch("[a-f0-9]{32}", ticket)):
        raise RemError("Expected a recognized task recording")
    binding = _binding(root, owner, text)
    with _lock:
        entry = _tickets.get(ticket)
        if entry and entry[0] == binding and time.monotonic() - entry[1] < 600:
            future = entry[2]
            start = not future.running() and not future.done()
            if start:
                future.set_running_or_notify_cancel()
        else:
            future = None
    if future is None:
        # The Host restarted or the device changed. Keep the saved transcript
        # usable, without granting arbitrary text a new model invocation.
        return task_outline.outline(text, root=root, local_only=True)
    if start:
        try:
            result = task_outline.outline(text, root=root)
        except Exception as exc:
            future.set_exception(exc)
            raise
        future.set_result(result)
    return dict(future.result(timeout=35))

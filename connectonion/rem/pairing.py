"""One-time codes that let the owner's other browsers and phones open the remote co rem (#3699).

Purpose: `co rem open --live --pair` mints a code and puts it in the link's fragment. The browser
  that opens the link is refused at CONNECT like any stranger, is asked for the code, sends it in
  its signed ONBOARD_SUBMIT, and becomes an administrator of this Host -- the same result as the
  owner typing `co trust admin add <its address>`, without reading a 66-character address off a phone.
LLM-Note:
  Dependencies: imports from [hashlib, hmac, json, secrets, time, pathlib] | imported by
    [network/host/ws_router/connect.py (pending), network/trust/ws_admin.py (redeem),
    rem/reader.py (mint)] | tested by [tests/unit/test_rem_remote_pairing.py]
  State: <notebook>/.state/remote-pair.json, mode 0600, holding the code's sha256 and its expiry.
    The code itself is never stored or logged.
  Security: one code at a time, spent by its first successful use, dead after PAIR_TTL seconds;
    128 random bits. The fragment never reaches O Chat's server; the code crosses the relay inside
    a signed frame, so whoever redeems it first is the browser that becomes admin -- a second
    browser with the same link is told the code is spent.
"""

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

GRANTS = ("admin", "reader")
PAIR_TTL = 600  # ten minutes: long enough to pick up a phone, short enough to forget about


def pair_path(root) -> Path:
    return Path(root) / ".state" / "remote-pair.json"


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def mint(root, now: float | None = None, grant: str = "admin") -> str:
    """A new code, replacing any earlier one. `grant` is what its one use gives: "admin" or "reader"."""
    if grant not in GRANTS:
        raise ValueError(f"unknown pairing grant: {grant}")
    code = ("r1_" if grant == "reader" else "") + secrets.token_urlsafe(16)
    # A running Host may predate grants. Its admin-only verifier must never match.
    record = {"sha256": "", "expires": (now or time.time()) + PAIR_TTL, "grant": grant}
    record["reader_sha256" if grant == "reader" else "sha256"] = _digest(code)
    path = pair_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(record, file)
    os.chmod(path, 0o600)
    return code


def _live(root, now):
    path = pair_path(root)
    if not path.is_file():
        return None
    saved = json.loads(path.read_text())
    if saved["expires"] < (now or time.time()):
        path.unlink(missing_ok=True)
        return None
    return saved


def pending(root, now: float | None = None) -> bool:
    """Is a code waiting to be used? Only then does a refused browser get asked for one."""
    return root is not None and _live(root, now) is not None


def redeem(root, code, now: float | None = None) -> str | None:
    """What the right code grants, once, within its ten minutes; the code is spent by that use."""
    saved = root is not None and isinstance(code, str) and code and _live(root, now)
    if not saved:
        return None
    grant = saved.get("grant", "admin")
    field = "reader_sha256" if grant == "reader" else "sha256"
    if grant not in GRANTS or not hmac.compare_digest(saved.get(field, ""), _digest(code)):
        return None
    pair_path(root).unlink(missing_ok=True)
    return grant

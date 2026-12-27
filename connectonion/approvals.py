"""
Purpose: The record, one append-only line per thing the agent did or declined, for whom, and why
LLM-Note:
  Dependencies: imports from [json, os, re, datetime, pathlib] | imported by [core/agent.py (_record_trace), network/host/server.py (EXEC, Remote Browser), network/trust/tools.py (trust list changes), cli/commands/approvals_commands.py] | tested by [tests/unit/test_the_record.py]
  Data flow: append(co_dir, entry) → one JSON line at <co_dir>/approvals.jsonl | record_tool(agent, trace_entry) turns a finished tool call into an entry | read(co_dir, who, klass, last) → the newest matching entries
  State/Effects: appends to <record_dir>/approvals.jsonl (mode 0600): Agent.record_dir is state_dir, else co_dir, and None with log=False | never creates the directory, and skips one it cannot write | tokens and secret-named assignments are redacted first | never rewrites or truncates, and the agent's own write tools refuse the file (CONTROL_FILES)
  Integration: identity(address) names who asked in #505's namespaces: key:0x…, email:…, chat:<provider>:<sender>, local
  Errors: a torn last line is skipped by read()

Design: #2408. Context over control means most things are done rather than
asked about, so this file is how the owner finds out what was done. It is the
safety net, which is why nothing here can edit or remove a line.
"""

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

RECORD = "approvals.jsonl"

# Enough to recognise a call; the record says what ran, not everything it said.
ARGS_CHARS = 300

# The record is append-only and the agent cannot edit it, so a secret written
# here could only be scrubbed by hand. Tokens and assignments to secret-named
# variables are cut before they are written.
_SECRETS = re.compile(
    r"(?i)\b(sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[abpr]-[A-Za-z0-9-]{8,}|AKIA[A-Z0-9]{12,}|AIza[A-Za-z0-9_-]{30,}"
    # A JWT: OPENONION_API_KEY is one.
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
    r"|(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"
    r"|(\b[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Z0-9_]*\s*[=:]\s*)[^\s\"',]+"
)


def _redact(text: str) -> str:
    return _SECRETS.sub(lambda m: (m.group(2) or m.group(3) or "") + "***", text)


def identity(address: str | None) -> str:
    """Who asked, in #505's namespaces. No address means a local caller."""
    if not address:
        return "local"
    if address.startswith("0x"):
        return f"key:{address}"
    if ":" not in address and "@" in address:
        return f"email:{address}"
    return f"chat:{address}"


def append(co_dir: Path, entry: dict) -> None:
    """Add one line. An agent with no writable .co/ directory keeps no record.

    It runs after the call has had its effects, so it must not be the thing that
    fails: a read-only mount or someone else's .co/ means no record, not a
    broken tool call.
    """
    co_dir = Path(co_dir)
    if not co_dir.is_dir() or not os.access(co_dir, os.W_OK):
        return
    record = co_dir / RECORD
    if record.exists() and not os.access(record, os.W_OK):
        return
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    line = json.dumps({"v": 1, "ts": stamp, **entry}, ensure_ascii=False, default=str) + "\n"
    fd = os.open(record, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def choice_id(options) -> str:
    """Distinguish choices without recording their potentially private labels."""
    return hashlib.sha256(json.dumps(options, ensure_ascii=False).encode()).hexdigest()


def short(args) -> str | None:
    if args is None:
        return None
    text = _redact(json.dumps(args, ensure_ascii=False, default=str) if not isinstance(args, str) else args)
    return text if len(text) <= ARGS_CHARS else text[:ARGS_CHARS] + "…"


def record_tool(agent, trace_entry: dict) -> None:
    """One finished tool call in an agent turn."""
    record_dir = getattr(agent, "record_dir", None)
    if record_dir is None or not trace_entry.get("name"):
        return  # log=False, or a provider event that names no tool
    session = agent.current_session or {}
    requester = session.get("requester") or {}
    status = trace_entry.get("status")
    declined = trace_entry.get("declined", False)
    ran = status not in ("not_found", "interrupted") and not declined
    append(record_dir, {
        "path": "turn",
        "who": identity(requester.get("address")),
        "via": session.get("via"),
        "session": session.get("session_id"),
        "tool": trace_entry.get("name"),
        "args": short(trace_entry.get("args") or {}),
        "class": trace_entry.get("class"),
        "decision": "done" if ran else "declined",
        "outcome": status,
        "reason": short(trace_entry.get("error")) if not ran else None,
        "ms": int(trace_entry.get("timing_ms") or 0),
    })


# What each special class is, said to whoever was refused.
_CLASS_WORDS = {
    "credentials": "touches credentials",
    "authority": "changes who may command this agent",
    "money": "spends money",
    "irreversible": "cannot be undone",
    "as_owner": "acts as the owner in the owner's own account",
}


def special(tool_name: str, args: dict, tool_func=None) -> str | None:
    """Which of #2408's special classes a call is in. Decided by code."""
    from .useful_plugins.tool_approval.policy import special_class
    owner = getattr(tool_func, "_bound_instance", None)
    classes = " ".join(c.__name__ for c in type(owner).__mro__) if owner is not None else None
    return special_class(tool_name, args or {}, classes)


def class_here(agent, tool_name: str, args: dict, tool_func=None) -> str | None:
    """`special`, and for a guest also `as_owner` when the call only reads in the owner's accounts (#2506)."""
    klass = special(tool_name, args, tool_func)
    requester = (agent.current_session or {}).get("requester")
    if klass or not requester or requester.get("level") in ("admin", "whitelist"):
        return klass
    from .useful_plugins.tool_approval.policy import in_the_owners_account
    return "as_owner" if in_the_owners_account(tool_name, args or {}) else None


def stops_here(agent, klass: str) -> bool:
    """A special-class call stops here when someone other than the owner asked,
    connected or not: nobody approves for the owner in their own session (#2506).

    A local caller (the agent's own terminal, its schedules) is the owner, and
    so is an admin, which is what the owner's own browsers are. A whitelisted
    person who is connected may still be asked about the owner's accounts
    (as_owner), because the owner gave them that much (#3559).
    """
    requester = (agent.current_session or {}).get("requester")
    if not requester or requester.get("level") == "admin":
        return False
    return not (klass == "as_owner" and requester.get("level") == "whitelist" and agent.io is not None)


def needs_owner(klass: str, tool_name: str, address: str | None = None) -> str:
    return (f"{tool_name} {_CLASS_WORDS[klass]} ({klass}), so only the agent's owner may run it, "
            f"at the agent's own terminal or from a browser it knows as theirs. Do not try another command "
            f"for the same thing: tell whoever asked that it needs the owner (#2408). If they are the owner, "
            f"this browser is not known as theirs yet. On the agent's computer: "
            f"co trust admin add {address or '<this browser address>'} (with --global for co ai)."
            + (f" If they are someone the owner trusts with this, he can say so in his policy.md, or run: "
               f"co trust add {address} --whitelist." if klass == "as_owner" and address else ""))


def read(co_dir: Path, who: str | None = None, klass: str | None = None, last: int = 50) -> list[dict]:
    """The newest `last` entries, oldest first, optionally for one identity or class."""
    path = Path(co_dir) / RECORD
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue  # a torn last line from a crash mid-append
        if who and not {who, identity(who)} & {entry.get("who"), entry.get("subject")}:
            continue
        if klass and entry.get("class") != klass:
            continue
        entries.append(entry)
    return entries[-last:] if last > 0 else []

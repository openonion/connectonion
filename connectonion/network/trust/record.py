"""
Purpose: The flow record: one append-only file that says what went to whom, who decided, and why
LLM-Note:
  Dependencies: stdlib only | imported by [nodes.py, flow.py, rem/policy.py] | tested by [tests/unit/test_policy_flow.py]
  Data flow: append(root, flow=…, what=…, to=…) → one JSON line in <notebook>/.state/flows.jsonl → rows(root)
  State/Effects: appends under an exclusive flock, fsynced; never rewrites or deletes a line
  Integration: exposes append, extend, rows, now | DD-082 "one record"

A row:

| Field | Value |
| --- | --- |
| `id` | `f-<UTC date>-<n>`: what an `open` entry cites as its evidence |
| `at` | ISO time, UTC |
| `flow` | `tell`, `hand`, `store`, `process`; `share` (someone may read a project); or a decision about the policy itself: `never`, `unnever`, `trust`, `answer` |
| `what` | `[{title, page?, tags?, level?}]` |
| `to` | the node ids asked for |
| `reached` | everyone who can see it once it is there (the audience), when it was computed |
| `via` | the channel or tool it leaves by |
| `class` | `recoverable`, `low`, `high`, `denied` |
| `outcome` | `allow`, `ask`, `deny` |
| `decided_by` | `rule` (code), `agent` (the judge), `owner` |
| `rule` | the line or fact that settled it |
| `source` | `system` (asked before it left) or `observed` (found afterwards in what a send path kept) |
| `ref` | for an `answer`: the id of the `ask` it answers. Otherwise what the row is about, in the caller's own key: `decision:drafts:<id>` for a decision, `drafts:<id>` or `approvals:<id>` for a delivery (also the old file's key for `observed`) |

The same flow asked twice is two rows. The record is what happened, not a cache.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _file(root: Path) -> Path:
    return Path(root) / '.state' / 'flows.jsonl'


def rows(root: Path) -> list[dict]:
    path = _file(root)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def _lock(handle) -> None:
    """One writer at a time, in this process or another. Blocks until the file is free.

    POSIX locks the whole file. Windows has no fcntl: msvcrt locks one byte, and LK_LOCK retries for ten
    seconds before raising, which for a write this short is a real failure and is left to surface.
    """
    if os.name == 'nt':
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX)


def extend(root: Path, new: list[dict]) -> list[dict]:
    """Append many rows in one step: one lock, one read for the counter, one sync. Each row may carry its own
    `at`; ids are still per day and count up from what is already there."""
    if not new:
        return []
    path = _file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + '.lock'), 'a+b') as held:
        if not held.tell():
            held.write(b'\0')
            held.flush()
        _lock(held)
        count, written = len(rows(root)), []
        with open(path, 'a', encoding='utf-8') as out:
            for number, fields in enumerate(new, count + 1):
                at = fields.get('at') or now()
                row = {'source': 'system', **fields, 'id': f'f-{at[:10].replace("-", "")}-{number}', 'at': at}
                out.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
                written.append(row)
            out.flush()
            os.fsync(out.fileno())
    return written


def append(root: Path, *, at: str = None, **fields) -> dict:
    """Append one row and return it with its id. The lock makes the id's counter and the line one step.

    The lock is on a file beside the record, held until the row is on disk, so the record itself is only
    ever opened for reading and for appending.
    """
    return extend(root, [{**fields, **({'at': at} if at else {})}])[0]

"""
Purpose: The flow record: one append-only file that says what went to whom, who decided, and why
LLM-Note:
  Dependencies: stdlib only | imported by [nodes.py, flow.py, rem/policy.py] | tested by [tests/unit/test_policy_flow.py]
  Data flow: append(root, flow=…, what=…, to=…) → one JSON line in <notebook>/.state/flows.jsonl → rows(root)
  State/Effects: appends under an exclusive flock, fsynced; never rewrites or deletes a line
  Integration: exposes append, rows, now | DD-082 "one record"

A row:

| Field | Value |
| --- | --- |
| `id` | `f-<UTC date>-<n>`: what an `open` entry cites as its evidence |
| `at` | ISO time, UTC |
| `flow` | `tell`, `hand`, `store`, `process`; or a decision about the policy itself: `never`, `unnever`, `trust`, `answer` |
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


def append(root: Path, *, at: str = None, **fields) -> dict:
    """Append one row and return it with its id. The lock makes the id's counter and the line one step."""
    path = _file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Imported here: reading the record must work where there is no fcntl (the reader opens on Windows too);
    # only appending needs the lock.
    import fcntl
    with open(path, 'a+', encoding='utf-8') as out:
        fcntl.flock(out, fcntl.LOCK_EX)
        out.seek(0)
        count = sum(1 for line in out if line.strip())
        at = at or now()
        row = {'id': f'f-{at[:10].replace("-", "")}-{count + 1}', 'at': at, 'source': 'system', **fields}
        out.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
        out.flush()
        os.fsync(out.fileno())
    return row

"""Preflight the policy portion of the notebook SQLite migration."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from yaml import YAMLError

from ..network.trust import nodes, record
from .files import RemError

SCHEMA = """
CREATE TABLE policy_files (path TEXT PRIMARY KEY, markdown BLOB NOT NULL);
CREATE TABLE flows (
    id TEXT PRIMARY KEY NOT NULL, position INTEGER NOT NULL UNIQUE,
    data TEXT NOT NULL CHECK (json_valid(data))
);
"""


def _files(root):
    paths = sorted(path for folder in nodes.KINDS for path in (root / folder).glob("*" + nodes.SUFFIX))
    if (global_policy := root / "policy.md").is_file():
        paths.append(global_policy)
    for path in paths:
        if path.is_symlink() or path.parent.is_symlink():
            raise RemError("Copy linked policy files into the notebook before migration.")
        yield path.relative_to(root).as_posix(), path.read_bytes()


def _encode(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _stage(db, files, flows):
    db.executescript(SCHEMA)
    with db:
        db.executemany("INSERT INTO policy_files VALUES (?, ?)", files)
        for position, row in enumerate(flows):
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise RemError(f"Policy flow row {position + 1} needs a non-empty id.")
            try:
                db.execute("INSERT INTO flows VALUES (?, ?, ?)", (row["id"], position, _encode(row)))
            except sqlite3.IntegrityError:
                raise RemError(f"Policy flow row {position + 1} repeats an id.") from None
    return (db.execute("SELECT path, markdown FROM policy_files ORDER BY path").fetchall(),
            [json.loads(data) for data, in db.execute("SELECT data FROM flows ORDER BY position")])


def _same_scope(decision, entry):
    topic = entry.get("topic", "").strip().casefold()
    tags = {str(tag).strip().casefold() for tag in entry.get("tags", [])}
    return any(str(fact.get("title", "")).strip().casefold() == topic
               and tags == {str(tag).strip().casefold() for tag in fact.get("tags", [])}
               for fact in decision.get("what", []))


def _evidence(policies, rows):
    counts = {"explicit_open": 0, "observed_only": 0, "unbound_open": 0}
    by_id = {row["id"]: row for row in rows}
    for policy in policies:
        for entry in policy.open:
            row = by_id.get(entry.get("evidence"), {})
            if (row.get("decided_by") != "owner" or policy.id not in row.get("to", [])
                    or row.get("outcome") != "allow"):
                counts["unbound_open"] += 1
            elif row.get("flow") != "open":
                counts["observed_only"] += 1
            elif _same_scope(row, entry):
                counts["explicit_open"] += 1
            else:
                counts["unbound_open"] += 1
    return counts


def _cache_only_never(root, policies, rows):
    cached, active = nodes.index(root).get("nodes", {}), set()
    for row in rows:
        if row.get("decided_by") == "owner" and row.get("flow") in ("never", "unnever"):
            for target in row.get("to", []):
                for fact in row.get("what", []):
                    active.add((target, fact.get("title", "")))
    return sum(term not in policy.never and (policy.id, term) not in active
               for policy in policies for term in cached.get(policy.id, {}).get("never", []))


def dry_run(root):
    """Round-trip the migration inputs and count rules that need an explicit decision."""
    root = Path(root)
    if not root.is_dir():
        raise RemError("Choose an existing notebook with --root before checking policy storage.")
    if (root / ".state").is_symlink() or record._file(root).is_symlink():
        raise RemError("Copy linked policy flow state into the notebook before migration.")
    try:
        files, rows, policies = sorted(_files(root)), record.rows(root), nodes.load(root)
    except (OSError, ValueError, YAMLError) as error:
        raise RemError(f"Check the notebook's policy files and flow record before migrating ({type(error).__name__}).") from None
    with closing(sqlite3.connect(":memory:")) as db:
        exported = _stage(db, files, rows)
    with closing(sqlite3.connect(":memory:")) as db:
        replayed = _stage(db, *exported)
    if exported != (files, rows) or replayed != exported:
        raise RemError("Policy files or flow rows changed during the SQLite round trip.")
    return {"policy_files": len(files), "flows": len(rows), "cache_only_never": _cache_only_never(root, policies, rows),
            **_evidence(policies, rows)}

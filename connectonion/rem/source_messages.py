"""Private, rebuildable projection of retained originals. Never a discovery or search API."""

import json
import sqlite3
from pathlib import Path

from .files import state_path
from .store_messages import archived_message, owner_addresses


def _stamp(root, path):
    try:
        info = state_path(root, path).stat()
        return info.st_mtime_ns, info.st_size
    except FileNotFoundError:
        return None


def _inputs(db, root):
    from .chat import WECHAT_CITATION

    owners = owner_addresses(root)
    for key, provider, thread, sender, time, subject, path in db.execute(
        """SELECT id,source,thread,sender,time,subject,body_path FROM messages
           WHERE source IN ('gmail','outlook') AND body_path IS NOT NULL AND body_line IS NULL"""
    ):
        direction = "unknown"
        if owners and sender:
            direction = "outgoing" if sender in owners else "incoming"
        yield key, provider, path, (thread, direction, sender, time, subject)
    for path in state_path(root, "chat-sources").glob("*.json"):
        key = "wechat:" + path.stem
        if WECHAT_CITATION.fullmatch(key) and not path.is_symlink():
            yield key, "wechat", "chat-sources/" + path.name, ()


def sync_source_messages(db: sqlite3.Connection, root: Path) -> None:
    from .chat import wechat_context

    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS source_messages (
            id TEXT PRIMARY KEY, provider TEXT NOT NULL, thread TEXT, direction TEXT,
            sender TEXT, time TEXT, subject TEXT, recipients TEXT, body TEXT NOT NULL,
            metadata TEXT, path TEXT NOT NULL, mtime_ns INTEGER, size INTEGER, headers TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS source_thread ON source_messages(provider,thread,time,id)")
        old = {
            key: (path, (mtime, size), headers)
            for key, path, mtime, size, headers in db.execute(
                "SELECT id,path,mtime_ns,size,headers FROM source_messages"
            )
        }
        for key, provider, path, fields in _inputs(db, root):
            stamp = _stamp(root, path)
            if not stamp:
                continue
            headers = json.dumps(fields)
            if old.get(key) == (path, stamp, headers):
                old.pop(key)
                continue
            if provider == "wechat":
                saved = wechat_context(root, key, True)
                if not saved:
                    continue
                fields = (
                    saved.get("thread") or key,
                    saved.get("direction", "unknown"),
                    saved.get("sender", ""),
                    saved.get("time", ""),
                    "",
                )
                body = saved.get("excerpt")
                metadata = {"truncated": bool(saved.get("truncated"))}
            else:
                saved = archived_message(root, {"source": provider, "body_path": path, "id": key})
                if not saved:
                    continue
                body = saved.get("body")
                metadata = {
                    k: saved[k]
                    for k in ("from", "input_scope", "body_format", "fetched_at", "retained_at")
                    if k in saved
                }
                fields = (*fields[:-1], saved.get("subject") or fields[-1])
            if not isinstance(body, str):
                continue
            recipients = {k: saved.get(k) or [] for k in ("to", "cc")}
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR REPLACE INTO source_messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, provider, *fields, json.dumps(recipients), body, json.dumps(metadata), path, *stamp, headers),
            )
            old.pop(key, None)
        if old and not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        db.executemany("DELETE FROM source_messages WHERE id=?", ((key,) for key in old))


def retained(db: sqlite3.Connection | None, root: Path, key: str, *, private: bool) -> dict | None:
    """Resolve only after citation selection. A changed or removed archive invalidates the copy."""
    if db is None or (not private and key.startswith("wechat:")):
        return None
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_messages'").fetchone():
        return None
    row = db.execute("SELECT * FROM source_messages WHERE id=?", (key,)).fetchone()
    if not row or _stamp(root, row["path"]) != (row["mtime_ns"], row["size"]):
        return None
    data = dict(json.loads(row["metadata"]), direction=row["direction"])
    if row["provider"] == "wechat":
        return dict(
            data, source="wechat", thread=row["thread"], time=row["time"], sender=row["sender"], excerpt=row["body"]
        )
    return dict(data, **json.loads(row["recipients"]), subject=row["subject"], body=row["body"])

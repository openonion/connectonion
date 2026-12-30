"""Read an explicitly selected, closed plaintext export. No discovery or native client access."""
import heapq
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path, PureWindowsPath

import zstandard

from . import wechat


class SnapshotError(Exception):
    pass


def _check(path, directory=False):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise SnapshotError("links and junctions are not supported")
    if not directory and info.st_nlink > 1:
        raise SnapshotError("hard links are not supported")
    if not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode):
        raise SnapshotError("expected a local directory or regular file")


def _segment(name):
    return (name and not name.endswith((" ", ".")) and not PureWindowsPath(name).is_reserved()
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name))


def _storage(root, account):
    if not _segment(account):
        raise SnapshotError("choose one account directory name")
    path = Path(root)
    # Windows normalizes mixed separators into UNC paths. Reject them before
    # even asking the OS for a drive type, which can touch a remote share.
    if (not path.is_absolute() or root.startswith("//") or
            (path.drive and not re.fullmatch("[A-Za-z]:", path.drive)) or
            not all(_segment(p) for p in path.parts[1:])):
        raise SnapshotError("choose an absolute local directory without traversal")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
            raise SnapshotError("choose a local disk")
    for parent in [*reversed(path.parents), path]:
        _check(parent, directory=True)
    try:
        _check(path / account, directory=True)
    except FileNotFoundError:
        raise SnapshotError("account directory missing") from None
    data = path / account / "db_storage"
    _check(data, directory=True)
    for folder in ("contact", "session", "message"):
        _check(data / folder, directory=True)
    return data


@contextmanager
def _open(file, table):
    _check(file)
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            file.with_name(file.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise SnapshotError("sidecar present. Use a closed, standalone export")
    with file.open("rb") as stream:
        header = stream.read(20)
        if header[:16] != b"SQLite format 3\0" or header[18:] != b"\1\1":
            raise SnapshotError("unsupported file. Use a plaintext SQLite export in rollback mode")
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 << 20)
        db.row_factory = sqlite3.Row
        tables = set()
        for name, sql in db.execute("SELECT name, sql FROM sqlite_master WHERE type IN ('view','table')"):
            if not re.match(r"CREATE\s+TABLE\s", sql or "", re.I):
                raise SnapshotError("unsupported schema. Use ordinary tables")
            tables.add(name)
        if table not in tables:
            raise SnapshotError("unsupported schema. Required table missing")
        yield db, tables


def _text(value, compressed=0):
    if isinstance(value, bytes) and (compressed == 4 or value.startswith(b"\x28\xb5\x2f\xfd")):
        if zstandard.frame_content_size(value) > 4 << 20:
            raise SnapshotError("unsupported message size")
        value = zstandard.ZstdDecompressor(max_window_size=8192).decompress(value, max_output_size=4 << 20)
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return "".join(c for c in (value or "") if c.isprintable() or c in "\n\t")


def _messages(file, known, chat):
    with _open(file, "Name2Id") as (db, tables):
        senders = dict(db.execute("SELECT rowid, user_name FROM Name2Id"))
        chats = {wechat.message_table(u): u for u in [*known, *senders.values()]}
        names = sorted(t for t in tables if re.fullmatch("Msg_[0-9a-f]{32}", t))
        if not names:
            raise SnapshotError("unsupported message schema")
        has_messages = False
        for name in names:
            username = chats.get(name)
            if not username:
                raise SnapshotError("message table missing its chat identity")
            if not has_messages:
                has_messages = db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone() is not None
            if chat and username != chat:
                continue
            for mid, kind, at, sender, body, flag in db.execute(
                    f'SELECT local_id, local_type, create_time, real_sender_id, message_content, '
                    f'WCDB_CT_message_content FROM "{name}"'):
                millis = int(at) if int(at) >= 10**11 else int(at) * 1000
                text = _text(body, flag) if kind & 65535 in (1, 49, 10000) else ""
                row = wechat._row(mid, username, known, millis // 1000, kind, text, senders.get(sender, ""))
                yield millis, int(mid), row
        if not has_messages:
            raise SnapshotError("empty message shard. Check the export")


def _select(who, recent, known):
    if who.isdecimal() and 1 <= int(who) <= len(recent):
        return recent[int(who) - 1]["username"]
    if who in known:
        return who
    matches = [uid for uid, name in known.items() if name == who]
    if len(matches) > 1:
        raise SnapshotError("ambiguous name. Choose an account ID: " + ", ".join(matches[:10]))
    return matches[0] if matches else who


def query(root, account, command, limit=20, words=""):
    """Finish the requested scan before returning any output, even on a late shard error."""
    if not 1 <= limit <= 1000:
        raise SnapshotError("choose --limit between 1 and 1000")
    try:
        data = _storage(root, account)
        with _open(data / "contact/contact.db", "contact") as (db, _):
            contacts = wechat.contacts(db)
        for contact in contacts:
            for key, value in contact.items():
                contact[key] = " ".join(_text(value).splitlines())
        if command == "contacts":
            return contacts
        known = {r["username"]: r["name"] for r in contacts}
        with _open(data / "session/session.db", "SessionTable") as (db, _):
            recent = [dict(username=u, summary=_text(s)) for u, s in db.execute(
                "SELECT username, summary FROM SessionTable WHERE is_hidden=0 "
                "ORDER BY sort_timestamp DESC, username LIMIT ?", (1000,))]
        if not recent and not contacts:
            raise SnapshotError("empty contacts and sessions. Check the export")
        for item in recent:
            known.setdefault(item["username"], item["username"])
        if command == "recent":
            return [f"{i}  {known[r['username']]}  {r['username']}  {r['summary'][:60]}"
                    for i, r in enumerate(recent[:limit], 1)]
        files = sorted(p for p in (data / "message").iterdir() if re.fullmatch("message_[0-9]+[.]db", p.name))
        if not files or len(files) > 256:
            raise SnapshotError("missing message shards or too many (maximum 256)")
        chat = _select(words, recent, known) if command == "read" else None
        rows = (entry for file in files for entry in _messages(file, known, chat))
        if command == "doctor":
            return [f"Offline export: {len(files)} shards, {sum(1 for _ in rows)} messages"]
        needle = words.casefold() if command == "search" else ""
        hits = (x for x in rows if needle in (x[2]["text"] + " " + x[2].get("title", "")).casefold())
        result = heapq.nlargest(limit, hits, key=lambda x: x[:2])
        if chat:
            result.reverse()
        return [f"{r['at']}  {r['chat']}  {r['sender_name'] or r['sender'] or '?'}  "
                f"{r['text']} {r.get('title', '')}".rstrip() for _, _, r in result]
    except FileNotFoundError:
        raise SnapshotError("missing export directory or database") from None
    except sqlite3.Error as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise SnapshotError("locked database. Use a closed copy") from None
        raise SnapshotError("unsupported or corrupt SQLite schema") from None
    except OSError:
        raise SnapshotError("unreadable or locked export. Check access to the copy") from None
    except (TypeError, AttributeError, ValueError, OverflowError, zstandard.ZstdError):
        raise SnapshotError("unsupported data in export") from None

"""
Purpose: iMessage as an inbox (experimental, macOS only) — `co imessage listen` polls the local Messages database and writes each new message to ~/.co/inbox/imessage; replies go out through the Messages app
LLM-Note:
  Dependencies: imports from [json, os, sqlite3, subprocess, sys, time, pathlib, inbox/__init__.py (ListenerStopped), inbox/store.py] | imported by [inbox/__init__.py via provider(), inbox/imessage_history.py] | tested by [tests/unit/test_inbox_imessage.py]
  Data flow: run(inbox) → every CO_IMESSAGE_EVERY seconds: SELECT message rows with ROWID > the saved cursor from ~/Library/Messages/chat.db (opened read-only) → incoming rows → to_message() → inbox.deliver(); the owner's own rows → inbox.record_own() → cursor saved after the batch | send() → osascript with Messages' AppleScript, text and recipient passed as `on run argv` arguments → the new message's guid, read back from chat.db
  State/Effects: reads CO_IMESSAGE_DB (default ~/Library/Messages/chat.db) and CO_IMESSAGE_EVERY | never writes to chat.db: the URI is mode=ro | writes imessage-cursor.json in the inbox directory (the last ROWID handled) and connection.json on every transition | a first listen starts from the newest message, so years of history are not queued | send() runs osascript, which can launch Messages and makes macOS ask once for Automation permission
  Integration: message ids are message.guid (globally unique); chat ids are chat.guid (`iMessage;-;+61…` direct, `iMessage;+;chat…` group, `any;-;…` on newer macOS), which `send` takes back with `chat id`; a bare phone number or email is sent to that participant of the iMessage account | text falls back to the NSString inside attributedBody, where newer macOS keeps it | Tapbacks, edits and group events (associated_message_type, item_type) are not messages and are skipped | a group message is queued with mentioned=false, so a host.yaml listen with the default mention_only never answers a group as the owner
  Errors: check() says when this is not macOS, when the database is missing or unreadable (Full Disk Access), when Messages is not signed in, and when Automation is not allowed | a database that cannot be opened mid-run ends the listener with ListenerStopped (only a person can grant access); a busy or locked database is retried | send() raises RuntimeError with Messages' own words and the next step
"""

import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Optional

from . import ListenerStopped
from .store import Inbox, Message, iso_utc

DEFAULT_DB = "~/Library/Messages/chat.db"
DEFAULT_EVERY = 2.0
MIN_EVERY = 0.5
# Rows read per round; anything beyond waits for the next round.
BATCH = 500
# Apple's epoch, 2001-01-01, in Unix seconds. Since macOS 10.13 `date` counts
# nanoseconds from it; before that, seconds.
APPLE_EPOCH = 978307200
# How long send() looks in chat.db for the row Messages wrote for its message.
SENT_LOOKUP_SECONDS = 5.0
ISSUES = "https://github.com/openonion/connectonion/issues"

# The columns the listener reads. Older macOS lacks some of them; a missing one
# reads as NULL instead of failing the query.
_COLUMNS = ("guid", "text", "attributedBody", "date", "is_from_me", "service",
            "cache_has_attachments", "associated_message_type", "item_type",
            "thread_originator_guid")

# The AppleScript. Everything a caller typed arrives through argv: nothing is
# ever pasted into the script source, so a quote or a newline in a message is
# text, not code. The kind comes first, so getopt in osascript stops there and
# a message starting with "-" is never read as an option.
_SEND = (
    "on run argv",
    "set theKind to item 1 of argv",
    "set theTarget to item 2 of argv",
    "set theText to item 3 of argv",
    'tell application "Messages"',
    'if theKind is "chat" then',
    "send theText to chat id theTarget",
    "else",
    "set theAccount to 1st account whose service type = iMessage",
    "send theText to participant theTarget of theAccount",
    "end if",
    "end tell",
    "end run",
)
_SIGNED_IN = ('tell application "Messages" to return count of '
              '(every account whose service type is iMessage and enabled is true)',)

_KINDS = (("image/", "image"), ("video/", "video"), ("audio/", "audio"))


def _seconds(value: str) -> float:
    try:
        return max(float(value), MIN_EVERY)
    except ValueError:
        raise ValueError(f"CO_IMESSAGE_EVERY={value!r} is not a number of seconds") from None


def apple_time(value) -> str:
    """chat.db's `date` as the inbox's ISO time."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return iso_utc()
    if number > 10**11:  # nanoseconds (macOS 10.13 and later)
        number = number / 1e9
    return iso_utc(APPLE_EPOCH + number)


def decode_attributed_body(blob) -> Optional[str]:
    """The plain text inside an `attributedBody`, or None.

    Newer macOS often leaves `text` NULL and keeps the words only in this
    column: an NSAttributedString in Apple's typedstream format. The string is
    the first NSString in it, written as a length and then UTF-8 bytes; the
    length is one byte, or 0x81 and two bytes, or 0x82 and four, little-endian.
    Reading just that is enough for the words; styles and mentions are left.
    """
    if not blob:
        return None
    data = bytes(blob)
    start = data.find(b"NSString")
    if start < 0:
        return None
    marker = data.find(b"\x84\x01+", start)
    if marker < 0:
        return None
    at = marker + 3
    if at >= len(data):
        return None
    size, at = data[at], at + 1
    if size == 0x81:
        size, at = int.from_bytes(data[at:at + 2], "little"), at + 2
    elif size == 0x82:
        size, at = int.from_bytes(data[at:at + 4], "little"), at + 4
    text = data[at:at + size].decode("utf-8", "replace")
    return text or None


def is_chat_id(value: str) -> bool:
    """A chat.guid (`iMessage;-;+61…`, `iMessage;+;chat…`, `any;-;…`) rather
    than a phone number or an email."""
    parts = value.split(";")
    return len(parts) == 3 and parts[1] in ("-", "+") and bool(parts[2])


class IMessage:
    """The Messages app on this Mac, signed in to the owner's Apple ID."""

    name = "imessage"
    unwired = {
        "edit": "Messages' AppleScript has no command to edit a sent message,",
        "delete": "Messages' AppleScript has no command to unsend a message,",
        "react": "Messages' AppleScript has no command for Tapbacks,",
    }

    def __init__(self, db: Optional[str] = None, platform: Optional[str] = None, runner=subprocess.run):
        self.db = Path(os.path.expanduser(db or os.environ.get("CO_IMESSAGE_DB") or DEFAULT_DB))
        self.platform = platform or sys.platform
        self.runner = runner

    # ---- setup -------------------------------------------------------------

    def missing(self) -> list:
        """What stops every verb: not a Mac, or a database this process cannot read."""
        if self.platform != "darwin":
            return [f"co imessage works only on macOS: it reads the Messages database of a Mac signed in "
                    f"to iMessage, and this machine is {self.platform}. Next: run co imessage check on that Mac"]
        return self._database_problems()

    def check(self) -> list:
        problems = self.missing()
        if problems:
            return problems
        try:
            if os.environ.get("CO_IMESSAGE_EVERY"):
                _seconds(os.environ["CO_IMESSAGE_EVERY"])
        except ValueError as exc:
            return [f"{exc}. Next: unset CO_IMESSAGE_EVERY, or set it to seconds like 5"]
        return self._account_problems()

    def acting_as(self) -> str:
        return f"your Apple ID in Messages on this Mac · {self.db}"

    def _no_access(self) -> str:
        return (f"macOS will not let this process read {self.db}. Give Full Disk Access to the app co runs in "
                "(Terminal, iTerm, your editor or your agent's app): System Settings > Privacy & Security > "
                "Full Disk Access, then quit and reopen that app. Next: co imessage check")

    def _database_problems(self) -> list:
        # open(), not exists(): without Full Disk Access macOS refuses even a
        # stat inside ~/Library/Messages, and exists() reads that as "no file",
        # which would send the owner off to sign in when they need a permission.
        try:
            with open(self.db, "rb"):
                pass
        except FileNotFoundError:
            return [f"No Messages database at {self.db}. Open Messages on this Mac and sign in with your "
                    "Apple ID (Messages > Settings > iMessage). Next: co imessage check"]
        except PermissionError:
            return [self._no_access()]
        try:
            with self.connect() as db:
                db.execute("SELECT ROWID FROM message LIMIT 1").fetchall()
        except sqlite3.DatabaseError as exc:
            if "no such table" in str(exc) or "not a database" in str(exc):
                return [f"{self.db} is not a Messages database ({exc}). Next: unset CO_IMESSAGE_DB"]
            return [self._no_access()]
        return []

    def _account_problems(self) -> list:
        """Whether Messages is signed in to iMessage, asked of Messages itself.

        This is the one check that talks to the app, so it is also where macOS
        first asks whether the terminal may control Messages."""
        try:
            done = self._osascript(_SIGNED_IN, [], timeout=60)
        except subprocess.TimeoutExpired:
            return ["Messages did not answer within a minute; macOS may be waiting for you to allow "
                    "Automation in a dialog. Answer it, then run the check again. Next: co imessage check"]
        if done.returncode != 0:
            return [self._script_failure(done.stderr)]
        if (done.stdout or "").strip() in ("", "0"):
            return ["Messages is not signed in to iMessage on this Mac. Open Messages > Settings > iMessage "
                    "and sign in with your Apple ID. Next: co imessage check"]
        return []

    # ---- inbound -----------------------------------------------------------

    def run(self, inbox: Inbox, *, raw: bool = False, sleep=time.sleep, rounds: Optional[int] = None) -> None:
        """Poll chat.db forever, writing every new message. Blocks.

        `rounds` and `sleep` exist for tests; the CLI passes neither."""
        every = _seconds(os.environ["CO_IMESSAGE_EVERY"]) if os.environ.get("CO_IMESSAGE_EVERY") else DEFAULT_EVERY
        cursor = self._load(inbox)
        own = {row.get("id") for row in inbox.own_records()}
        delay = every
        connected = False
        done = 0
        while rounds is None or done < rounds:
            done += 1
            try:
                if cursor is None:
                    # A first listen starts now: a Mac with ten years of
                    # Messages must not queue ten years for an agent.
                    cursor = self._newest()
                    self._save(inbox, cursor)
                    inbox.log(f"first listen: starting after message {cursor}")
                cursor = self._round(inbox, cursor, own, raw)
            except sqlite3.DatabaseError as exc:
                if not self._busy(exc):
                    self._stop(inbox, f"{self._no_access()} ({exc})")
                inbox.log(f"chat.db busy ({exc}); retrying in {delay:.0f}s")
                if connected:
                    inbox.record_connection("disconnected", account=self.acting_as(), reason=str(exc))
                    connected = False
                sleep(delay)
                delay = min(delay * 2, 60.0)
                continue
            except PermissionError as exc:
                self._stop(inbox, f"{self._no_access()} ({exc})")
            delay = every
            if not connected:
                inbox.record_connection("connected", account=self.acting_as())
                connected = True
            if rounds is None or done < rounds:
                sleep(every)

    def _round(self, inbox: Inbox, cursor: int, own: set, raw: bool) -> int:
        with self.connect() as db:
            rows = self._rows_after(db, cursor)
            if not rows:
                newest = self._newest(db)
                if newest < cursor:
                    # chat.db was replaced (a restored Mac, a reset): its ROWIDs
                    # start again, and waiting for them to pass the old cursor
                    # would mean waiting for messages that are already here.
                    inbox.log(f"chat.db restarted below the cursor ({newest} < {cursor}); following from {newest}")
                    self._save(inbox, newest)
                    return newest
                return cursor
            for row in rows:
                self._take(inbox, db, row, own, raw)
                cursor = max(cursor, row["ROWID"])
        # Saved only after the whole batch: a crash repeats it, and the inbox's
        # own dedup drops what it already wrote.
        self._save(inbox, cursor)
        return cursor

    def _take(self, inbox: Inbox, db, row, own: set, raw: bool) -> None:
        try:
            message = self.to_message(row, db=db, raw=raw)
        except Exception as exc:
            # One row we cannot read is one log line, not a listener that
            # stops on the same row forever.
            inbox.log(f"message {row['ROWID']} not understood ({type(exc).__name__}: {exc}); skipped")
            return
        if message is None:
            return
        if row["is_from_me"]:
            # Typed on the owner's iPhone or Mac, or sent by co itself: kept as
            # a record (`log` shows it, marked from_me) and never queued, so
            # nothing answers the owner's own words.
            if message.id not in own:
                inbox.record_own(message)
                own.add(message.id)
            return
        if inbox.deliver(message, raw=raw):
            inbox.log(f"received {message.id} chat={message.chat} sender={message.sender}")

    def _rows_after(self, db, cursor: int) -> list:
        return self.rows(db, "m.ROWID > ? GROUP BY m.ROWID ORDER BY m.ROWID LIMIT ?", (cursor, BATCH))

    @staticmethod
    def rows(db, where: str, params) -> list:
        """The message rows to_message() reads. Shared with imessage_history, so
        a message reads the same whether it just arrived or is years old."""
        present = {r[1] for r in db.execute("PRAGMA table_info(message)")}
        picked = ", ".join(f"m.{c}" if c in present else f"NULL AS {c}" for c in _COLUMNS)
        query = (f"SELECT m.ROWID AS ROWID, {picked}, h.id AS handle, c.guid AS chat_guid, "
                 "c.display_name AS chat_name, c.style AS chat_style "
                 "FROM message m "
                 "LEFT JOIN handle h ON h.ROWID = m.handle_id "
                 "LEFT JOIN chat_message_join j ON j.message_id = m.ROWID "
                 f"LEFT JOIN chat c ON c.ROWID = j.chat_id WHERE {where}")
        return db.execute(query, params).fetchall()

    def to_message(self, row, *, db=None, raw: bool = False) -> Optional[Message]:
        """One chat.db row as a Message, or None for what is not a message:
        a Tapback, an edit, a group rename, or a row with nothing in it."""
        if row["associated_message_type"] or row["item_type"]:
            return None
        text = row["text"] or decode_attributed_body(row["attributedBody"]) or ""
        # U+FFFC is where an attachment sits in the text; alone, it is no words.
        text = text.replace("\ufffc", "").strip()
        kind = "text"
        attachments = self.attachments(db, row["ROWID"]) if db is not None and row["cache_has_attachments"] else []
        if attachments:
            kind = next((k for prefix, k in _KINDS if (attachments[0].get("mime") or "").startswith(prefix)),
                        "document")
            text = text or f"[{kind}]"
        elif not text:
            if not row["attributedBody"]:
                return None
            # Words we could not get out of the blob: say so, rather than
            # queue an empty message or drop one a person actually sent.
            text, kind = "[message text could not be read]", "unreadable"
        group = row["chat_style"] == 43 or ";+;" in (row["chat_guid"] or "")
        handle = row["handle"] or ""
        record = None
        if raw:
            record = {k: row[k] for k in row.keys() if k != "attributedBody"}
        return Message(
            id=row["guid"],
            chat=row["chat_guid"] or handle,
            sender="me" if row["is_from_me"] else handle,
            text=text,
            kind=kind,
            at=apple_time(row["date"]),
            mentioned=not group,
            chat_type="group" if group else "direct",
            quoted=self._quoted(db, row["thread_originator_guid"]) if db is not None else None,
            attachments=attachments or None,
            media=self._media(attachments[0]) if attachments else None,
            raw=record,
        )

    @staticmethod
    def attachments(db, rowid: int) -> list:
        rows = db.execute(
            "SELECT a.filename, a.mime_type, a.transfer_name FROM attachment a "
            "JOIN message_attachment_join j ON j.attachment_id = a.ROWID WHERE j.message_id = ?",
            (rowid,)).fetchall()
        return [{"name": r["transfer_name"] or "", "mime": r["mime_type"] or "",
                 "path": os.path.expanduser(r["filename"]) if r["filename"] else ""} for r in rows]

    @staticmethod
    def _media(attachment: dict) -> Optional[dict]:
        """The file is already on this Mac; say where, so nothing is downloaded."""
        path = attachment.get("path")
        if not path:
            return None
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            # iCloud keeps older attachments in the cloud until opened.
            return {"error": f"not on this Mac ({type(exc).__name__}); open it in Messages to download it"}
        return {"path": path, "mime": attachment.get("mime") or "", "size": size}

    def _quoted(self, db, guid: Optional[str]) -> Optional[dict]:
        """The message an inline reply answers, from chat.db itself."""
        if not guid:
            return None
        row = db.execute(
            "SELECT m.text, m.attributedBody, m.is_from_me, h.id AS handle FROM message m "
            "LEFT JOIN handle h ON h.ROWID = m.handle_id WHERE m.guid = ?", (guid,)).fetchone()
        if row is None:
            return {"id": guid, "sender": "", "text": "", "kind": "text", "from_me": False}
        return {"id": guid, "sender": "me" if row["is_from_me"] else (row["handle"] or ""),
                "text": (row["text"] or decode_attributed_body(row["attributedBody"]) or "").replace("\ufffc", "").strip(),
                "kind": "text", "from_me": bool(row["is_from_me"])}

    # ---- outbound ----------------------------------------------------------

    def send(self, chat: str, text: str, *, reply_to: Optional[str] = None, fresh: bool = False,
             plain: bool = False) -> str:
        """Send text through the Messages app: to a chat by its chat.guid, or to
        a phone number or email on iMessage. Returns the new message's guid.

        Messages' AppleScript cannot quote a message, so a reply is a plain
        message in the same chat; `reply_to` is recorded by the caller only.
        `fresh` and `plain` are accepted so every provider takes the same
        arguments; iMessage has no Markdown to translate."""
        problems = self.missing()
        if problems:
            raise RuntimeError(problems[0])
        target = chat.strip()
        kind = "chat" if is_chat_id(target) else "handle"
        before = self._newest()
        try:
            done = self._osascript(_SEND, [kind, target, text], timeout=60)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Messages did not answer within a minute; macOS may be waiting for you to allow "
                               "Automation in a dialog. Next: co imessage check") from None
        if done.returncode != 0:
            raise RuntimeError(self._script_failure(done.stderr, target))
        return self._sent_guid(before, text) or f"unconfirmed-{int(time.time() * 1000)}"

    def _sent_guid(self, before: int, text: str) -> Optional[str]:
        """The guid Messages gave the message just sent, read back from chat.db.

        Messages' `send` returns nothing, and the guid is what `log` and every
        later reference need. Not found in a few seconds (a slow iCloud sync, a
        locked database) means an id that says so, never a guess at another
        message's."""
        deadline = time.monotonic() + SENT_LOOKUP_SECONDS
        while True:
            try:
                with self.connect() as db:
                    for row in db.execute("SELECT guid, text, attributedBody FROM message "
                                          "WHERE ROWID > ? AND is_from_me = 1 ORDER BY ROWID", (before,)):
                        if (row["text"] or decode_attributed_body(row["attributedBody"]) or "") == text:
                            return row["guid"]
            except sqlite3.DatabaseError:
                return None
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.25)

    def _script_failure(self, stderr: str, target: str = "") -> str:
        said = " ".join((stderr or "").split()) or "osascript failed without saying why"
        if "-1743" in said or "Not authorized to send Apple events" in said:
            return ("macOS did not let co control Messages. Allow it under System Settings > Privacy & Security > "
                    "Automation: turn on Messages under the app co runs in. Next: co imessage check")
        if target and ("-1728" in said or "Can’t get" in said or "Can't get" in said):
            return (f"Messages has no chat or iMessage contact {target!r} ({said}). Use a chat id from "
                    "co imessage chats, or a phone number with its country code. Next: co imessage chats")
        return f"Messages refused: {said}. Next: co imessage check"

    def _osascript(self, lines, args, *, timeout: float):
        command = ["osascript"]
        for line in lines:
            command += ["-e", line]
        try:
            return self.runner(command + list(args), capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            raise RuntimeError("osascript is not on PATH; co imessage needs macOS. Next: co imessage check") from None

    # ---- the database ------------------------------------------------------

    def connect(self):
        """chat.db, read-only. mode=ro: nothing here can write Messages' history.
        closing(), because sqlite3's own `with` commits and never closes."""
        db = sqlite3.connect(f"{self.db.as_uri()}?mode=ro", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        return closing(db)

    def _newest(self, db=None) -> int:
        if db is None:
            with self.connect() as db:
                return self._newest(db)
        return int(db.execute("SELECT COALESCE(MAX(ROWID), 0) FROM message").fetchone()[0])

    @staticmethod
    def _busy(exc: Exception) -> bool:
        words = str(exc).lower()
        return "locked" in words or "busy" in words

    @staticmethod
    def _stop(inbox: Inbox, reason: str) -> None:
        inbox.record_connection("stopped", reason=reason)
        inbox.log(f"stopped: {reason}")
        raise ListenerStopped(reason)

    # ---- state ------------------------------------------------------------

    @staticmethod
    def _cursor_file(inbox: Inbox) -> Path:
        return inbox.root / "imessage-cursor.json"

    def _load(self, inbox: Inbox) -> Optional[int]:
        try:
            state = json.loads(self._cursor_file(inbox).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        # A cursor for another database (CO_IMESSAGE_DB changed) means nothing here.
        if not isinstance(state, dict) or state.get("db") != str(self.db):
            return None
        rowid = state.get("rowid")
        return rowid if isinstance(rowid, int) else None

    def _save(self, inbox: Inbox, rowid: int) -> None:
        path = self._cursor_file(inbox)
        staging = path.with_suffix(".tmp")
        staging.write_text(json.dumps({"db": str(self.db), "rowid": rowid}), encoding="utf-8")
        os.replace(staging, path)


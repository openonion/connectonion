"""
Purpose: One directory per chat platform where every inbound message becomes a file any program can consume
LLM-Note:
  Dependencies: imports from [dataclasses, json, os, re, subprocess, sys, time, pathlib, environment.py, cli/browser_agent/transport.py (the singleton lock)] | imported by [inbox/feishu.py, inbox/consumer.py, cli/commands/listen_commands.py] | tested by [tests/unit/test_inbox_store.py]
  Data flow: provider → Inbox.deliver(Message) → one line appended to received.jsonl + one file in new/ | consumer → Inbox.receive() → rename new/X → cur/X → Message | reply → Inbox.record_sent() → one line in sent.jsonl, cur/X removed
  State/Effects: creates ~/.co/inbox/<provider>/ (or $CO_INBOX_HOME/<provider>) mode 0700 with received.jsonl, sent.jsonl, done.jsonl, tmp/, new/, cur/, bad/, log, listen.lock, listen.pid | every write is an append or an atomic rename | received.jsonl is never rewritten or truncated
  Integration: exposes Message, Inbox | the directory is the interface: `ls new/` is the unread count, `tail -f received.jsonl` is a live view, `mv new/X cur/X` is a claim | receive() starts a listener when none is running, the gpg-agent convention
  Performance: deliver() is two small writes; receive() polls new/ four times a second; lookup() and already_replied() scan a JSONL file linearly, which is fine for the sizes one bot sees
  Errors: a torn last line in received.jsonl is skipped, never raised | a rename lost to another consumer moves on to the next file | a queue file that is not a message is set aside in bad/ with a log line | the listener lock is held by the kernel, so a dead listener holds nothing

Messages stay inspectable as files. Built-in mutations use a short kernel lock
because the visibility timestamp, rename and completion record must agree. A
raw filesystem consumer still owns its claim lifetime; use receive/done for
the coordinated lease and durable completion behavior. DD-063 has the interface.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Optional

from ..environment import explicit_env_file, global_config_dir

# One hour: a consumer that took a message and has not replied in an hour is
# assumed dead, and the message goes back to new/ for the next receive().
# The same idea as SQS's visibility timeout, with a directory.
STALE_AFTER_SECONDS = 3600

_UNSAFE = re.compile(r"[^A-Za-z0-9._:@+=-]")

# Our queue files are `<arrival ms>-<message id>`. Anything else in new/ or
# cur/ (.DS_Store, an editor's swap file, a note someone left) is not ours
# and is neither claimed, swept, nor deleted.
_QUEUE_NAME = re.compile(r"^\d+-.+")

# What a listener writes about its own start and stop, as opposed to why it
# stopped. The last three log lines of a refused Telegram token were
# "listener stopped", "exited at once with 3" and the tail of a path, with the
# sentence that says to copy the token from @BotFather just above them.
_BOOKKEEPING = re.compile(r"(listener stopped|listener exited at once with \d+.*|"
                          r"listening · .*|details: .*)$")


def iso_utc(seconds: Optional[float] = None) -> str:
    """A UTC timestamp with second precision, `2026-09-02T10:31:07Z`. The one
    spelling every provider and the outbox use."""
    stamp = datetime.now(timezone.utc) if seconds is None else datetime.fromtimestamp(seconds, timezone.utc)
    return stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _now_iso() -> str:
    return iso_utc()


def _safe(message_id: str) -> str:
    """A message id as a file-name fragment. Feishu's om_…, Telegram's
    chat.msg and WhatsApp's wamid.…== all survive unchanged."""
    cleaned = _UNSAFE.sub("_", message_id).replace(":", "_")
    if cleaned != message_id:
        return cleaned[:100] + "-" + hashlib.sha256(message_id.encode()).hexdigest()
    return cleaned


@contextmanager
def _locked(path: Path):
    """Coordinate short inbox mutations across threads and CLI processes."""
    from ..cli.browser_agent.transport import acquire_singleton_lock

    deadline = time.monotonic() + 30
    while True:
        handle = acquire_singleton_lock(str(path))
        if handle is not None:
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("Inbox is busy; retry after the active operation completes")
        time.sleep(0.01)
    try:
        yield
    finally:
        handle.close()  # Keep the inode: unlinking allows two independent locks.


def _serialized(function):
    @wraps(function)
    def run(self, *args, **kwargs):
        with _locked(self.root / "queue.lock"):
            return function(self, *args, **kwargs)
    return run


def _sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


REPLY_PREVIEW = 120


VERBS = {"reaction": "reacting to", "edit": "editing"}


def reply_line(quoted, kind: str = "text") -> str:
    """What a reply answers, in one line next to its text (#3226).

    "Yes please" and "the first one" mean nothing without the message they
    quote. The reference was always in `quoted`, but an agent reads `text`, so
    it guessed: on 2026-11-17 a reply about one video was taken for another.
    Empty for a message that quotes nothing, so its line is unchanged.
    """
    if not isinstance(quoted, dict) or not quoted.get("id"):
        return ""
    who = "you" if quoted.get("from_me") else (str(quoted.get("sender") or "").split("@")[0] or "someone")
    text = " ".join(str(quoted.get("text") or "").split())
    if len(text) > REPLY_PREVIEW:
        text = text[:REPLY_PREVIEW - 1] + "…"
    shown = f'"{text}"' if text else f'({quoted.get("kind") or "message"})'
    return f"↩ {VERBS.get(kind, 'replying to')} {who}: {shown} (id {quoted['id']})"


@dataclass
class Message:
    """One inbound message. Identical fields on every provider.

    `chat` is the conversation key: reply there and the answer lands where
    the question was asked. `thread` narrows it when the platform has
    threads. `raw` is the provider payload; it is stored only when the
    listener was started with --raw and is never part of the printed form,
    so contact names and group titles do not reach a prompt by accident.
    """

    id: str
    chat: str
    sender: str
    text: str
    at: str
    thread: Optional[str] = None
    mentioned: bool = True
    raw: Optional[dict] = None
    # What the platform actually sent. "text" for anything a consumer can read
    # as words; otherwise the platform's own name for it — image, sticker,
    # audio, document. Without this a photo and an empty message are the same
    # input, so a consumer either answers noise or ignores real messages, and
    # cannot say "I can't read images yet" because it does not know that it is
    # one.
    kind: str = "text"
    # The message this one is answering, when it is a reply: id, sender, text,
    # kind, and `from_me`. `from_me` is the one that decides behaviour —
    # "replied to the bot" and "replied to somebody else in the group" are
    # different events, and a consumer implementing "answer when addressed"
    # cannot tell them apart without it. None when this is not a reply.
    quoted: Optional[dict] = None
    # Who the sender is, in the words they are known by — "Eric Fu" rather than
    # `126121882435737@lid`. Empty when the platform has no name for them, which
    # is different from an empty name: an id nobody can read is the state this
    # replaces, and every consumer was otherwise building the same lookup.
    sender_name: str = ""
    # Where the bytes of a media message landed, once a provider could fetch
    # them: {"path", "mime", "size"}, or {"error"} when the fetch failed. None
    # for a message that carries no media. A consumer that sees `kind: image`
    # and no media knows the difference between "a photo arrived" and "a photo
    # arrived and here it is" -- and, when there is an error, why.
    media: Optional[dict] = None
    # Provider references to original attachments; no downloads or raw payload.
    attachments: Optional[list] = None
    # Explicit provider ID types, when available, alongside canonical sender.
    sender_ids: Optional[dict] = None
    # Arrived as group history shared when the account joined, not live
    # (#2853): recorded, never queued, never answered.
    history: bool = False
    # Discord snowflakes alone never tell a DM from a group or server.
    chat_type: Optional[str] = None
    # The text is a voice note's transcript, not typed (#1861): an agent
    # quoting it back should know the person spoke it.
    transcribed: bool = False
    # Structured facts about a source that is not a chat (GitHub: repo,
    # number, kind, action, url), so a consumer can route on them without
    # parsing text. Absent on chat messages, whose line stays as it was.
    event: Optional[dict] = None

    def to_dict(self, *, raw: bool = False) -> dict:
        record = {
            "id": self.id,
            "chat": self.chat,
            "thread": self.thread,
            "sender": self.sender,
            "sender_name": self.sender_name,
            "text": self.text,
            # Right after the text it explains; absent when nothing is quoted (#3226).
            **({"reply_to": line} if (line := reply_line(self.quoted, self.kind)) else {}),
            "kind": self.kind,
            "quoted": self.quoted,
            "mentioned": self.mentioned,
            "at": self.at,
        }
        if self.chat_type:
            record["chat_type"] = self.chat_type
        if self.media is not None:
            record["media"] = self.media
        if self.attachments:
            record["attachments"] = self.attachments
        if self.sender_ids:
            record["sender_ids"] = self.sender_ids
        if self.history:
            record["history"] = True
        if self.transcribed:
            record["transcribed"] = True
        if self.event is not None:
            record["event"] = self.event
        if raw and self.raw is not None:
            record["raw"] = self.raw
        return record

    def to_json(self, *, raw: bool = False) -> str:
        return json.dumps(self.to_dict(raw=raw), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, record: dict) -> "Message":
        if not isinstance(record, dict) or any(
            not isinstance(record.get(key), str) or not record[key] for key in ("id", "chat")
        ):
            raise ValueError("A inbox message needs nonempty string id and chat fields")
        return cls(
            id=str(record["id"]),
            chat=str(record["chat"]),
            sender=str(record.get("sender", "")),
            text=str(record.get("text", "")),
            at=str(record.get("at", "")),
            thread=record.get("thread"),
            mentioned=bool(record.get("mentioned", True)),
            raw=record.get("raw"),
            # A queue file written before this field existed is text: that is
            # what the listener could deliver at the time.
            kind=str(record.get("kind") or "text"),
            quoted=record.get("quoted") if isinstance(record.get("quoted"), dict) else None,
            sender_name=str(record.get("sender_name") or ""),
            media=record.get("media") if isinstance(record.get("media"), dict) else None,
            attachments=record.get("attachments") if isinstance(record.get("attachments"), list) else None,
            sender_ids=record.get("sender_ids") if isinstance(record.get("sender_ids"), dict) else None,
            history=record.get("history") is True,
            chat_type=record.get("chat_type"),
            transcribed=record.get("transcribed") is True,
            event=record.get("event") if isinstance(record.get("event"), dict) else None,
        )


def inbox_root() -> Path:
    """~/.co/inbox, unless $CO_INBOX_HOME points elsewhere.

    One root for every channel, so a consumer watches `inbox/*/new/` instead
    of a list of directories it has to be told about, and `ls ~/.co/inbox`
    answers "which channels does this machine listen to". The env var moves
    the whole root, the way GNUPGHOME moves GnuPG's, which is what a second
    set of applications needs: moving one provider and not the others only
    ever produced a half-configured machine.
    """
    override = os.environ.get("CO_INBOX_HOME")
    return Path(override).expanduser() if override else global_config_dir() / "inbox"


def default_home(provider: str) -> Path:
    """The directory for one provider under the shared root."""
    return inbox_root() / provider


class Inbox:
    """The directory. See the module docstring for why it is one."""

    def __init__(self, provider: str, home: Optional[Path] = None):
        self.provider = provider
        self.root = Path(home) if home else default_home(provider)
        self.received = self.root / "received.jsonl"
        self.sent = self.root / "sent.jsonl"
        # What the account owner typed in their own chats. A record, never a
        # queue: nothing in new/ is written for it, so no consumer answers it.
        self.own = self.root / "own.jsonl"
        self.completed = self.root / "done.jsonl"
        self.handouts = self.root / "attempts.jsonl"
        self.tmp = self.root / "tmp"
        self.new = self.root / "new"
        self.cur = self.root / "cur"
        self.bad = self.root / "bad"
        self.logfile = self.root / "log"
        self.lock = self.root / "listen.lock"
        self.pidfile = self.root / "listen.pid"
        for directory in (self.root, self.tmp, self.new, self.cur, self.bad):
            directory.mkdir(parents=True, exist_ok=True)
        # Messages are private. Whoever can read the home directory can read
        # them, and nobody else.
        if os.name == "posix":
            os.chmod(self.root, 0o700)
        self._seen: Optional[set] = None
        self._lock_handle = None
        # The background listener this process started, if any, and how it
        # ended when it did not live long enough to be called started.
        self._child = None
        self.listener_exit_code: Optional[int] = None

    # ---- inbound -----------------------------------------------------------

    @_serialized
    def deliver(self, message: Message, *, raw: bool = False) -> bool:
        """Record one inbound message. Returns False for a duplicate id.

        The log line is written before the queue file, so a crash between
        the two leaves a message that is findable and can be re-queued, and
        never a queue entry the log has never heard of.

        An id the log already has is a duplicate only while the message is
        somewhere: queued, taken, or answered. If it is in none of those
        places the earlier attempt died between the two writes, and this
        delivery, Feishu's redelivery in practice, is the recovery: the
        queue file is written and the log is left as it is.
        """
        self._seen = self._ids_in(self.received)
        if message.id in self._ids_in(self.completed):
            return False
        if message.id in self._seen:
            if self._queued(message.id) or self.already_replied(message.id):
                return False
            original = self.lookup(message.id)
            if original is not None and original.history:
                return False  # Archived messages intentionally have no queue file.
            if original is not None:
                message = original
            self.log(f"re-queued {message.id}: logged earlier but never queued")
        else:
            self._append(self.received, message.to_json(raw=raw))
            self._seen.add(message.id)
        name = f"{int(time.time() * 1000)}-{_safe(message.id)}"
        staging = self.tmp / name
        with staging.open("w", encoding="utf-8") as handle:
            handle.write(message.to_json() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, self.new / name)
        _sync_directory(self.new)
        return True

    # ---- consuming ---------------------------------------------------------

    def unread(self) -> list:
        """Our files in new/, oldest first. Names start with arrival time so
        sort order is arrival order."""
        return sorted(p for p in self.new.iterdir() if not p.is_symlink() and p.is_file() and _QUEUE_NAME.match(p.name))

    def receive(self, timeout: Optional[float] = None, poll: float = 0.25) -> Optional[Message]:
        """Block until a message is available, take it, return it.

        timeout=None waits forever; timeout=0 looks once. Taking is a rename
        into cur/, so two consumers on one directory never get the same
        message: the one whose rename fails just tries the next file.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            for path in self.unread():
                message = self._claim(path)
                if message is not None:
                    return message
            if deadline is not None and time.monotonic() >= deadline:
                return None
            time.sleep(poll)

    @_serialized
    def _claim(self, path: Path) -> Optional[Message]:
        target = self.cur / path.name
        try:
            os.rename(path, target)
            # rename keeps the delivery-time mtime; the stale clock starts at
            # the claim, not at the delivery, or an old message is "stale" at
            # once. The sweep can move the file back between these two calls,
            # which is the same as losing the rename: try the next file.
            os.utime(target, None)
        except FileNotFoundError:
            return None
        message = self._read_queue_file(target)
        if message is not None:
            # Record the handout before returning it: a consumer that dies
            # while working must still have this attempt counted, or a message
            # that kills consumers is immortal.
            self._append(self.handouts, json.dumps({"id": message.id, "at": _now_iso()}))
        return message

    def _read_queue_file(self, path: Path) -> Optional[Message]:
        try:
            return Message.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError):
            try:
                os.replace(path, self.bad / path.name)
            except FileNotFoundError:
                return None
            self.log(f"{path.name} is not a message; moved to bad/")
            return None

    @_serialized
    def list_messages(self) -> list:
        """Inspect the queue without claiming messages; quarantine malformed files."""
        return [message for path in self.unread()
                if (message := self._read_queue_file(path)) is not None]

    @_serialized
    def done(self, message_id: str, *, by: Optional[str] = None) -> None:
        """Forget a message: the reply went out, or the consumer decided there
        is nothing to say. Clears the queue as well as cur/, so a reply made
        straight from `ls` without a `receive` does not leave the message
        waiting to be handed out again.

        `by` names the consumer that handled the message (host, co-ai,
        receive, reply, done, consume:<cmd>). It is a descriptive label only:
        nothing reads it to decide anything, and it is omitted when None so
        records written before it existed still read."""
        # Persist completion before removal; silence is an outcome, not a send.
        record = {"id": message_id, "at": _now_iso()}
        if by is not None:
            record["by"] = by
        self._append(self.completed, json.dumps(record))
        wanted = _safe(message_id)
        for directory in (self.cur, self.new):
            for path in directory.iterdir():
                # Exact match after the arrival stamp: Telegram ids can carry a
                # leading "-", so a suffix test would let 123.55 delete -123.55.
                if path.name.split("-", 1)[1:] == [wanted]:
                    path.unlink(missing_ok=True)

    @_serialized
    def renew(self, message_id: str) -> bool:
        """Say a taken message is still being worked on. Returns False if it
        is no longer taken, which is how a consumer learns the sweep took it
        back while it was thinking.

        The stale window measures silence, not work. Touching the file turns
        it from "how long may an answer take" — a guess, and wrong for the one
        message that matters — into "how long since we last heard from whoever
        took this", which needs no guess.
        """
        wanted = _safe(message_id)
        for path in self.cur.iterdir():
            if path.name.split("-", 1)[1:] == [wanted]:
                try:
                    os.utime(path, None)
                    return True
                except FileNotFoundError:
                    return False
        return False

    def attempts(self, message_id: str) -> int:
        """How many times this message has been handed to a consumer.

        Counted durably, because the point of counting is to survive the
        crash that caused the retry: a count in memory resets exactly when a
        message is about to be handed out for the fourth time.
        """
        return sum(1 for record in self._records(self.handouts)
                   if record.get("id") == message_id)

    def known(self, message_id: str) -> bool:
        """Whether this inbox ever received the id: queued, taken, or logged."""
        return self._queued(message_id) or self.lookup(message_id) is not None

    def _queued(self, message_id: str) -> bool:
        wanted = _safe(message_id)
        for directory in (self.new, self.cur):
            for path in directory.iterdir():
                if path.name.split("-", 1)[1:] == [wanted]:
                    return True
        return False

    @_serialized
    def release_stale(self, max_age: float = STALE_AFTER_SECONDS) -> int:
        """Return taken-but-never-replied messages to new/. Returns how many."""
        cutoff = time.time() - max_age
        released = 0
        for path in self.cur.iterdir():
            if not _QUEUE_NAME.match(path.name):
                continue
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    os.rename(path, self.new / path.name)
                    released += 1
            except FileNotFoundError:
                continue  # a consumer finished it between the listing and here
        return released

    # ---- outbound ----------------------------------------------------------

    def record_sent(
        self,
        *,
        chat: str,
        text: str,
        reply_to: Optional[str] = None,
        provider_id: Optional[str] = None,
        error: Optional[str] = None,
        by: Optional[str] = None,
        media: Optional[dict] = None,
    ) -> None:
        """One line in sent.jsonl. `by` names the consumer that sent it; it is
        a descriptive label only and is omitted when None so older records
        still read."""
        record = {
            "at": _now_iso(),
            "chat": chat,
            "reply_to": reply_to,
            "text": text,
            "id": provider_id,
            "ok": error is None,
            "error": error,
        }
        if by is not None:
            record["by"] = by
        if media is not None:
            record["media"] = media  # {kind, path, size}: what went with the caption (#1856)
        self._append(self.sent, json.dumps(record, ensure_ascii=False, separators=(",", ":")))

    @_serialized
    def record_conversation_history(self, incoming: list, outgoing: list) -> tuple[int, int]:
        """Archive both directions under the same lock as live delivery, leaving the queue alone."""
        if not incoming and not outgoing:
            return 0, 0
        known = self._history_ids(incoming)
        return self._archive(self.received, incoming, known), self._archive(self.own, outgoing, known)

    def _history_ids(self, incoming: list) -> set:
        # Preserve the append-only log. Only a matching provider ID and chat
        # can confirm a legacy row whose original delivery had no chat type.
        candidates = {(m.id, m.chat) for m in incoming if m.chat_type == "direct"}
        legacy = set()
        known = self._ids_in(self.own)
        for row in self._records(self.received):
            known.add(str(row.get("id")))
            key = str(row.get("id")), str(row.get("chat"))
            if row.get("chat_type") in (None, "", "unknown") and key in candidates:
                legacy.add(key)
        if legacy:
            path = self.root / "confirmed-direct.jsonl"
            legacy.difference_update(self.confirmed_direct(self.root))
            if legacy:
                self._append(path, "\n".join(json.dumps({"id": mid, "chat": chat}) for mid, chat in sorted(legacy)))
        # sent.jsonl holds receipts, not searchable messages. _ours deduplicates them.
        return known

    def _archive(self, path: Path, rows: list, known: set) -> int:
        lines = []
        for message in rows:
            if message.id in known:
                continue
            message.history = True
            lines.append(message.to_json())
            known.add(message.id)
        if lines:
            self._append(path, "\n".join(lines))
        return len(lines)

    def record_history(self, messages: list) -> int:
        """Lines in received.jsonl and nothing in the queue: what happened
        before we were here is read, never answered. Ids the log already has
        are skipped; returns how many were new."""
        known = {record.get("id") for record in self._records(self.received)}
        fresh = [m for m in messages if m.id not in known]
        for message in fresh:
            self._append(self.received, message.to_json())
        return len(fresh)

    def record_own(self, message: Message) -> None:
        """One line in own.jsonl: a message the account owner sent themselves."""
        self._append(self.own, message.to_json())

    def own_records(self) -> list:
        return list(self._records(self.own))

    def already_replied(self, message_id: str) -> bool:
        for record in self._records(self.sent):
            if record.get("reply_to") == message_id and record.get("ok"):
                return True
        return False

    def lookup_sent(self, message_id: str) -> Optional[dict]:
        """The record of a message we sent, so `edit` and `delete` can find its
        chat from the id alone — the id is the only string the caller kept.

        Only a send that succeeded: a failed one has no id on the platform, and
        answering with its record would send an edit into nothing.
        """
        found = None
        for record in self._records(self.sent):
            if record.get("id") == message_id and record.get("ok"):
                found = record
        return found

    def lookup(self, message_id: str) -> Optional[Message]:
        """The message with this id, from the log. Lets `reply ID` find the
        chat and thread so an agent only has to carry one string."""
        found = None
        for record in self._records(self.received):
            if record.get("id") == message_id and "chat" in record:
                found = Message.from_dict(record)
        return found

    def ids_ending(self, given: str, *, received: bool = True, sent: bool = False) -> dict:
        """The messages `given` can mean, id → record: the one with exactly that
        id, else every one whose id ends with it.

        At least four characters, and none of them a dot. A dot is how a whole
        Telegram id looks: 123.55 is a message in chat 123, and must never
        find -123.55, which is a message in somebody else's group."""
        records = [*(self._records(self.received) if received else []),
                   *(r for r in (self._records(self.sent) if sent else []) if r.get("ok"))]
        known = {str(record["id"]): record for record in records if record.get("id")}
        if given in known:
            return {given: known[given]}
        if len(given) < 4 or "." in given:
            return {}
        return {full: record for full, record in known.items() if full.endswith(given)}

    # ---- the tool's own log --------------------------------------------------

    def log(self, line: str) -> None:
        self._append(self.logfile, f"{_now_iso()} {line}")

    def last_log_lines(self, count: int = 3) -> list:
        try:
            lines = self.logfile.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        return [line for line in lines if line.strip()][-count:]

    def why_listener_stopped(self, count: int = 3) -> list:
        """The last few log lines that say why, not that, the listener stopped.

        Here and not in the CLI because every consumer that watches a listener
        has to say this: `receive`, `co ai` answering channels, and the Host.
        """
        lines = [line for line in self.last_log_lines(12) if not _BOOKKEEPING.search(line)]
        return lines[-count:]

    def context(self, chat: str, count: int, before: Optional[str] = None) -> list[dict]:
        """The conversation around a message: what was said in `chat` before it.

        A group asks things across several messages — "the price sheet is
        wrong", "it's missing the cleaning column", "@bot recompute" — and a
        consumer handed only the third cannot act on it. `mention_only` decides
        *when the bot speaks*; without this it was also deciding *what the bot
        is allowed to know*, and those are not the same switch.

        Our own replies are included, read from `sent.jsonl` and merged by time.
        A transcript in which the bot's answers are missing reads as though it
        never responded, and a model given that will apologise for ignoring
        someone it already helped.

        Oldest first, at most `count`, and never the message being handed over.
        """
        if count <= 0:
            return []
        turns = []
        for record in self._records(self.received):
            if record.get("chat") == chat and record.get("id") != before:
                turns.append({"at": record.get("at", ""), "from": "them",
                              "sender": record.get("sender", ""),
                              "text": record.get("text", ""),
                              "kind": record.get("kind") or "text"})
        for record in self._records(self.sent):
            if record.get("chat") == chat and record.get("ok", True):
                turns.append({"at": record.get("at", ""), "from": "us",
                              "sender": "", "text": record.get("text", ""),
                              "kind": "text"})
        turns.sort(key=lambda turn: str(turn.get("at", "")))
        return turns[max(0, len(turns) - count):]

    @staticmethod
    def confirmed_direct(root: Path) -> set:
        return {(r["id"], r["chat"]) for r in Inbox._records(root / "confirmed-direct.jsonl")
                if isinstance(r.get("id"), str) and isinstance(r.get("chat"), str)}

    def chats(self) -> list[dict]:
        """Every conversation this inbox has seen, busiest last.

        The chat id is the one thing `send` and `reply` cannot work without, and
        the only way to find one used to be grepping `received.jsonl` — so the
        first thing anybody did with a new inbox was write this query. Each row
        carries what you need to pick the right conversation out of a list of
        ids that all look alike: how many messages, how many were for us, who
        was last heard from, and when.
        """
        seen = {}
        confirmed = self.confirmed_direct(self.root) if self.provider == "discord" else set()
        for record in self._records(self.received):
            chat = record.get("chat")
            if not chat:
                continue
            row = seen.setdefault(chat, {
                "chat": chat, "messages": 0, "mentioned": 0,
                "last_sender": "", "last_sender_name": "", "last_text": "", "last_at": "",
                # iMessage says so itself: chat_type, and ";+;" in a group's chat.guid.
                "group": str(chat).endswith("@g.us") or str(chat).startswith("oc_")
                or ";+;" in str(chat) or record.get("chat_type") == "group",
            })
            if self.provider == "discord":
                kind = record.get("chat_type")
                if not kind or kind == "unknown":
                    key = (str(record.get("id")), chat)
                    kind = "direct" if key in confirmed else row.get("chat_type", "unknown")
                row["chat_type"] = kind
                row["group"] = kind in ("group-dm", "server")
            row["messages"] += 1
            if record.get("mentioned"):
                row["mentioned"] += 1
            at = str(record.get("at", ""))
            if at >= row["last_at"]:
                row.update(last_at=at,
                           last_sender=record.get("sender", ""),
                           last_sender_name=record.get("sender_name", "") or "",
                           last_text=record.get("text", "") or "")
        return sorted(seen.values(), key=lambda row: row["last_at"])

    def history(self, chat: Optional[str] = None, sender: Optional[str] = None,
                since: Optional[str] = None, last: Optional[int] = None,
                ours: bool = False) -> list[dict]:
        """Received records, narrowed. Oldest first; `last` keeps the recent end.

        Which end a cap keeps is not a detail — a conversation is read backwards
        from its most recent turn, and the first twenty messages of a long thread
        are the least useful twenty available.
        """
        rows = []
        for record in self._records(self.received):
            if chat and record.get("chat") != chat:
                continue
            if sender and sender not in (record.get("sender", ""),
                                         record.get("sender_name", "")):
                continue
            if since and str(record.get("at", "")) < since:
                continue
            rows.append(record)
        if ours and not sender:
            rows = sorted(rows + self._ours(chat, since), key=lambda r: str(r.get("at", "")))
        if last is not None and last >= 0:
            rows = rows[max(0, len(rows) - last):]
        return rows

    def _ours(self, chat: Optional[str], since: Optional[str]) -> list[dict]:
        """What this account said, marked `from_me` (#3001): own.jsonl, then
        sends from sent.jsonl that own.jsonl does not already echo. A failed
        send was never said."""
        rows = [{**r, "from_me": True} for r in self._records(self.own)]
        echoed = {r.get("id") for r in rows}
        rows += [{**r, "from_me": True} for r in self._records(self.sent)
                 if r.get("ok", True) and r.get("id") not in echoed]
        return [r for r in rows if (not chat or r.get("chat") == chat)
                and not (since and str(r.get("at", "")) < since)]

    def recent_records(self, path: Path, count: int = 5) -> list[dict]:
        """The last `count` well-formed records from a JSONL file. A missing
        file reads as no records; records written before `by` existed read
        with no `by` key."""
        records = list(self._records(path))
        return records[max(0, len(records) - count):]

    # ---- the listener lock -----------------------------------------------------
    #
    # The kernel holds the lock, not the file. flock(2) (msvcrt.locking on
    # Windows) is released when the holder exits, SIGKILL and reboot
    # included, so a listener that died holds nothing and a pid the OS has
    # since reused is not a phantom. The pid lives in listen.pid, for people
    # (`check` prints it), and is never what decides whether a listener runs.
    # It is not written inside listen.lock: on Windows the locked byte makes
    # that file unreadable to every other process, so `check` and `consume`
    # crashed with PermissionError while a listener ran.
    # The bare-pid scheme this replaced failed in both directions: the file
    # existed empty for an instant before the pid was written, so a second
    # starter read "" and unlinked the winner's lock (two listeners, every
    # message delivered twice), and after a reboot a live pid of someone
    # else's process blocked every `receive` forever.

    @property
    def listener_file(self) -> Path:
        """Which version the running listener started with (#1859)."""
        return self.root / "listener.json"

    # The listen flags a replacement listener carries over (#1882). Only these:
    # the record is a file, and nothing else in it may become argv.
    LISTEN_FLAGS = ("--raw", "--transcribe")

    def record_listener(self, version: str, flags=()) -> None:
        # `prefix` is the environment this listener imports co from. A
        # listener started from another install (a separate venv) never sees
        # an upgrade here, so `check` may promise a self-restart only when the
        # prefixes match (#3897). sys.prefix, not the interpreter path: two
        # venvs on one Python share the interpreter a symlink resolves to.
        payload = {"pid": os.getpid(), "version": version, "started_at": _now_iso(),
                   "prefix": sys.prefix,
                   "flags": [f for f in flags if f in self.LISTEN_FLAGS]}
        staged = self.listener_file.with_suffix(".json.partial")
        staged.write_text(json.dumps(payload), encoding="utf-8")
        staged.replace(self.listener_file)

    def _listener_record(self) -> dict:
        try:
            record = json.loads(self.listener_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return record if isinstance(record, dict) else {}

    def listener_flags(self) -> list:
        """The flags the last listener was started with, whatever became of it."""
        try:
            record = json.loads(self.listener_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        flags = record.get("flags") if isinstance(record, dict) else None
        return [f for f in flags if f in self.LISTEN_FLAGS] if isinstance(flags, list) else []

    def listener_version(self, pid) -> Optional[str]:
        """The version `pid` recorded when it started, or None: a listener from
        before version tracking, or a record left by a process now gone."""
        try:
            record = json.loads(self.listener_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return record.get("version") if isinstance(record, dict) and record.get("pid") == pid else None

    def listener_prefix(self, pid) -> Optional[str]:
        """The environment `pid` imports co from, or None when it did not say (#3897)."""
        record = self._listener_record()
        prefix = record.get("prefix") if record.get("pid") == pid else None
        return prefix if isinstance(prefix, str) and prefix else None

    def listener_started_at(self, pid) -> Optional[float]:
        """When `pid` started listening, as a timestamp, or None if unknown."""
        record = self._listener_record()
        if record.get("pid") != pid:
            return None
        try:
            return datetime.fromisoformat(str(record.get("started_at"))).timestamp()
        except ValueError:
            return None

    def last_received_at(self) -> Optional[float]:
        """When the last message reached received.jsonl, or None if none ever did.

        received.jsonl is append-only, so its mtime is the last delivery.
        """
        try:
            return self.received.stat().st_mtime
        except OSError:
            return None

    @property
    def connection(self) -> Path:
        """Where the listener records whether its socket is actually up."""
        return self.root / "connection.json"

    def record_connection(self, state: str, **detail) -> None:
        """The listener saying what its connection is doing, for another process.

        `check` runs in a different process from the listener and so cannot ask
        the client object anything. Without this it was inferring "reachable"
        from a package being importable, a row in SQLite and a pid holding a
        lock — none of which is the network. A connection that had quietly
        stopped still reported a green tick.

        Written on every transition rather than on a timer: a heartbeat says
        "something ran recently", and what is wanted is "the socket is up, and
        here is when it last changed".
        """
        payload = {"state": state, "at": _now_iso(), "pid": os.getpid(), **detail}
        staged = self.connection.with_suffix(".json.partial")
        staged.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        staged.replace(self.connection)

    def connection_state(self) -> dict:
        """What the listener last said, or {} when it has never said anything."""
        try:
            state = json.loads(self.connection.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def listener_pid(self) -> Optional[int]:
        """The listener's pid if a process holds listen.lock, else None."""
        if not self.lock.exists() or not _held(self.lock):
            return None
        try:
            return int(self.pidfile.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            pass
        # A listener from before 1.9.6rc24 wrote its pid into listen.lock, not
        # listen.pid; listener.json names it on every release since #1859.
        record = self._listener_record()
        return record["pid"] if isinstance(record.get("pid"), int) else -1  # -1: held, pid not yet written

    def hold_lock(self) -> bool:
        """Claim the listener role for this process. False if another
        listener holds the lock."""
        from ..cli.browser_agent.transport import acquire_singleton_lock

        handle = acquire_singleton_lock(str(self.lock))
        if handle is None:
            return False
        staged = self.pidfile.with_suffix(".pid.partial")
        staged.write_text(f"{os.getpid()}\n", encoding="utf-8")
        staged.replace(self.pidfile)
        self._lock_handle = handle
        return True

    def release_lock(self) -> None:
        if self._lock_handle is None:
            return
        self._lock_handle.close()
        self._lock_handle = None

    def ensure_listener(self, settle: float = 0.0) -> Optional[int]:
        """Start `co <provider> listen` in the background if none is running.
        Returns the pid of the listener that is now running, or None if the
        one we started died at once (its reason is in the log, its exit code
        in `listener_exit_code`).

        `settle` is how long to go on watching a listener that has taken the
        lock but not yet said whether its connection is up. Taking the lock is
        the first thing `listen` does; asking the platform whether the token is
        any good comes after. A revoked Telegram or Discord token took the lock,
        was refused a second later and exited 3 — by which time `receive` had
        been told "started" and settled down to wait forever for a listener that
        no longer existed (the tester's `co telegram receive`, 2026-09-25).
        """
        pid = self.listener_pid()
        if pid is not None:
            return pid
        # The child is a fresh `co`: it reads ~/.co/keys.env on its own, and
        # a CO_INBOX_HOME there would send it to a different directory than
        # the one waiting for it. Pin the root, and pass on the --env-file
        # the parent was started with for the same reason.
        argv = [sys.executable, "-m", "connectonion.cli.main"]
        env_file = explicit_env_file()
        if env_file is not None:
            argv += ["--env-file", str(env_file)]
        # And `co outlook --account`, which only this process has read.
        account = []
        if self.provider == "outlook":
            from ..microsoft_accounts import is_stored
            from ..provider_credentials import resolve_provider_credentials
            path = resolve_provider_credentials("microsoft").path
            account = ["--account", path.stem] if is_stored(path) else []
        # With the flags the operator last started it with: a replacement that
        # came back without --raw stopped the raw archive silently (#1882).
        argv += [self.provider, *account, "listen", *self.listener_flags()]
        # UTF-8 into the log: on Windows the child's stdout would otherwise be
        # the ANSI code page, and the 👀/✍️ lines read back as "�o?�,?".
        env = dict(os.environ, CO_INBOX_HOME=str(self.root.parent), PYTHONIOENCODING="utf-8")
        # In the inbox directory: `-m` puts the working directory first on
        # sys.path, and started from inside a connectonion checkout the
        # listener ran the checkout instead of the installed package (#1878).
        kwargs = {"stdin": subprocess.DEVNULL, "stderr": subprocess.STDOUT, "env": env,
                  "cwd": str(self.root)}
        if os.name == "posix":
            kwargs["start_new_session"] = True
        else:  # pragma: no cover - Windows only
            kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
        # The child inherits the descriptor; our copy is closed at once so a
        # long-lived `serve` does not hold one open log handle per restart.
        with self.logfile.open("ab") as log_handle:
            process = subprocess.Popen(argv, stdout=log_handle, **kwargs)
        self._child = process
        self.listener_exit_code = None
        # Wait for the child to take the lock, for it to exit, or for a few
        # seconds of interpreter start-up, whichever comes first.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            if self.listener_pid() == process.pid:
                if self._settled(process, settle):
                    self.log(f"listener started pid {process.pid}")
                    return process.pid
                break
            time.sleep(0.1)
        if process.poll() is None:
            self.log(f"listener started pid {process.pid} (lock not yet seen)")
            return process.pid
        # It exited. Another receive may have started a listener in the same
        # instant and won the lock; then ours losing is the right outcome.
        pid = self.listener_pid()
        if pid is not None:
            return pid
        self.listener_exit_code = process.returncode
        self.log(f"listener exited at once with {process.returncode}; see the lines above")
        return None

    def _settled(self, process, settle: float) -> bool:
        """False if the listener we just started said "stopped" or exited within
        `settle` seconds; True once it said anything else, or stayed quiet.

        Quiet is not failure: Feishu records no connection state at all, and a
        slow network is not a bad token. Only the listener's own "stopped",
        about its own pid, or its exit, counts against it.
        """
        deadline = time.monotonic() + settle
        while True:
            if process.poll() is not None:
                return False
            state = self.connection_state()
            if state.get("pid") == process.pid:
                if state.get("state") != "stopped":
                    return True
                # It has said why and is on its way out; let it finish so the
                # exit code is the one it chose (3: a person has to act).
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    return True
                return False
            if time.monotonic() >= deadline:
                return True
            time.sleep(0.1)

    def exited_listener(self) -> Optional[int]:
        """The exit code of the listener this process started, if it has exited
        and nobody else holds the lock now; None while there is a listener."""
        child = self._child
        if child is None or child.poll() is None or self.listener_pid() is not None:
            return None
        return child.returncode

    # ---- internals ----------------------------------------------------------

    def serve(self, handler, **options) -> None:
        """Hand every message to `handler`, one lane per conversation.

        See inbox/consumer.py for the contract. Imported there and not here so
        that reading a directory never costs a thread module.
        """
        from .consumer import serve as run

        return run(self, handler, **options)

    @staticmethod
    def _append(path: Path, line: str) -> None:
        with _locked(path.with_name(path.name + ".lock")):
            with path.open("a+b") as handle:
                handle.seek(0, os.SEEK_END)
                if handle.tell():
                    handle.seek(-1, os.SEEK_END)
                    if handle.read(1) != b"\n":
                        handle.write(b"\n")  # Isolate a torn record before appending.
                handle.write((line + "\n").encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            _sync_directory(path.parent)

    @staticmethod
    def _records(path: Path):
        """Every well-formed JSON line. A torn last line, from a crash mid
        write, is skipped: it is a line that never finished, not an error."""
        if not path.exists():
            return
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    yield record

    def _ids_in(self, path: Path) -> set:
        return {str(record["id"]) for record in self._records(path) if "id" in record}


def _held(lock: Path) -> bool:
    """Whether some process, this one included, holds the lock right now.
    Asks the kernel by trying to take it; a refusal is the answer."""
    from ..cli.browser_agent.transport import acquire_singleton_lock

    probe = acquire_singleton_lock(str(lock))
    if probe is None:
        return True
    probe.close()
    return False

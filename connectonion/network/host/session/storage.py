"""
Purpose: Persistent session storage for hosted agent requests with TTL expiry
LLM-Note:
  Dependencies: imports from [pydantic, pathlib, json, os, threading, time] | imported by [host/http_router.py, host/server.py, host/ws_router/, host/session/] | tested by [test_session_storage.py, test_host_session_mode.py]
  Data flow: save() appends under the file lock | atomic_update() locks, reads detached latest, validates replacement, and appends if changed | get() reads newest matching valid line | compact() replaces under the same lock
  State/Effects: append-only JSONL plus sibling lock file; thread-local depth permits same-thread nested operations while OS locks serialize threads/processes
  Integration: atomic_update is the durable boundary shared by prompt claims and Host policy transactions
  Performance: append O(1); reverse get usually finds recent state near EOF; list/compaction scan the file
  Errors: missing/expired returns None; torn records are skipped; lock timeout and invalid updater fail closed without an unlocked append
"""

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel, Field

from ....project import project_co_dir


class Session(BaseModel):
    """Session record for agent requests."""
    session_id: str
    status: str
    prompt: str
    result: Optional[str] = None
    session: Optional[dict] = None  # Full context: messages, trace, iteration, updated
    created: Optional[float] = None
    expires: Optional[float] = None
    duration_ms: Optional[int] = None
    # Why a failed turn failed, for the Host's admins. The caller is told only
    # that it failed: a provider's message can name keys, paths or accounts.
    error: Optional[str] = None
    # Host-authored synchronization metadata. Revision is assigned at the
    # append boundary; callers cannot use a stale client counter to choose it.
    revision: int = 0
    updated_at: Optional[float] = None
    metadata: dict = Field(default_factory=dict)


def session_owner(record) -> str | None:
    """The address that started this session, or None if nobody owns it.

    Written by input_handler on every turn, from the signature-verified
    address, and kept in SERVER_OWNED_SESSION_KEYS so a client carries it but
    does not get to author it. It was recorded and never read back, so naming
    someone else's session id handed you their conversation (#696).

    None for a session stored before this was read -- nobody inherits those.

    A session that many people speak in, or nobody does, names its owner
    outright: a chat channel's conversation belongs to the chat
    (`inbox:<provider>:<chat>`) while each turn's requester is whoever sent
    that message, and a scheduled run belongs to the Host's schedule and has
    no requester at all. Those were unowned, with an id anyone could compute,
    so naming the id handed over the chat (#3562).
    """
    if not record or not record.session:
        return None
    requester = record.session.get("requester") or {}
    return record.session.get("owner") or requester.get("address")


def _exclusive(path: Path, wait: bool = True, attempts: int = 3000,
               pause: float = 0.01):
    """Hold this file against other writers.

    Appends and compaction have to exclude each other. The guard compact() uses
    -- read the size, build the replacement, read it again, replace -- still
    leaves a window between the second read and the replace, and an append that
    lands in it is in the file being thrown away. compact() says what that
    costs: "A lost session record is a turn that happened and left no trace."

    At startup, where compact() has only ever run, that window is small and
    nothing is serving. It is why an agent left running never compacts at all
    (#625), and why the fix is this rather than calling it more often.

    Same shape as schedule.py's lock, for the same reasons: POSIX flock,
    Windows msvcrt, imported inside so a module-level `fcntl` does not stop
    this importing on Windows.

    `wait=False` for compaction: it is housekeeping, and skipping costs one
    cycle. An append waits instead -- giving up and writing anyway is exactly
    the lost turn this exists to prevent, which is what the first version of
    this did, and its test stayed red.

    Waiting cannot hang on a dead holder: the OS releases a flock when the
    process holding it dies. The cap is a backstop for a live process wedged
    forever, not for a crashed one.
    """
    import time as _time

    for _ in range(attempts if wait else 1):
        handle = open(path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            handle.close()
            _time.sleep(pause)
    return None


def _release(handle) -> None:
    if handle is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


class SessionStorage:
    """JSONL file storage. Append-only, last entry wins."""

    def __init__(self, path=None):
        # The project's `.co/`, not a bare relative path. `host()` builds this
        # with no argument, so an agent hosted from a subdirectory wrote its
        # sessions to `sub/.co/` -- invisible to any later run, and the `.co/`
        # created here is a decoy that the walk-up in #660/#661/#663 stops at,
        # so the project's own host.yaml and trust lists stop being found.
        # Absolute, because a relative path is re-resolved on every use and a
        # tool calling os.chdir would move the history mid-run.
        self.path = Path(path) if path else project_co_dir() / "session_results.jsonl"
        self.path.parent.mkdir(exist_ok=True)
        self._lock_state = threading.local()
        self._ensure_sync_epoch()
        # A Bot's one session lives in its own file in the REM notebook (connectonion#3726 D9), not in this log: set
        # by the Host that serves REM. None means every session is in the log.
        self.bot_root: Path | None = None

    def _bot(self, session_id) -> str | None:
        """The Bot slug when this id is a Bot's session kept in the notebook, else None."""
        if self.bot_root is None or not isinstance(session_id, str) or not session_id.startswith("bot-"):
            return None
        from ....rem.bots import bot_file
        slug = session_id[4:]
        return slug if bot_file(self.bot_root, slug).is_file() else None

    def _bot_record(self, slug: str) -> Session:
        from ....rem.bots import read_bot
        bot = read_bot(self.bot_root, slug)
        host = {key: value for key, value in (bot.get("host") or {}).items() if key in Session.model_fields}
        return Session(**{"status": "done", "prompt": "", **host, "session_id": "bot-" + slug,
                          "session": {**bot.get("session", {}), "session_id": "bot-" + slug},
                          "metadata": {**host.get("metadata", {}), "bot": True, "title": bot.get("name", slug)}})

    def _bot_write(self, slug: str, session: Session) -> None:
        from ....rem.bots import update_bot
        dump = session.model_dump(mode="json")
        host = {key: value for key, value in dump.items() if key not in ("session_id", "session")}
        update_bot(self.bot_root, slug, lambda bot: {**bot, "session": dump.get("session") or {}, "host": host})

    def legacy_get(self, session_id: str) -> "Session | None":
        """The record this log held before a Bot moved into its file (a17/a18), for migration only."""
        root, self.bot_root = self.bot_root, None
        try:
            return self._latest_record(session_id)
        finally:
            self.bot_root = root

    @property
    def _lock_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".lock")

    @property
    def _sync_epoch_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".sync-epoch")

    def _ensure_sync_epoch(self) -> None:
        """Create one durable cursor generation without racing another worker."""
        try:
            with open(self._sync_epoch_path, "x", encoding="utf-8") as handle:
                handle.write(uuid.uuid4().hex)
        except FileExistsError:
            pass

    def sync_epoch(self) -> str:
        """Current opaque-cursor generation; compaction rotates it."""
        self._ensure_sync_epoch()
        value = self._sync_epoch_path.read_text(encoding="utf-8").strip()
        if not value:
            raise RuntimeError("session sync epoch is empty")
        return value

    def save(self, session: Session) -> Session:
        # Excludes compact(), which replaces this file wholesale.
        if not self._acquire_lock():
            raise TimeoutError("could not acquire session storage lock")
        try:
            return self._commit_locked(session)
        finally:
            self._release_lock()

    def atomic_update(
        self,
        session_id: str,
        updater: Callable[[Session | None], Session],
    ) -> Session:
        """Read latest, prepare a replacement, and append under one lock.

        The callback receives a detached Pydantic record. Raising leaves the
        append-only log unchanged; returning a different session id is refused.
        This is the short cross-process commit boundary used by prompt claims
        and policy writes -- never hold it across an Agent or network wait.
        """
        if not self._acquire_lock():
            raise TimeoutError("could not acquire session storage lock")
        try:
            current = self.get(session_id)
            if current is not None:
                current = current.model_copy(deep=True)
            replacement = updater(current)
            if not isinstance(replacement, Session):
                raise TypeError("session storage updater must return Session")
            if replacement.session_id != session_id:
                raise ValueError("session storage updater changed session id")
            if current is None or replacement != current:
                replacement = self._commit_locked(replacement, current=current)
            return replacement.model_copy(deep=True)
        finally:
            self._release_lock()

    def _commit_locked(
        self,
        session: Session,
        *,
        current: Session | None = None,
    ) -> Session:
        """Append one Host-authored revision while the storage lock is held."""
        if current is None:
            current = self._latest_record(session.session_id)
        metadata = dict(current.metadata) if current is not None else {}
        metadata.update(session.metadata)
        committed = session.model_copy(
            deep=True,
            update={
                # Rows written before Session Sync have revision=0, but are
                # exposed as revision=1. Their first new append must therefore
                # become 2 rather than repeating the synthesized revision.
                "revision": (max(current.revision, 1) if current is not None else 0) + 1,
                "updated_at": time.time(),
                "metadata": metadata,
            },
        )
        self._append_locked(committed)
        if session.session_id.startswith("bot-") and self.bot_preview(current) != self.bot_preview(committed):
            self.path.with_suffix(".bot-previews").touch()
        return committed

    @staticmethod
    def bot_preview(record):
        if record is None:
            return "", False
        messages = (record.session or {}).get("messages", [])
        last = next((m["content"] for m in reversed(messages) if m.get("role") in ("user", "assistant")
                     and isinstance(m.get("content"), str)), "")
        return last, record.status == "running"

    def _append_locked(self, session: Session) -> None:
        if slug := self._bot(session.session_id):
            self._bot_write(slug, session)
            return
        with self.path.open("a+b") as file:
            file.seek(0, os.SEEK_END)
            if file.tell():
                file.seek(-1, os.SEEK_END)
                if file.read(1) != b"\n":
                    # Keep an interrupted record separate from the new revision.
                    file.write(b"\n")
            file.write((session.model_dump_json() + "\n").encode("utf-8"))

    def _latest_record(self, session_id: str) -> Session | None:
        """Newest valid record shape for an id, including expired history."""
        if slug := self._bot(session_id):
            return self._bot_record(slug)
        if not self.path.exists():
            return None
        for raw in self._lines_from_the_end():
            try:
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict) or data.get("session_id") != session_id:
                    continue
                return Session(**data)
            except Exception:
                continue
        return None

    def _acquire_lock(self, *, wait: bool = True) -> bool:
        """Acquire this storage lock, reusing it only in the owning thread."""
        depth = getattr(self._lock_state, "depth", 0)
        if depth:
            self._lock_state.depth = depth + 1
            return True
        handle = _exclusive(self._lock_path, wait=wait)
        if handle is None:
            return False
        self._lock_state.handle = handle
        self._lock_state.depth = 1
        return True

    def _release_lock(self) -> None:
        depth = getattr(self._lock_state, "depth", 0)
        if depth <= 0:
            raise RuntimeError("session storage lock is not held")
        if depth > 1:
            self._lock_state.depth = depth - 1
            return
        handle = self._lock_state.handle
        del self._lock_state.handle
        del self._lock_state.depth
        _release(handle)

    def _records(self) -> list:
        """Every parseable record, oldest first. A torn line costs itself, nothing more.

        This file is appended from more than one thread, so a crash, a full disk
        or an interleaved write can leave a partial line. `json.loads` on that
        line used to raise out of get(), list() *and* reconcile_interrupted() —
        and since reconcile runs at startup, one torn line stopped the agent from
        booting at all.

        The schedule's own state file settled this long ago: "Refusing to boot
        over it costs the agent, so a truncated write or a hand edit is not
        allowed to be fatal." Same file shape, same rule, applied late.
        """
        if not self.path.exists():
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(Session(**json.loads(line)))
                except Exception:
                    continue      # one unreadable record, not an unreadable file
        return out

    def _lines_from_the_end(self, chunk: int = 65536):
        """Yield whole lines newest-first, reading backwards in chunks.

        get() answers "what is the latest record for this one session", and the
        answer is almost always near the end — a turn asks about the session it
        is in. Parsing forwards meant every lookup cost the whole file.

        That file is append-only and never shrinks: 17 MB and 222 sessions on an
        agent up for thirteen hours, each record carrying its full message list.
        get() runs on every turn and inside every checkpoint(), so a full parse
        there is a cost that grows for as long as the agent stays alive.
        """
        with open(self.path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            tail = b""
            while end > 0:
                size = min(chunk, end)
                end -= size
                f.seek(end)
                block = f.read(size) + tail
                lines = block.split(b"\n")
                tail = lines.pop(0)          # may be half a line; carry it back
                for raw in reversed(lines):
                    if raw.strip():
                        yield raw
            if tail.strip():
                yield tail

    def get(self, session_id: str) -> Session | None:
        if slug := self._bot(session_id):
            return self._bot_record(slug)     # a Bot's one session never expires
        if not self.path.exists():
            return None
        now = time.time()
        for raw in self._lines_from_the_end():
            try:
                data = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue          # one torn record, not an unreadable file
            if not isinstance(data, dict) or data.get("session_id") != session_id:
                continue
            try:
                session = Session(**data)
            except Exception:
                continue
            if session.status == "running" or not session.expires or session.expires > now:
                return session
            return None  # Expired
        return None

    def sync_snapshot(self) -> tuple[list[Session], str]:
        """Return a consistent append-log snapshot and its cursor generation."""
        if not self._acquire_lock():
            raise TimeoutError("could not acquire session storage lock")
        try:
            return self._records(), self.sync_epoch()
        finally:
            self._release_lock()

    def sync_stamp(self) -> tuple:
        """Changes whenever sync_snapshot() could answer differently; costs two stat() calls.

        Take it before the snapshot it stands for: a write in between then shows
        up as a changed stamp on the next look rather than being missed.
        """
        stamp = []
        for path in (self.path, self._sync_epoch_path):
            try:
                found = path.stat()
            except FileNotFoundError:
                stamp.append(None)
            else:
                stamp.append((found.st_ino, found.st_size, found.st_mtime_ns))
        return tuple(stamp)

    # A turn that is still owed something by this process. Both are equally dead
    # once the process is gone: `running` had work in flight, `waiting_approval`
    # had a question outstanding, and the thread that would have finished either
    # one no longer exists.
    UNFINISHED = ('running', 'waiting_approval')

    def compact(self) -> None:
        """Drop what no reader can see any more, and rewrite the file.

        `save()` appends and nothing removed. `expires` was honoured on read —
        list() and get() skip records past their TTL — but they stayed in the
        file and list() parsed all of them to answer. Measured on a live agent:
        17 MB for 222 sessions. One running a schedule every fifteen minutes
        writes 96 a day, so about 7 MB a day and 2.5 GB a year, and a Control Center
        that reparses the lot each time it is opened.

        Safe for one specific reason: it removes only what list() and get()
        already refuse to return — superseded records for a session, and
        sessions past their TTL that are not `running`. Every one of those was
        invisible to every reader before it was removed, so nothing observable
        changes except the size.

        Written to a temporary file and moved into place, so a crash in the
        middle leaves the old file rather than half a new one.
        """
        if not self.path.exists():
            return

        if not self._acquire_lock(wait=False):
            return          # someone is writing; the next cycle compacts
        try:
            self._compact_locked()
        finally:
            self._release_lock()

    def _compact_locked(self) -> None:
        now = time.time()
        size_when_read = self.path.stat().st_size
        with open(self.path, encoding="utf-8") as f:
            lines = sum(1 for line in f if line.strip())
        keep = [s for s in self._latest_by_id().values()
                if s.status == "running" or not s.expires or s.expires > now]
        if len(keep) == lines:
            # Nothing to drop. Rewriting anyway rotated the sync epoch, so an
            # idle Host ended every open page's watch once a minute (#2852).
            return

        tmp = self.path.with_suffix(f"{self.path.suffix}.compact.{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as f:
            for session in sorted(keep, key=lambda s: s.created or 0):
                f.write(session.model_dump_json() + "\n")

        # Someone appended while we were reading and writing, and their record
        # is only in the file we are about to replace. A lost session record is
        # a turn that happened and left no trace — absent from the Control Center,
        # uncounted by `co status`, with nothing anywhere saying one was
        # dropped.
        #
        # The window is small: this runs at startup, before this process serves
        # anything. Not zero — `host()` can run workers > 1, so another process
        # may already be serving, and the relay announce and the schedule's
        # first tick both begin within milliseconds.
        #
        # Skipping costs nothing; the next startup compacts. So notice, and
        # leave the file alone.
        # A missing file counts as changed. Compaction is housekeeping and must
        # not be able to stop the agent — the same rule _records already states
        # for a torn line: refusing to boot over it costs the agent.
        try:
            unchanged = self.path.stat().st_size == size_when_read
        except OSError:
            unchanged = False
        if not unchanged:
            tmp.unlink(missing_ok=True)
            return

        tmp.replace(self.path)
        epoch_tmp = self._sync_epoch_path.with_suffix(
            self._sync_epoch_path.suffix + f".{os.getpid()}"
        )
        epoch_tmp.write_text(uuid.uuid4().hex, encoding="utf-8")
        epoch_tmp.replace(self._sync_epoch_path)

    def reconcile_interrupted(self):
        """Close out sessions this process cannot possibly finish.

        Call at startup. That is the one moment the answer is certain: this
        process has just begun and owns no sessions, so anything still marked
        running belongs to a process that died between the two records a turn
        writes — one when it starts, one when it returns.

        Nothing corrected this before, and `running` is exempt from TTL
        (see get/list), so the rows were not merely wrong but permanent. On a
        deployed agent four of the five most recent rows on Home were turns
        killed by a restart, all claiming to be running. Restarting mid-turn is
        not an edge case; it is what deploying does.

        `interrupted` rather than `failed`: the turn may well have finished its
        work before the process went away, and for a scheduled entry that
        writes to a shared ledger, "failed" invites a rerun that duplicates.
        This says what is known — it stopped, and how far it got is not
        recorded anywhere.

        `waiting_approval` was missed the first time this shipped, and it is the
        worse of the two. A run that stopped mid-work at least looks unfinished;
        a session that asked a question renders as *waiting for you*, so the
        reader is invited to answer something no thread is listening for. Nine
        hours after the first version deployed, that agent held five of them —
        the oldest 52 hours old.
        """
        for session in self._latest_by_id().values():
            if session.status in self.UNFINISHED:
                session.status = "interrupted"
                self.save(session)

    def _latest_by_id(self) -> dict:
        """The newest record for each session, whatever its status or age."""
        return {s.session_id: s for s in self._records()}

    def list(self) -> list[Session]:
        now = time.time()
        sessions = self._latest_by_id()
        valid = [s for s in sessions.values()
                 if s.status == "running" or not s.expires or s.expires > now]
        return sorted(valid, key=lambda s: s.created or 0, reverse=True)

    def checkpoint(self, session: dict) -> None:
        """Save session checkpoint before blocking operation (approval, ask_user)."""
        session_id = session.get('session_id')
        if not session_id:
            return
        # The prompt, from the session this checkpoint is *of*. It used to be
        # hardcoded empty, which is what Home renders as the row's label — so a
        # deployed agent showed five rows reading only "interrupted · 13h ago",
        # with nothing saying what had been interrupted. The dict in hand has
        # had `user_prompt` all along.
        #
        # `created` from the earlier record for the same reason: it is what
        # Recent turns into "13h ago", and stamping it at pause time makes a turn
        # that began this morning look like it began when it stopped.
        earlier = self.get(session_id)
        record = Session(
            session_id=session_id,
            status="waiting_approval",
            prompt=str(session.get('user_prompt') or (earlier.prompt if earlier else '') or ''),
            session=session,
            created=(earlier.created if earlier and earlier.created else time.time()),
            expires=None if earlier and earlier.metadata.get("bot") else time.time() + 86400,
            metadata=(dict(earlier.metadata) if earlier else {}),
        )
        self.save(record)

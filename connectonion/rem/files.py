"""Canonical Markdown and small operational files; no knowledge database."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import sys
import subprocess
import tempfile
import threading
from collections import deque
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .facts import FIELDS

# Person-page labels the roster reads back. Contact lines are skipped when
# looking for the opening line: "Phone: Unknown" is not who somebody is.
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# A chat handle: a WeChat id (wxid_… or a custom id) or another chat's bare id. One plain token, never a pattern;
# a WhatsApp jid (…@s.whatsapp.net) already reads as EMAIL. Lets 不是人 mark a chat-only contact (#3339).
CHAT_HANDLE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{4,63}")


def person_handle(text: str) -> bool:
    """One address or chat handle the owner can mark 是人 / 不是人."""
    return bool(EMAIL.fullmatch(text) or CHAT_HANDLE.fullmatch(text))


DOMAIN_HANDLE = re.compile(r"^@?([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})$")
ALIAS_LABELS = ("also known as:", "aka:", "别名:", "别名：")
CITATION = re.compile(r"\s*\[W?\d+\]")


def split_handles(value: str) -> list[str]:
    """The names and addresses on one page line, without its citations.

    A page line is written for a reader: `Greta Holloway; greta.holloway@unsw.edu.au [2]`.
    Split on commas only, that came back as one handle with `[2]` in it, and
    because it held an `@` it went to Gmail as an address: the query matched
    677 unrelated mails and a re-investigation read them all (#1954).
    """
    parts = re.split(r"[,;、]", CITATION.sub("", value))
    return [p.strip().strip("`").strip() for p in parts
            if p.strip().strip("`").strip() and p.strip().casefold() != "unknown"]


def is_address(handle: str) -> bool:
    return bool(EMAIL.fullmatch(handle.strip()))
EMAIL_LABELS = ("email:", "emails:", "邮箱:", "邮箱：")
CONTACT_LABELS = ALIAS_LABELS + EMAIL_LABELS + (
    "phone:", "company:", "role:", "handles:", "language:", "signing entity:",
    "location:", "time zone:", "links:", "how we know them:", "first contact:", "last contact:",
    "电话:", "电话：", "公司:", "公司：")

CATEGORIES = ("people", "orgs", "devices", "agents", "bots", "projects", "skills", "knowledge", "keys", "opportunities",
              "decisions", "principles", "works", "agenda", "sessions", "notes", "logs")
MAX_NOTE_BYTES = 1_000_000
# The map's default window. 90 days left out people the owner works with every
# season but had not written to this quarter; the owner chose 180 (2026-10-08).
MAP_DAYS = 180
# The maintainer has a read-only shell and this is its only write path; a key it
# was tricked into cat-ing must not become a page. Shapes, not words: prose about
# "the API key" is fine, the key itself is not.
KEY_SHAPES = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}|"
    r"\bxox[abpr]-[A-Za-z0-9-]{8,}|\bAIza[0-9A-Za-z_-]{30,}|\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.")


class RemError(Exception):
    """Safe, user-facing co rem error (never include source body or credentials)."""


def _relative_form(relative: str) -> bool:
    return bool(relative) and not (
        relative.startswith("/") or "\\" in relative
        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in relative))


def _hidden(relative: str) -> bool:
    return any(part.startswith(".") for part in relative.split("/"))


def notebook_path(relative: str) -> bool:
    """Whether a relative path names notebook content, without checking the disk."""
    return _relative_form(relative) and not _hidden(relative)


def record_path_error(record: str) -> str | None:
    """Check the logical page name without opening the notebook."""
    path = PurePosixPath(record)
    parts = path.parts
    if len(parts) < 2 or parts[0] not in CATEGORIES or path.suffix != ".md":
        return "expected a Markdown record inside a co rem category"
    if parts[0] == "skills" and (len(parts) < 3 or parts[1] not in ("catalog", "candidates", "approved")):
        return "skill notes belong in skills/catalog or skills/candidates"
    return None


def safe_path(root: Path, relative: str) -> Path:
    """Reject traversal and links instead of following them into another store."""
    if not _relative_form(relative):
        raise RemError("Expected a relative notebook path")
    if _hidden(relative):
        raise RemError("Hidden paths and traversal are not notebook content")
    path = root
    for part in PurePosixPath(relative).parts:
        path = path / part
        if path.is_symlink():
            raise RemError("Symlinks are not supported inside the notebook")
    return path


def _newlines_read(text: str) -> str:
    """As a text-mode reader gives it: every line ending is one newline."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _page_newlines(previous: str, content: str) -> str:
    """A text-mode reader normalizes CRLF. Keep original line endings on surviving rows."""
    if "\r" not in previous or "\r" in content:
        return content
    if previous.count("\n") == previous.count("\r\n") == previous.count("\r"):
        return content.replace("\n", "\r\n")
    from difflib import SequenceMatcher
    old, new = previous.splitlines(keepends=True), content.splitlines(keepends=True)
    matches = SequenceMatcher(None, [row.rstrip("\r\n") for row in old],
                              [row.rstrip("\r\n") for row in new], autojunk=False)
    for a, b, size in matches.get_matching_blocks():
        for offset in range(size):
            prior = old[a + offset]
            if prior.endswith(("\n", "\r")):
                new[b + offset] = prior
    return "".join(new)


def atomic_write(path: Path, text: str, *, newline: str | None = None, mode: int = 0o600) -> None:
    """Replace one file, not the notebook; this is not a snapshot/version store."""
    if path.is_symlink():
        raise RemError("Refusing to replace a symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".rem-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        if mode != 0o600:  # what mkstemp gives
            os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    _changed(path)


# The reader's cache key reads this one file instead of listing the notebook
# (31,136 files took 17 s of stat calls per open). atomic_write and
# Notebook.delete touch it; the lock's own files, rewritten or created by every
# Host minute tick, are bookkeeping and do not (nor does the reader's full walk).
CHANGED = "reader-changed"
QUIET_STATE = {"maintenance-owner.json", "maintenance.lock", CHANGED, "status-card.json"}


def _changed(path: Path) -> None:
    """Mark the notebook a written file belongs to: the folder holding `.state`."""
    if path.name in QUIET_STATE:
        return
    # Under `.state` the notebook is the folder above it, even for a candidate
    # notebook a task keeps there: a marker inside the task would be new input.
    inside = [parent for parent in path.parents if parent.name == ".state"]
    for parent in inside[-1:] or list(path.parents)[:5]:
        state = parent if parent.name == ".state" else parent / ".state"
        if state.is_dir() and not state.is_symlink():
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(state / CHANGED, flags, 0o600), "w") as output:
                output.write(str(time.time_ns()))
            return


def state_path(root: Path, name: str) -> Path:
    """Operational paths are private to the wrapper, never exposed to the AI."""
    state = root / ".state"
    if state.is_symlink():
        raise RemError("co rem state directory cannot be a symlink")
    return safe_path(state, name)


def read_json(path: Path, default):
    if path.is_symlink():
        raise RemError("Refusing to read linked operational state")
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_hook=_text_parts)
    except (ValueError, UnicodeError) as error:
        raise RemError(f"Invalid operational file: {path.name}; preserve it for diagnosis") from error


def _text_parts(value):
    if set(value) == {"__rem_text_parts__"}:
        return "".join(value["__rem_text_parts__"])
    return value


def _readable_json(value):
    """Lossless strings in bounded lines, including escaped transcript newlines.

    Native state still needs exact strings for hashes and validation. Merely
    indenting JSON leaves a whole transcript on one physical line.
    """
    if isinstance(value, str) and len(json.dumps(value, ensure_ascii=False)) > 3000:
        parts = [line[i:i + 400] for line in value.splitlines(keepends=True) for i in range(0, len(line), 400)]
        return {"__rem_text_parts__": parts}
    if isinstance(value, dict):
        return {key: _readable_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_readable_json(item) for item in value]
    return value


def write_json(path: Path, value, *, readable=False) -> None:
    atomic_write(path, json.dumps(_readable_json(value) if readable else value, ensure_ascii=False, indent=2) + "\n")


def archive_path(root: Path, record: str, *, new: bool = False) -> Path:
    """The latest page archive, or the next unused name; caller holds the lock."""
    base = state_path(root, f"archived/{record}")
    target, latest, version = base, base, 0
    while target.exists():
        latest = target
        version += 1
        target = state_path(root, f"archived/{record}.{version}")
    return target if new else latest


# How long a write of work already done waits for the notebook lock. A promotion
# can hold it for minutes (its cited-claim audit is a model turn), and a 30-second
# wait lost UNSW's page in a 16-worker first run (1.9.1b5).
WRITE_WAIT_SECONDS = 600
class _InOrder:
    """A lock threads get in the order they asked for it.

    threading.Lock is not fair: a thread that let go and asked again usually won,
    so a waiter could lose to the same busy threads until its wait ran out (#2370).
    """

    def __init__(self):
        self._changed = threading.Condition()
        self._queue = deque()
        self._held = False

    def acquire(self, timeout: float = 0, on_busy=None) -> bool:
        me = object()
        with self._changed:
            if not self._held and not self._queue:
                self._held = True
                return True
            if on_busy:
                on_busy()
            if timeout <= 0:
                return False
            self._queue.append(me)
            deadline = time.monotonic() + timeout
            try:
                while self._held or self._queue[0] is not me:
                    if on_busy:
                        on_busy()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    self._changed.wait(min(1, remaining) if on_busy else remaining)
                self._held = True
                return True
            finally:
                self._queue.remove(me)
                self._changed.notify_all()

    def release(self) -> None:
        with self._changed:
            self._held = False
            self._changed.notify_all()


# Threads of one process queue here, in order, before they poll the file lock.
# Polling alone let 48 first-run workers saving mail take the lock back-to-back
# while a waiter slept between tries: three organisation pages waited ten
# minutes and failed (1.9.2b2 trial).
_THREADS = _InOrder()
MAINTENANCE_BUSY = "co rem is busy; wait for the active maintenance run, then retry co rem next (the round is not over)"


def maintenance_busy(root: Path) -> str:
    owner = read_json(state_path(root, "maintenance-owner.json"), {})
    pid = owner.get("pid")
    command = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                             capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip() if pid else ""
    return (f"MAINTENANCE_BUSY: waited 10 minutes total; maintenance lock holder pid {pid or 'unknown'}: "
            f"{command or owner.get('operation') or 'command unavailable'}. Report this message and end the turn without retrying.")


def _native_waiter(root: Path, waited_for: dict, *, scheduled=False):
    announced = False
    missing_since = None

    def on_busy():
        nonlocal announced, missing_since
        owner = read_json(state_path(root, "maintenance-owner.json"), {})
        # Metadata is published after acquisition and cleared before release.
        # Give those windows one polling interval, including an older holder
        # that cannot identify itself, rather than misclassify a native next.
        if not owner and missing_since is None:
            missing_since = time.monotonic()
        if not scheduled and (owner and owner.get("operation") not in ("next", "submit") or (
                not owner and time.monotonic() - missing_since >= 1)):
            raise RemError(MAINTENANCE_BUSY)
        if owner:
            waited_for.update(owner)
            missing_since = None
        if not announced:
            print("Waiting for another co rem next to finish preparing (or submit to finish)…",
                  file=sys.stderr, flush=True)
            announced = True

    return on_busy


@contextmanager
def maintenance_lock(root: Path, wait: float = 0, *, operation=None, wait_for_native=False, scheduled=False,
                     bring_in=True):
    """One OS-owned lock for every write path; process death releases it.

    `wait` bounds thread and file waits together. Manual next waits only for
    another next/submit; scheduled next waits for any maintenance holder.
    `bring_in=False` leaves the pages to the caller, who has to put a lost notebook.db back first.
    """
    deadline = time.monotonic() + wait
    waited_for = {}
    on_busy = _native_waiter(root, waited_for, scheduled=scheduled) if wait_for_native else None
    if not _THREADS.acquire(timeout=wait, on_busy=on_busy):
        raise RemError(maintenance_busy(root) if scheduled else MAINTENANCE_BUSY)
    try:
        with _file_lock(root, max(0, deadline - time.monotonic()), operation=operation, on_busy=on_busy,
                        scheduled=scheduled):
            if bring_in:
                page_store.bring_in(root)
            yield waited_for
    finally:
        _THREADS.release()


def _try_lock(fd: int) -> None:
    """Take the cross-process lock, raising BlockingIOError while it is held.

    POSIX uses ``fcntl.flock``, Windows ``msvcrt.locking``. msvcrt reports a
    busy lock as a plain ``OSError`` (EACCES/EDEADLK) rather than
    ``BlockingIOError``, so translate those for the retry loop below.
    """
    if os.name == "nt":
        import msvcrt
        # msvcrt.locking needs at least one byte to lock, and the lock file is
        # otherwise never written to. seek(0) keeps lock and unlock on the same
        # byte (same shape as network/host/schedule.py).
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EDEADLK):
                raise BlockingIOError(*error.args) from error
            raise
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def _file_lock(root: Path, wait: float, *, operation=None, on_busy=None, scheduled=False):
    """The lock other processes see: a scheduled tick, a second terminal."""
    path = state_path(root, "maintenance.lock")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    deadline = time.monotonic() + wait
    try:
        while True:
            try:
                _try_lock(fd)
                break
            except BlockingIOError as error:
                if on_busy:
                    on_busy()
                if time.monotonic() >= deadline:
                    raise RemError(maintenance_busy(root) if scheduled else MAINTENANCE_BUSY) from error
                time.sleep(min(1.0, max(0, deadline - time.monotonic())))
        owner = state_path(root, "maintenance-owner.json")
        write_json(owner, {"pid": os.getpid(), "operation": operation,
                           "turn_id": os.environ.get("CO_REM_TURN_ID")})
        try:
            yield
        finally:
            # Keep the path stable: deleting it races a waiter's read_json.
            write_json(owner, {})
    finally:
        os.close(fd)


_WARNED: set = set()


def _warn_skipped(record: str, why: str) -> None:
    """Name the page once per process and carry on without it.

    One stray page -- a symlink, a pasted log over 1 MB, a file saved in Latin-1
    -- used to fail every command, including the ones that would have let the
    user find and fix it, and the error never said which file. Listing is how
    every command starts, so it warns once rather than on each listing.
    """
    if (record, why) in _WARNED:
        return
    _WARNED.add((record, why))
    print(f"co rem: skipped {record}: {why}", file=sys.stderr)


def _today(root: Path) -> str:
    from .service import notebook_today
    return notebook_today(root).isoformat()


def _latest_passes(parts: list[str]) -> str:
    """Compact only dated pass segments; leave unfamiliar footer metadata intact."""
    kept, slots, dates = [], {}, {}
    for part in parts:
        if not part or part in ("not investigated yet", "Requested investigation window") or part.startswith("Requested investigation window:"):
            continue
        match = re.fullmatch(r"(mapped|written|investigated|enriched) (\d{4}-\d{2}-\d{2})(?: \(.*\))?", part)
        if not match:
            kept.append(part)
            continue
        verb, day = match.groups()
        if verb not in slots:
            slots[verb] = len(kept)
            kept.append(part)
        if day >= dates.get(verb, ""):
            kept[slots[verb]], dates[verb] = part, day
    return " · ".join(kept)


class Notebook:
    """Small file API: semantic choices belong to the maintainer, not this class."""

    def __init__(self, root: Path):
        self.root = root.resolve()

    def _held_cache(self) -> dict | None:
        from . import tags
        return tags.held_store(self.root)

    def _invalidate_held(self, record: str) -> None:
        cache = self._held_cache()
        if cache is not None:
            reads = cache.get("_notebook_reads")
            cache.clear()
            if isinstance(reads, dict):
                reads.pop(record, None)
                cache["_notebook_reads"] = reads

    def path(self, record: str, *, writing: bool = False) -> Path:
        try:
            path = safe_path(self.root, record)
        except RemError as error:
            # Name the file: a refusal that does not say which page leaves nothing to fix.
            # repr, because this is the one place the path has not yet been checked for control characters.
            raise RemError(f"{record!r}: {error}") from error
        parts = PurePosixPath(record).parts
        if error_message := record_path_error(record):
            raise RemError(f"{record}: {error_message}")
        if writing and (path.name.lower() in ("agents.md", "skill.md", "claude.md")
                        or parts[:2] == ("skills", "approved")):
            raise RemError("Runtime instructions and approved Skills are not writable notebook targets")
        if path.is_file() and path.stat().st_nlink != 1:
            raise RemError(f"{record}: hardlinked files are not supported notebook content")
        return path

    def list(self, category: str = "") -> list[str]:
        if category and category not in CATEGORIES:
            # Category names are ours, never private, so the offending value can be shown.
            raise RemError(f"Unknown category {category!r}; choose from {', '.join(CATEGORIES)}")
        cache = self._held_cache()
        if cache is not None and category in cache.get("_notebook_lists", {}):
            return list(cache["_notebook_lists"][category])
        reads = cache.setdefault("_notebook_reads", {}) if cache is not None else None
        result = []
        for name in (category,) if category else CATEGORIES:
            if not page_store.stored(self.root, name):
                result += [record for record, _ in self.files(name, reads)]
            elif reads is None:
                result += page_store.records(self.root, name)
            else:
                bodies = page_store.bodies(self.root, name)
                reads.update({record: _newlines_read(text) for record, text in bodies.items() if record not in reads})
                result += bodies
        if cache is not None:
            cache.setdefault("_notebook_lists", {})[category] = tuple(result)
        return result

    def files(self, category: str, reads: dict | None = None, *, only=None):
        """(page, text) for each page file in a category's folder, or for `only` those files, leaving out by name
        what cannot be a page."""
        directory = safe_path(self.root, category)
        for path in sorted(directory.rglob("*.md") if only is None else only):
            record = path.relative_to(self.root).as_posix()
            # Not pages: Finder's `._x.md` AppleDouble files, Emacs `.#x.md` lock
            # links, an editor's hidden settings folder. Each one used to make
            # every command refuse the whole notebook as a "hidden path".
            if any(part.startswith(".") for part in PurePosixPath(record).parts):
                continue
            # A counterpart's policy file sits beside its page and is not a page (#3542).
            if record.endswith(".policy.md"):
                continue
            # A page no command can use is left out by name rather than failing
            # every command; asking for that one page still refuses it (read()).
            try:
                self.path(record)  # symlinks, hardlinks, a note outside its category's shape
                if not path.is_file():
                    continue
                if path.stat().st_size > MAX_NOTE_BYTES:
                    _warn_skipped(record, "it is larger than 1 MB, the page limit; split or trim it to include it")
                    continue
                if reads is not None and record in reads:
                    text = reads[record]
                else:
                    text = path.read_bytes().decode("utf-8")
                    if reads is not None:
                        reads[record] = text
            except UnicodeDecodeError:
                _warn_skipped(record, "it is not UTF-8 text; re-save it as UTF-8 to include it")
                continue
            except RemError as error:
                _warn_skipped(record, str(error).removeprefix(f"{record!r}: ").removeprefix(f"{record}: ").removeprefix(f"{record} "))
                continue
            yield record, text

    PERSON_SECTIONS = ("Who they are", "Why they are here", "Our relationship",
                       "History", "Open threads", "How they communicate",
                       "How the user writes to them", "Cadence", "Uncertainties")
    # The Facts block's labels (#2068); facts.FIELDS is the one definition.
    PERSON_CONTACT = FIELDS["people"]
    # The lead under the title, before `Contact` (#1974, #1580): who they are to
    # the user, what is open, last contact. A real page opened on eight contact
    # fields with its one open thread at line 33. No heading, so the roster's
    # section list and every page already written stay valid.
    PERSON_LEAD = "Unknown — not investigated yet. Last contact: Unknown."

    def stub_person(self, record: str, name: str, handles=(), **known) -> bool:
        """Create the page with its sections already in place, all Unknown.

        The structure is settled when the entry is created, not hoped for when
        a model writes the page. Three runs in a row invented their own
        headings or trailed a note onto one, and each time the roster stopped
        recognising the person -- a shape asserted in a prompt is a request,
        while a shape already on disk is a fact the next pass edits.

        It also turns the notebook into its own work list: an `Unknown` is not
        a gap in a report, it is the next thing to go and find out.
        """
        if self.exists(record):
            return False
        # Whatever the enumeration already knew. A correspondent is discovered
        # *by* their address, so leaving `Email: Unknown` on a page the roster
        # sweep built from that very address throws away the one fact the free
        # stage had, and sends the paid stage looking for it.
        # Addresses are not names: seeded into Also known as too, 64 of 295 pages
        # in the 1.9.2b3 run said nothing there but the Email line again.
        # An address is a real mail address only: a WeCom contact's WeChat id ends "@openim" and is a handle, not
        # mail; written to Handles alone it never reached the roster and the night stubbed that friend again (#3347).
        seeded = {"Handles": ", ".join(handles),
                  "Also known as": ", ".join(handle for handle in handles if not EMAIL.fullmatch(handle))}
        seeded.update({k.replace("_", " ").capitalize(): v for k, v in known.items() if v})
        lines = [f"# {name}", "", self.PERSON_LEAD, "", "## Facts"]
        lines += [f"- {label}: {seeded.get(label) or 'Unknown'}" for label in self.PERSON_CONTACT]
        for section in ("Insight", *self.PERSON_SECTIONS):
            lines += ["", f"## {section}", "- Unknown — not investigated yet"]
        lines += ["", "## Sources", "- (none yet)", "",
                  f"Investigation: mapped {_today(self.root)} · not investigated yet", ""]
        return self.write(record, "\n".join(lines))

    ORG_SECTIONS = ("Who they are", "Our relationship", "People here", "Terms",
                    "Open threads", "Uncertainties")

    def stub_org(self, record: str, name: str, domains=(), people=(), **known) -> bool:
        """An organisation page, structure first, the same way as a person's.

        An organisation is discovered by a domain several people write from, so the
        domains are the fact the free stage has. `People here` holds links, never
        copies: the point of the page is that institutional facts live in one place
        instead of being repeated on every contact's page and drifting.
        """
        if self.exists(record):
            return False
        lines = [f"# {name}", "", "## Domains"]
        lines += [f"- {domain}" for domain in domains] or ["- Unknown"]
        for label, value in known.items():
            if value:
                lines.append(f"- {label.replace('_', ' ').capitalize()}: {value}")
        lines += ["", "## Facts", *(f"- {label}: Unknown" for label in FIELDS["orgs"])]
        for section in self.ORG_SECTIONS:
            lines += ["", f"## {section}"]
            if section == "People here" and people:
                lines += [f"- [{Path(p).stem}](../{p})" for p in people]
            else:
                lines += ["- Unknown — not investigated yet"]
        lines += ["", "## Sources", "- (none yet)", "",
                  f"Investigation: mapped {_today(self.root)} · not investigated yet", ""]
        return self.write(record, "\n".join(lines))

    TOPIC_SECTIONS = ('What it is', 'Where you stand', 'People', 'Orgs', 'Projects',
                      'Timeline', 'Open threads', 'Uncertainties', 'Sources')

    def stub_topic(self, record: str, name: str, aliases=(), *, private=False) -> bool:
        """A candidate's identity only; investigation owns its claims and links."""
        if self.exists(record):
            return False
        lines = [f"# {name}" + (' [personal]' if private else ''), '',
                 '- Also known as: ' + '; '.join(aliases), '']
        for section in self.TOPIC_SECTIONS:
            lines += [f'## {section}', '- Unknown — not investigated yet', '']
        lines += [f'Investigation: mapped {_today(self.root)} · not investigated yet', '']
        return self.write(record, '\n'.join(lines))

    # The first screen answers what, why, where it stands and what is next;
    # reference detail follows (the owner, 2026-10-15: "like an ordinary memory").
    PROJECT_SECTIONS = (
        "What it is", "Why it exists", "Where it stands", "Open threads", "Latest issues",
        "Key decisions", "Overview", "Try it", "People and ownership", "Getting started",
        "How it is built", "Architecture map", "Paths", "Uncertainties",
    )

    def stub_project(self, record: str, name: str, paths=(), **known) -> bool:
        """The project page, structure first, the same way as a person's.

        A project is discovered by its path -- every session carries `cwd` --
        so the path is the one fact the free stage has, and it goes on the page
        before any model looks at it.
        """
        if self.exists(record):
            return False
        lines = [f"# {name}", "", "## Facts", *(f"- {label}: Unknown" for label in FIELDS["projects"])]
        for section in ("Insight", *self.PROJECT_SECTIONS):
            lines += ["", f"## {section}"]
            if section == "Paths":
                lines += [f"- {path}" for path in paths] or ["- Unknown"]
                lines += [f"- {label.replace('_', ' ').capitalize()}: {value}"
                          for label, value in known.items() if value]
            else:
                lines += ["- Unknown — not investigated yet"]
        lines += ["", "## Sources", "- (none yet)", "",
                  f"Investigation: mapped {_today(self.root)} · not investigated yet", ""]
        return self.write(record, "\n".join(lines))

    def stub_skill(self, record: str, name: str, source: str, description: str = "", location: str = "") -> bool:
        """Document an installed skill without copying or modifying executable instructions."""
        if self.exists(record):
            return False
        lines = [f"# {name}", "", "## What it does",
                 description or "Unknown — description not provided"]
        for section in ("Insight", "When to use", "Current status", "Example result", "How to use",
                        "Inputs and outputs", "Usage history", "Performance",
                        "Limitations", "Maintenance", "Related projects", "Open threads",
                        "Uncertainties"):
            value = ("Unknown — not verified; no run evidence reviewed"
                     if section in ("Current status", "Performance")
                     else "Unknown — not investigated yet")
            lines += ["", f"## {section}", value]
        lines += ["", "## Source", f"- File: {source}", f"- Discovery: {location}",
                  "- Status: mapped from metadata; behavior not verified"]
        lines += ["", "## Sources", f"- Skill metadata: {source}", "",
                  f"Investigation: mapped {_today(self.root)} · not investigated yet", ""]
        return self.write(record, "\n".join(lines))

    def unfinished(self, category: str = "") -> list[dict]:
        """Pages carrying Unknowns, uninvestigated first, then most Unknowns.

        The footer is a status summary. Its investigated_passes value counts
        visible stamps, not lifetime runs; the queue uses the latest pass date.
        """
        found = []
        for record in self.list(category):
            text = self.read(record)
            unknown = sum(1 for line in text.splitlines() if "Unknown" in line)
            if not unknown:
                continue
            status = next((line for line in text.splitlines() if line.startswith("Investigation:")), "")
            investigated = status.count("investigated ") - status.count("not investigated")
            found.append({"path": record, "unknown": unknown, "status": status,
                          "investigated_passes": max(investigated, 0)})
        return sorted(found, key=lambda entry: (entry["investigated_passes"], -entry["unknown"], entry["path"]))

    def note_pass(self, record: str, verb: str, what: str) -> None:
        """Keep the latest dated pass of each kind in the runner-owned footer.

        This is a status summary, not a lifetime pass count or run history.
        Full run records remain separate from the page's sourced content.
        """
        text = self.read(record)
        lines = text.splitlines()
        stamp = f"{verb} {_today(self.root)} ({what})"
        for i, line in enumerate(lines):
            if line.startswith("Investigation:"):
                parts = line.removeprefix("Investigation:").strip().split(" · ")
                lines[i] = "Investigation: " + _latest_passes([*parts, stamp])
                break
        else:
            lines += ["", f"Investigation: {stamp}"]
        self.write(record, "\n".join(lines) + "\n")

    def note_investigation(self, record: str, what: str) -> None:
        self.note_pass(record, "investigated", what)

    def people(self) -> list[dict]:
        """Who the notebook already knows, so the maintainer can recognise them again.

        A person is named differently by every source. Mail carries a signature
        and an address; a coding session carries whatever the user typed in the
        moment -- a first name, a nickname, a typo, or what dictation heard
        ("odi" for Corin Marsh, measured 2026-09-12). Literal search cannot bridge
        that: `search("odi")` does not match "Corin Marsh", so the maintainer
        concluded, reasonably, that it had met someone new.

        This hands over the roster instead of a search box: title, every
        recorded alias, every address, and the opening line. Matching an
        address is certainty; matching an alias is near-certainty; anything
        else is a judgement the maintainer makes from context, which is the
        one thing here that needs a model.

        Derived from the pages themselves rather than kept as a second index,
        because an index drifts from the thing it indexes and nothing tells you
        when it has.
        """
        roster = []
        for record in self.list("people"):
            lines = self.read(record).splitlines()
            title = next((line[2:].strip() for line in lines if line.startswith("# ")), "")
            aliases, emails, summary = [], [], ""
            for line in lines[:40]:
                stripped = line.strip().lstrip("-").strip()
                low = stripped.casefold()
                if low.startswith(ALIAS_LABELS):
                    aliases += split_handles(stripped.split(":", 1)[1])
                elif low.startswith(EMAIL_LABELS):
                    # From the whole line by pattern, not by splitting on commas: a
                    # page writes "candidate `x@y` (case variant reported)", and
                    # comma-splitting hands back that prose as an address.
                    emails += [a.casefold() for a in EMAIL.findall(stripped)]
                elif not summary and stripped and not stripped.startswith(("#", ">", "|")) \
                        and not low.startswith(CONTACT_LABELS):
                    summary = stripped[:160]
            roster.append({"path": record, "title": title, "aliases": sorted(set(aliases)),
                           "emails": sorted(set(emails)), "summary": summary})
        return roster

    def find_people(self, query: str) -> list[dict]:
        """Every person the query names exactly: title, an alias or an address.

        For commands that act on someone (`show`, sending mail, a handoff), so
        it never guesses. A real notebook had three Corin pages; the caller lists
        them all rather than pick one and reach the wrong address.
        """
        wanted = query.strip().casefold()
        plain = lambda name: re.sub(r"\s*\([^()]*\)$", "", name).strip().casefold()  # noqa: E731
        return [person for person in self.people()
                if wanted in {plain(person["title"]), person["title"].casefold(), *person["emails"],
                              *(inner.strip().casefold() for inner in re.findall(r"\(([^()]*)\)", person["title"])),
                              *(plain(alias) for alias in person["aliases"])}]

    def exists(self, record: str) -> bool:
        path = self.path(record)
        return self.stamp(record) is not None if page_store.stored(self.root, record) else path.is_file()

    def stamp(self, record: str) -> tuple | None:
        """What changes whenever the page does: when it was last written, in nanoseconds, its size, and for a page
        that is still a file the file's own identity. None when there is no page."""
        path = self.path(record)
        if page_store.stored(self.root, record):
            return page_store.stamp(self.root, record)
        info = path.stat() if path.is_file() else None
        return (info.st_mtime_ns, info.st_size, info.st_ino, info.st_ctime_ns) if info else None

    def read(self, record: str) -> str:
        cache = self._held_cache()
        if cache is not None and record in cache.get("_notebook_reads", {}):
            return cache["_notebook_reads"][record]
        text = _newlines_read(self._saved(record))
        if cache is not None:
            cache.setdefault("_notebook_reads", {})[record] = text
        return text

    def _saved(self, record: str) -> str:
        """The page exactly as it was saved, line endings included."""
        path, text = self.path(record), None
        stored = page_store.stored(self.root, record)
        if stored:
            text = page_store.read(self.root, record)
        if text is None and path.is_file():
            # In a category that has moved, this is a file REM could not take in: say why.
            if path.stat().st_size > MAX_NOTE_BYTES:
                raise RemError(f"{record} is larger than 1 MB, the page limit; split or trim it to use it")
            try:
                text = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError as error:
                raise RemError(f"{record} is not UTF-8 text; re-save it as UTF-8 to use it") from error
            if stored:
                raise RemError(f"{record} is a new file; it becomes a page the next time REM updates (`co rem sync`)")
        if text is None:
            raise RemError(f"Record not found: {record}; list the notebook for current record paths")
        return text

    def digest(self, record: str) -> str | None:
        """SHA-256 of the page as saved; None when there is none."""
        return hashlib.sha256(self._saved(record).encode("utf-8")).hexdigest() if self.exists(record) else None

    def write(self, record: str, content: str, *, migrating_privacy=False) -> bool:
        self.path(record, writing=True)
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_NOTE_BYTES:
            raise RemError("Markdown exceeds the one-megabyte writing limit")
        if KEY_SHAPES.search(content):
            raise RemError("Refusing to write secret-shaped content (a key or token) into a notebook page")
        previous = self.read(record) if self.exists(record) else None
        # A masked knowledge page keeps its number, or is given the next one, here where pages are written (#3385).
        from .masked import numbered
        from .tags import materialise_privacy, migrated
        if not migrating_privacy:
            if migrated(self.root):
                content = materialise_privacy(record, content, defaults=previous is None)
            content = numbered(self.root, record, content, previous)
        if previous == content:
            return False
        if previous:
            from .translate import index_legacy
            index_legacy(self.root, record, previous)
            content = _page_newlines(self._saved(record), content)
        self._save(record, content)
        return True

    def _save(self, record: str, text: str) -> None:
        if page_store.stored(self.root, record):
            page_store.write(self.root, record, text)
        else:
            atomic_write(self.path(record), text, newline="")
        self._invalidate_held(record)

    def delete(self, record: str) -> bool:
        path = self.path(record, writing=True)
        if not self.exists(record):
            return False
        if page_store.stored(self.root, record):
            page_store.delete(self.root, record)
        else:
            path.unlink()
            _changed(path)
        self._invalidate_held(record)
        return True

    def archive(self, record: str, target: Path | None = None) -> Path:
        """Take the page out of the notebook and keep its text under `.state/archived/`; caller holds the lock."""
        target = target or archive_path(self.root, record, new=True)
        atomic_write(target, self._saved(record), newline="")
        self.delete(record)
        return target

    def saved(self, record: str) -> str:
        """The page exactly as stored, line endings included, for `restore`."""
        return self._saved(record)

    def restore(self, record: str, text: str) -> None:
        """Put back text this notebook stored before, byte for byte; caller holds the lock."""
        self.path(record, writing=True)
        self._save(record, text)

    def move(self, record: str, to: str) -> None:
        """The same page under another name; the caller has checked that the name is free."""
        self._save(to, self._saved(record))
        self.delete(record)

    def search(self, query: str, category: str = "") -> list[dict]:
        if not query.strip():
            raise RemError("Search needs a nonempty query")
        found = []
        for record in self.list(category):
            for number, line in enumerate(self.read(record).splitlines(), 1):
                if query.casefold() in line.casefold():
                    found.append({"record": record, "line": number, "text": line[:500]})
        return found


# Last, because the page store is written with the names above.
from . import page_store  # noqa: E402

"""Incremental read-only importers for local session transcripts (Codex, Claude Code)."""

import copy
import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath

import zstandard

from .files import RemError, safe_path

# One real machine had 18 rollouts over 16 MB in a week (the largest 426 MB, almost
# all tool output). Files are never loaded whole: the consumed prefix is re-hashed
# in chunks, and at most this many bytes of the tail are walked per pass. What is
# left waits for the next pass, exactly like an unread batch.
SCAN_BYTES_PER_PASS = 64_000_000
TRUNCATION_NOTE = "\n[truncated by co rem: {dropped} more characters in the source]"
# Both clients write far more into the `user` turn than the user ever types, and it
# does not look like the user: Codex's <recommended_plugins>, <environment_context>,
# the repository AGENTS.md, the approval reviewer quoting the agent's own transcript
# back at it, goal re-injection; Claude Code's slash-command echoes and skill bodies.
# Measured over one real week of this machine's sessions: 1,493 of 2,062 `role: user`
# messages were the harness talking to itself, and they carried 97.2% of the
# characters -- which is where the notebook's git SHAs, CI counts, PR numbers and
# dead screenshot paths came from. A message that opens with a tag or one of these
# preambles was not typed by anyone.
INJECTED_BLOCK = re.compile(
    r"\s*(?:<[a-z_-]+(?:\s[^<>]{0,400})?>"
    r"|/rem-(?:init|extract|maintain|investigate|abstract) (?:<co_rem_task>|Read the composed stage)"
    r"|#\s*AGENTS\.md\b"
    r"|The following is the Codex agent history"
    r"|>>> TRANSCRIPT START"
    r"|Caveat: The messages below"
    r"|This session is being continued from a previous conversation"
    r"|Follow these instructions exactly\. They are the skill `"
    r"|Base directory for this skill:"
    r"|Automation: [^\n]+\nAutomation ID: [^\n]+)")
# What a typed Codex CLI message looks like: over 30 real days the CLI's `role: user`
# slot held 688 typed messages with exactly these three keys (median 172 characters)
# and 9,103 injected ones carrying `id` and a metadata passthrough as well (median
# 3,828). Recognising the typed shape, not the injection, means an unfamiliar message
# is skipped and counted instead of read.
TYPED_CODEX_KEYS = frozenset({"content", "role", "type"})
CODEX_INJECTED_KEY = "internal_chat_message_metadata_passthrough"
# Codex Desktop puts *every* user-slot message under that passthrough, typed or not, so
# its presence says nothing (#1978: 12,285 of 13,065 user-slot messages over 90 days
# were dropped for carrying it, every typed Desktop message among them). What does say
# something is `content_item_kinds`, one kind per content part: a message the person
# typed is all `user.*` (`user.text`, `user.image`); what the client adds names itself
# (`agents_md.instructions`, `environments.environment_context`,
# `plugins.recommendations`, `goal.internal_context`, `skills.selected_skill_instructions`,
# `generic.turn_aborted`). Older native Desktop turns recorded only turn_id;
# those also contain direct requests, alongside injected and scheduled prompts.
# Language alone cannot establish who supplied a message.
# Older native CLI records serialize turn metadata without an optional id. The same
# speaker, client-kind and injected-text checks still apply to that shape.
CODEX_TYPED_SHAPES = (TYPED_CODEX_KEYS, TYPED_CODEX_KEYS | {CODEX_INJECTED_KEY},
                      TYPED_CODEX_KEYS | {"id", CODEX_INJECTED_KEY})
TYPED_KIND = "user."
CODEX_DESKTOP = "Codex Desktop"
# Desktop puts the page open in its in-app browser in front of what was typed, as one
# block. The block goes and the typed words stay (122 messages in the 90 days).
BROWSER_CONTEXT = re.compile(r"\s*<in-app-browser-context>.*?</in-app-browser-context>\s*", re.S)
VOICE_INPUT = re.compile(
    r"\s*<realtime_delegation>\s*<input>([^<>]*)</input>\s*"
    r"<transcript_delta>.*?</transcript_delta>\s*</realtime_delegation>\s*", re.S)
# Unfamiliar user-slot messages in one pass before the run says the format moved.
UNRECOGNISED_ALARM = 20
SKIPPED = object()     # a user-slot message not read: the client's own machinery, expected
UNFAMILIAR = object()  # a user-slot message in a shape we do not know: the format moved
# Nobody types more than this in one message. What exceeds it is a file, a log or a
# tool result relayed as input (134M characters of it in one machine's 60 days);
# the head is kept so the maintainer knows what was pasted, the bulk is not.
MAX_MESSAGE_CHARS = 4000
# In a coding session only the user's messages are read. They are the user's
# will -- what was decided, asked for, corrected; the assistant's replies are
# execution: code, test counts, confirmations of what the user just said. Reading
# only the user halves a session (13.8k user rows against 28.8k assistant rows in
# one machine's 60 days) and loses nothing a notebook is for. Mail is different:
# there the other party is a person, and stays.
CODING_SPEAKERS = ("user",)


@dataclass
class Batch:
    items: list[dict]
    progress: dict
    skipped: int = 0        # user-slot messages not read: the client's own machinery
    unrecognised: int = 0   # of those, ones whose shape we do not know -- the alarm
    changed_files: list[str] = field(default_factory=list)  # skipped, with their old checkpoints intact
    missing_files: list[str] = field(default_factory=list)  # ephemeral sessions, counted in investigation coverage
    dropped_missing: int = 0  # queued mail that the provider now reports as missing
    listed: list[dict] = field(default_factory=list)  # every header a mail scan listed, for the ledger (#3693)
    listed_window: tuple | None = None  # the [start, end) those headers cover

    @property
    def unreadable(self) -> bool:
        """The transcript format has moved far enough that the user may be missing.

        Reading only the typed shape fails closed, which is the safe direction but a
        silent one: the notebook would go on reporting "nothing new" while the person
        talked all week. Twenty unfamiliar messages in one pass is not a fluke.
        """
        return self.unrecognised >= UNRECOGNISED_ALARM


def timestamp(value: str) -> datetime:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None:
            raise ValueError("missing timezone")
        return result.astimezone(timezone.utc)
    except (ValueError, TypeError, AttributeError) as error:
        raise RemError("Source contains an invalid timestamp") from error


LOCAL_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T[^\s]*(?:Z|[+-]\d{2}:?\d{2})")


def local_time(stamp, zone) -> str:
    # A Sydney reply's prose said 27 August but Sources said 28 August (2026-10-16).
    if LOCAL_TIMESTAMP.fullmatch(str(stamp)):
        return timestamp(str(stamp)).astimezone(zone).strftime("%Y-%m-%d %H:%M ") + str(zone)
    return ""


def with_local_times(items, zone) -> list[dict]:
    result = []
    for item in items:
        local = local_time(item.get("timestamp"), zone)
        copied = {}
        for key, value in item.items():
            if key == "local_time" and local:
                continue
            copied[key] = value
            if key == "timestamp" and local:
                copied["local_time"] = local
        result.append(copied)
    return result


def rem_task(cwd) -> bool:
    """A session run in a notebook's .state/tasks: REM's own work, never the user's words."""
    value = str(cwd or "")
    windows = PureWindowsPath(value)
    # Transcript paths belong to their producer, not the machine reading them.
    # Drive/UNC paths use Windows separators and case; POSIX keeps its case.
    parts = tuple(part.casefold() for part in windows.parts) if windows.drive else PurePosixPath(value).parts
    return any(parts[i:i + 2] == (".state", "tasks") for i in range(len(parts) - 1))


# How an absolute path starts, on this system or on the Windows side of it. A pattern that
# asked for "/" alone refused every file of a project that lives in D:\Projects (#2482).
ABSOLUTE_PATH = r"(?:/|[A-Za-z]:[\\/])"


@lru_cache(maxsize=512)
def local_path(value: str) -> str:
    """Translate imported Windows drive paths when this process runs in WSL."""
    if len(value) > 4096:
        return value
    windows = PureWindowsPath(value)
    if os.name == "nt" or not re.fullmatch(r"[A-Za-z]:", windows.drive) or not windows.is_absolute():
        return value
    converter = shutil.which("wslpath")
    if not converter:
        return value
    result = subprocess.run([converter, "-u", value], capture_output=True, text=True, timeout=5)
    mapped = result.stdout.strip()
    return mapped if result.returncode == 0 and mapped.startswith("/") else value


# ---- Codex rollouts: ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl ----

SESSION_SOURCE_PATTERN = r"(?:codex:[^\s:]+:\d+(?:-[0-9a-f]{8})?|claude-code:[^\s:]+:\d+)"
SESSION_SOURCE = re.compile(SESSION_SOURCE_PATTERN)


def session_source(kind: str, session: str, offset: int, text: str) -> str:
    source = f"{kind}:{session}:{offset}"
    return source + "-" + hashlib.sha256(text.encode()).hexdigest()[:8] if kind == "codex" else source


def legacy_session_source(source: str) -> str:
    """The id a Codex message had before its text hash; other ids are unchanged."""
    parsed = parse_session_source(source)
    return f"{parsed[0]}:{parsed[1]}:{parsed[2]}" if parsed else source


def parse_session_source(source: str) -> tuple[str, str, int] | None:
    """The kind, session and byte offset of a current or legacy session citation."""
    if not SESSION_SOURCE.fullmatch(source):
        return None
    kind, session, position = source.split(":")
    return kind, session, int(position.partition("-")[0])


def _codex_meta(first: dict) -> dict:
    if ({"id", "timestamp", "instructions"} <= set(first) <= {"id", "timestamp", "instructions", "git"}
            and all(isinstance(first[key], str) for key in ("id", "timestamp"))
            and (first["instructions"] is None or isinstance(first["instructions"], str))):
        timestamp(first["timestamp"])
        return {"id": first["id"], "legacy": True, "timestamp": first["timestamp"]}
    if first.get("type") != "session_meta" or not isinstance(first.get("payload"), dict):
        raise RemError("Unrecognized Codex rollout format")
    payload = first["payload"]
    if payload.get("originator") == "co_rem" or payload.get("source") == "co_rem":
        return {"skip": True}
    # REM's own turns: Codex records them as originator "connectonion" (as it
    # does co ai's, which are the user's), run in the notebook's .state/tasks.
    # The owner's page cited REM's model-access probe as the user's request (1.9.2b3).
    if rem_task(payload.get("cwd")):
        return {"skip": True}
    # A subagent's thread (the approval reviewer, a spawned worker) is Codex's
    # sidechain: its user slot is what the parent agent wrote or quoted back, and a
    # forked worker starts with a copy of the parent's messages. Its tool calls are
    # still the session's (a skill it loads was loaded), so only messages are refused.
    # Exec prompts are program-written too: on 2026-10-15 a person investigation
    # cited one as "the user's Codex note". Reuse the same message exclusion.
    source = payload.get("source")
    cwd = payload.get("cwd", "")
    return {"id": payload.get("id"), "cwd": local_path(cwd) if isinstance(cwd, str) else cwd,
            "subagent": (isinstance(source, dict) and "subagent" in source
                         or source == "exec" or payload.get("originator") == "codex_exec"),
            "interactive_cli": source == "cli" and payload.get("originator") in ("codex-tui", "codex_cli_rs"),
            "desktop": payload.get("originator") == CODEX_DESKTOP,
            "native_desktop": payload.get("originator") == CODEX_DESKTOP and source == "vscode"}


def _codex_message(row: dict, since: datetime, meta: dict | None = None) -> dict | None:
    """What the person typed in one rollout row: SKIPPED for the client's own
    machinery, UNFAMILIAR for a user-slot shape we do not know, None for any other row.

    `meta` is the file's `_codex_meta`; without it a row is judged as the CLI's.
    """
    meta = meta or {}
    if meta.get("legacy"):
        return _legacy_codex_message(row, since, meta)
    payload = row.get("payload", {})
    if row.get("type") != "response_item" or payload.get("type") != "message":
        return None
    if payload.get("role") not in CODING_SPEAKERS:
        return None
    if timestamp(row.get("timestamp")) < since:
        return None
    if meta.get("subagent"):
        return SKIPPED
    if set(payload) not in CODEX_TYPED_SHAPES:
        # Unknown payload fields are an alarm, passthrough or not: a client
        # format change must not quietly hide newly typed messages.
        return UNFAMILIAR
    passthrough = payload.get(CODEX_INJECTED_KEY)
    if passthrough is None and meta.get("desktop"):
        # Desktop writes every message it takes under the passthrough. A bare one in its
        # rollout is a Claude Code session it imported (all 780 in the owner's store
        # were), which co rem already reads from Claude Code itself.
        return SKIPPED
    if passthrough is not None:
        kinds = passthrough.get("content_item_kinds") if isinstance(passthrough, dict) else ()
        if not isinstance(passthrough, dict) or not isinstance(kinds, (list, type(None))):
            return UNFAMILIAR
        # Native CLI and older Desktop turns recorded only their turn id.
        # Exec wrappers, bare imported history and injected text remain excluded.
        native_turn = ((meta.get("interactive_cli") or meta.get("native_desktop"))
                       and set(passthrough) == {"turn_id"}
                       and isinstance(passthrough["turn_id"], str) and bool(passthrough["turn_id"]))
        if not kinds and not native_turn:
            return SKIPPED
        if kinds and not all(isinstance(kind, str) and kind.startswith(TYPED_KIND) for kind in kinds):
            return SKIPPED
    content = payload.get("content", [])
    text = "\n".join(part["text"] for part in content if isinstance(part, dict)
                     and part.get("type") in ("input_text", "output_text")
                     and isinstance(part.get("text"), str))
    if passthrough is not None and BROWSER_CONTEXT.match(text):
        text = BROWSER_CONTEXT.sub("", text, count=1)
    scope = ""
    if meta.get("native_desktop") and (voice := VOICE_INPUT.fullmatch(text)):
        text = voice[1]
        scope = "Codex Desktop voice transcription; only explicit input, transcript delta omitted; wording may contain recognition errors"
    elif passthrough is not None and meta.get("native_desktop") and set(passthrough) == {"turn_id"}:
        scope = "Older native Codex Desktop turn; client content kinds were not recorded"
    item = _spoken(payload["role"], text, row["timestamp"])
    if item and scope:
        item["input_scope"] = scope
    return item or SKIPPED


def _legacy_codex_message(row: dict, since: datetime, meta: dict):
    """Older native records have a session date, not a per-message timestamp."""
    if row.get("type") != "message" or row.get("role") != "user":
        return None
    if timestamp(meta["timestamp"]) < since:
        return None
    content = row.get("content")
    if (set(row) != {"type", "id", "role", "content"} or not isinstance(content, list)
            or not all(isinstance(part, dict) and part.get("type") == "input_text"
                       and isinstance(part.get("text"), str) for part in content)):
        return UNFAMILIAR
    item = _spoken("user", "\n".join(part["text"] for part in content), meta["timestamp"])
    if item:
        item["timestamp_scope"] = "Legacy session start only; individual message time was not recorded"
    return item or SKIPPED


# ---- Claude Code transcripts: ~/.claude/projects/<encoded cwd>/<session>.jsonl ----

def _claude_meta(first: dict) -> dict:
    # The first row is often a snapshot or mode record without a session id; the
    # id and cwd are repeated on every message row, so they are read from there.
    cwd = first.get("cwd", "")
    return {"id": first.get("sessionId"), "cwd": local_path(cwd) if isinstance(cwd, str) else cwd}


def automated(row: dict) -> bool:
    """A prompt a program sent through `claude -p` or the SDK, not one the user typed.

    A launchd job's "The user explicitly authorized a campaign of weekly LinkedIn
    articles. Schedule exactly one article…" became the user's request to
    schedule it on projects/layeredvisions (2026-10-14). On this machine 1,437
    of 1,454 sessions opened that way were schedulers, harnesses and REM's own
    turns; the user types into `entrypoint: cli`."""
    if not (str(row.get("entrypoint") or "").startswith("sdk") or row.get("promptSource") in ("sdk", "system")):
        return False
    # The desktop and phone apps send what a person types through the SDK as well (#3604): on the owner's Mac 300
    # such rows, six whole conversations among them, were dropped as a program's. The client says who sent it:
    # `origin.kind` is "human" and `clientPlatform` names the app (desktop_app, ios, android). A script's
    # `claude -p` has neither (turnOrigin "sdk"); a task notification has another origin.
    origin = row.get("origin")
    typed_in_a_client = (isinstance(origin, dict) and origin.get("kind") == "human"
                         and isinstance(row.get("clientPlatform"), str) and bool(row["clientPlatform"]))
    return not typed_in_a_client


def _claude_message(row: dict, since: datetime, meta: dict | None = None) -> dict | None:
    role = row.get("type")
    if role not in CODING_SPEAKERS:
        return None
    message = row.get("message")
    if not isinstance(message, dict):
        return None
    if timestamp(row.get("timestamp")) < since:
        return None
    # `userType` is "external" on every row and says nothing. What separates the two
    # is: a meta row (a skill body, a caveat, a system reminder), a sidechain row (a
    # prompt the assistant wrote for its own subagent -- "You are one finder angle in
    # a code review…"), and the shape of the content.
    # A compaction summary sits in the user slot and is the client's own text: eight of them, up to 17,000
    # characters each, were filed as what the owner typed (#3604).
    if (row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary") or rem_task(row.get("cwd"))
            or automated(row)):
        return SKIPPED
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list) and any(isinstance(p, dict) and p.get("type") == "image" for p in content):
        # A pasted image with a line about it: typed, and the text is the typed part.
        text = "\n".join(part["text"] for part in content if isinstance(part, dict)
                         and part.get("type") == "text" and isinstance(part.get("text"), str))
    elif isinstance(content, list):
        # tool_result, documents, and lists of bare text blocks -- which over 30 days
        # were only the client's own "[Request interrupted by user]" markers.
        known = {"text", "tool_result", "tool_use", "thinking", "image", "document"}
        return SKIPPED if {p.get("type") for p in content if isinstance(p, dict)} <= known else UNFAMILIAR
    else:
        return UNFAMILIAR
    item = _spoken(role, text, row["timestamp"])
    if not item:
        return SKIPPED  # an injected block or an empty turn, not something typed
    cwd = row.get("cwd", "")
    item["cwd"] = local_path(cwd) if isinstance(cwd, str) else cwd
    item["session"] = row.get("sessionId")
    return item


def _spoken(role: str, text: str, when: str) -> dict | None:
    if not text.strip():
        return None
    if role == "user" and INJECTED_BLOCK.match(text):
        return None
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[:MAX_MESSAGE_CHARS] + TRUNCATION_NOTE.format(dropped=len(text) - MAX_MESSAGE_CHARS)
    return {"role": role, "text": text, "timestamp": when}


KINDS = {
    "codex": {"glob": "rollout-*.jsonl", "meta": _codex_meta, "message": _codex_message},
    "claude-code": {"glob": "*.jsonl", "meta": _claude_meta, "message": _claude_message},
}


# Codex compresses older sessions in place: rollout-X.jsonl becomes rollout-X.jsonl.zst.
# 22,000 of 22,800 Codex files on one machine were compressed and none were read (#2943).
COMPRESSED = ".zst"


class _Decompressed(io.RawIOBase):
    """A .zst session read as the plain bytes it holds, so offsets and digests are the plain file's.

    zstandard reads forward only; a seek back decompresses again from the start of
    the same open file, which still works if Codex unlinks it meanwhile.
    """

    def __init__(self, path: Path):
        super().__init__()
        self._file = path.open("rb")
        self._restart()

    def _restart(self):
        self._file.seek(0)
        self._stream = zstandard.ZstdDecompressor().stream_reader(self._file, closefd=False)
        self._position = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def readinto(self, buffer):
        count = self._stream.readinto(buffer)
        self._position += count
        return count

    def tell(self):
        return self._position

    def seek(self, offset, whence=io.SEEK_SET):
        if whence == io.SEEK_CUR:
            offset += self._position
        elif whence != io.SEEK_SET:
            raise io.UnsupportedOperation("a compressed session seeks from its start only")
        if offset < self._position:
            self._restart()
        while self._position < offset:
            chunk = self._stream.read(min(1 << 20, offset - self._position))
            if not chunk:
                break
            self._position += len(chunk)
        return self._position

    def close(self):
        if not self.closed:
            self._stream.close()
            self._file.close()
        super().close()


def open_session(path: Path):
    """A session transcript as binary lines, decompressed when Codex has compressed it."""
    if path.name.endswith(COMPRESSED):
        return io.BufferedReader(_Decompressed(path), 1 << 20)
    return path.open("rb")


def read_session(path: Path) -> bytes:
    """The whole transcript's plain bytes."""
    with open_session(path) as handle:
        return handle.read()


def progress_name(name: str) -> str:
    """A compressed session keeps its plain twin's progress, so compressing it reads nothing again."""
    return name[:-len(COMPRESSED)] if name.endswith(COMPRESSED) else name


def session_paths(directory: Path, kind: str) -> list[Path]:
    """Every session under `directory`, plain or compressed, one per session; links are the caller's to refuse."""
    pattern = KINDS[kind]["glob"]
    plain = set(directory.rglob(pattern))
    packed = {path for path in directory.rglob(pattern + COMPRESSED)
              if path.with_name(progress_name(path.name)) not in plain}
    return sorted(plain | packed)


def source_files(subscription: dict) -> list[Path]:
    root = Path(subscription["root"])
    if root.is_symlink():
        raise RemError("Session source root cannot be a symlink")
    pattern = KINDS[subscription.get("kind", "codex")]["glob"]
    # os.walk does not descend into linked folders, so only each file needs the
    # link check; safe_path checked every folder of every file, 41 s of an
    # 80-second scan over 15,000 rollouts (2026-10-20).
    paths = []
    for current, dirs, files in os.walk(root):
        folder = Path(current)
        inside = folder.relative_to(root).parts
        for name in files:
            # A session in both forms (Codex compressing it now) is read once, as the plain file.
            if fnmatch.fnmatchcase(name, pattern) or (
                    fnmatch.fnmatchcase(progress_name(name), pattern) and progress_name(name) not in files):
                path = folder / name
                if any(part.startswith(".") for part in (*inside, name)) or path.is_symlink():
                    safe_path(root, "/".join((*inside, name)))  # raises the same error it always did
                paths.append(path)
    return sorted(paths)


def pending_metadata(subscription: dict, progress: dict) -> dict:
    root = Path(subscription["root"])
    changed = 0
    for path in source_files(subscription):
        old = progress.get(progress_name(path.relative_to(root).as_posix()), {})
        stat = path.stat()
        if (stat.st_size != old.get("size", old.get("offset")) or stat.st_mtime_ns != old.get("mtime_ns")):
            changed += 1
    return {"candidate_files": changed, "message_count": None,
            "source_available": root.is_dir(), "body_reads": False}


class ChangedPrefix(RemError):
    """A consumed transcript was rewritten; its checkpoint must remain untouched."""


def _verify_prefix(source, offset: int, expected) -> "hashlib._Hash":
    """Re-hash the consumed prefix without holding it; a rewrite must not pass as an append."""
    digest = hashlib.sha256()
    remaining = offset
    while remaining:
        chunk = source.read(min(1 << 20, remaining))
        if not chunk:
            raise ChangedPrefix("Previously processed source prefix changed; progress preserved for diagnosis")
        digest.update(chunk)
        remaining -= len(chunk)
    if offset and digest.hexdigest() != expected:
        raise ChangedPrefix("Previously processed source prefix changed; progress preserved for diagnosis")
    return digest


@contextmanager
def _read_rollout(path: Path, old: dict, kind: str):
    try:
        handle = open_session(path)
    except FileNotFoundError:
        # Codex may archive/remove a rollout after it was listed or statted.
        yield None, {"missing": True}, 0, None
        return
    with handle as source:
        with _rollout(source, old, kind) as opened:
            yield opened


@contextmanager
def _read_rollout_data(data: bytes, old: dict, kind: str):
    with io.BytesIO(data) as source:
        with _rollout(source, old, kind) as opened:
            yield opened


@contextmanager
def _rollout(source, old: dict, kind: str):
    offset = old.get("offset", 0)
    if type(offset) is not int or offset < 0:
        raise RemError("Invalid source progress; preserve it for diagnosis")
    # The first line is taken before the prefix is hashed, so the hash ends at the
    # offset and nothing seeks back: a compressed session seeks back by decompressing
    # from its start, and was decompressed three times to be read once (11-16).
    head = source.readline(1_000_000)
    source.seek(0)
    try:
        digest = _verify_prefix(source, offset, old.get("digest"))
    except ChangedPrefix:
        yield None, {}, offset, None
        return
    try:
        first = json.loads(head)
    except (ValueError, UnicodeError) as error:
        raise RemError("Invalid session metadata") from error
    if not isinstance(first, dict):
        raise RemError("Unrecognized session transcript format")
    meta = KINDS[kind]["meta"](first)
    yield source, meta, offset, digest


def _fit(item: dict, max_chars: int) -> dict:
    """A pasted log in one message must not block that session forever; keep its head."""
    if len(json.dumps(item, ensure_ascii=False)) <= max_chars:
        return item
    text, keep = item["text"], len(item["text"])
    while keep > 100:
        keep = keep * 3 // 4
        cut = {**item, "text": text[:keep] + TRUNCATION_NOTE.format(dropped=len(text) - keep)}
        if len(json.dumps(cut, ensure_ascii=False)) <= max_chars:
            return cut
    raise RemError("Batch input limit is too small to hold one message; raise limits.input_chars_per_batch")


def collect(subscription: dict, progress: dict, max_items: int, max_chars: int, *, scan_bytes: int = 0) -> Batch:
    """The next batch of typed messages. `scan_bytes` ends the batch once that much has been walked,
    so a caller that saves progress between batches is never far from its last save."""
    if not subscription.get("enabled") or not subscription.get("consented"):
        raise RemError("Source is disabled or not yet authorized; run start to confirm access")
    kind = subscription.get("kind", "codex")
    if kind not in KINDS:
        raise RemError(f"No importer for source kind {kind!r}")
    files, missing = [], []
    root = Path(subscription["root"])
    for path in source_files(subscription):
        try:
            stat = path.stat()
        except FileNotFoundError:
            # An ephemeral rollout can disappear before its first read too.
            missing.append(path.relative_to(root).as_posix())
            continue
        files.append((path, stat))
    files.sort(key=lambda pair: pair[1].st_mtime_ns)
    batch = _collect_files(subscription, progress, max_items, max_chars, files, _read_rollout, scan_bytes=scan_bytes)
    batch.missing_files = missing + batch.missing_files
    return batch


def collect_data(data: bytes, path: Path, stat, subscription: dict, progress: dict,
                 max_items: int = 4_000, max_chars: int = 20_000_000, *, unfamiliar=None) -> Batch:
    """The same checkpoints and batch limits, over one already-read transcript."""
    return _collect_files(subscription, progress, max_items, max_chars, [(path, stat)],
                          lambda path, old, kind: _read_rollout_data(data, old, kind), unfamiliar=unfamiliar)


def _collect_files(subscription, progress, max_items, max_chars, files, read_rollout, unfamiliar=None,
                   scan_bytes=0):
    kind = subscription.get("kind", "codex")
    parse = KINDS[kind]["message"]
    root, since = Path(subscription["root"]), timestamp(subscription["since"])
    result, updated, used = [], copy.deepcopy(progress), 0
    skipped = unrecognised = walked = 0
    changed_files, missing_files = [], []
    # Oldest session first. The notebook should grow the way the user's understanding
    # did -- later sessions revising earlier pages -- and a backfill that starts at the
    # lookback and walks forward is also the only way to exercise, in a test, what a
    # year of maintenance does to the pages. Progress is per file; order changes
    # nothing else. (`sync --all` is what makes a long backfill finish in one go.)
    # One stat per file, and names cut from the root's prefix: Path.relative_to on
    # 15,000 rollouts was half of a warm scan (2026-10-20).
    prefix = len(str(root).rstrip("/")) + 1
    for path, stat in files:
        if scan_bytes and walked >= scan_bytes and updated != progress:
            # Only once something advanced: a batch that changed nothing reads as "no more".
            break
        name = progress_name(str(path)[prefix:].replace("\\", "/"))
        old = progress.get(name, {})
        # A compressed file's size is not its plain offset: it keeps its own size to compare.
        packed = {"size": stat.st_size} if path.name.endswith(COMPRESSED) else {}
        if stat.st_size == old.get("size", old.get("offset")) and stat.st_mtime_ns == old.get("mtime_ns"):
            continue
        if old.get("skipped"):
            # Whether a session is read is decided by its first line, which an append
            # cannot change: a grown skipped session stays skipped, unopened. Its entry
            # is left as it was, so a running REM turn never reads as new progress.
            continue
        # Messages are appended with their own time, so a file last written before the
        # lookback cannot hold one inside it. On first start this is most of the store.
        if datetime.fromtimestamp(stat.st_mtime, timezone.utc) < since:
            continue
        with read_rollout(path, old, kind) as (source, meta, offset, digest):
            if source is None:
                (missing_files if meta.get("missing") else changed_files).append(name)
                continue
            if meta.get("skip") or (subscription.get("project") and kind == "codex"
                                    and meta.get("cwd") != subscription["project"]):
                # Recorded, or every scan reopened it: 11,473 of REM's own Codex turns
                # were reopened on each 80-second scan of one machine (2026-10-20).
                updated[name] = {"offset": stat.st_size, "mtime_ns": stat.st_mtime_ns, "skipped": True, **packed}
                continue
            # A subject scope keeps whole sessions, so its items are held until the
            # session says whether it is about that subject. Grouping by directory
            # cannot do this work: 701 of 830 Codex sessions over six months on one
            # real machine ran in the same workspace directory.
            about = (subscription.get("about") or "").strip().lower()
            held, matched = [], not about
            scanned = 0
            walked += offset  # the prefix was read to be verified
            while scanned < SCAN_BYTES_PER_PASS:
                line = source.readline()
                if not line or not line.endswith(b"\n"):
                    break  # A running session may still be writing this last line.
                item = None
                # Nearly every byte of a large transcript is tool output. Only lines that
                # can be a user/assistant message are worth parsing; the rest are consumed.
                if b'"message"' in line and b'"role"' in line:
                    try:
                        row = json.loads(line)
                        item = parse(row, since, meta) if isinstance(row, dict) else None
                    except (ValueError, UnicodeError, AttributeError, TypeError) as error:
                        raise RemError("Invalid complete source line; progress was not advanced") from error
                if item is SKIPPED or item is UNFAMILIAR:
                    if item is UNFAMILIAR and unfamiliar is not None:
                        unfamiliar.append(offset)
                    skipped += 1
                    unrecognised += item is UNFAMILIAR
                    item = None
                if item:
                    if subscription.get("project") and kind != "codex" and item.get("cwd") != subscription["project"]:
                        item = None
                if item:
                    session = item.pop("session", None) or meta.get("id") or name
                    project = item.pop("cwd", None) or meta.get("cwd", "")
                    item.update({"source": session_source(kind, session, offset, item["text"]), "reference": path.as_uri(),
                                 "project": project})
                    item = _fit(item, max_chars)
                    size = len(json.dumps(item, ensure_ascii=False))
                    if about:
                        matched = matched or about in item["text"].lower()
                        held.append((item, size, offset))
                    else:
                        if len(result) >= max_items or used + size > max_chars:
                            return Batch(result, updated, skipped, unrecognised, changed_files, missing_files=missing_files)
                        result.append(item)
                        used += size
                offset += len(line)
                scanned += len(line)
                walked += len(line)
                digest.update(line)
                updated[name] = {"offset": offset, "digest": digest.hexdigest(),
                                 "mtime_ns": stat.st_mtime_ns}
            if packed and not line:
                # A compressed session is complete: read to its end, it is not opened again.
                updated[name] = {**updated.get(name, old), "mtime_ns": stat.st_mtime_ns, **packed}
            if held and matched:
                for item, size, at in held:
                    if len(result) >= max_items or used + size > max_chars:
                        # Stop before this message and leave the file's cursor on it, so
                        # the rest of the session is the next batch rather than lost.
                        updated[name] = {**updated[name], "offset": at, "digest": _digest_to(source, at)}
                        return Batch(result, updated, skipped, unrecognised, changed_files, missing_files=missing_files)
                    result.append(item)
                    used += size
    return Batch(result, updated, skipped, unrecognised, changed_files, missing_files=missing_files)


def _digest_to(source, offset: int) -> str:
    """Hash the already-open rollout: it may have been unlinked since opening."""
    position = source.tell()
    source.seek(0)
    digest, left = hashlib.sha256(), offset
    while left > 0:
        chunk = source.read(min(1_000_000, left))
        if not chunk:
            break
        digest.update(chunk)
        left -= len(chunk)
    source.seek(position)
    return digest.hexdigest()

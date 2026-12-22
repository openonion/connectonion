"""Saved mail in the authoritative notebook database (#3662).

One row per provider message in `notebook.db`: headers, and the body once REM has read it. Until 1.9.9 each mail
was a JSON file under `.state/mail/`. The first use after an upgrade copies those files in, compares every copy
with its file, and only then commits. The files stay where they are and nothing reads or writes them again.
"""

from contextlib import closing, contextmanager
import hashlib
import json
import logging
from pathlib import Path
import re
import shlex
import sqlite3

from ..environment import selected_command
from . import notebook_db
from .files import RemError, read_json, state_path

PROVIDERS = ("gmail", "outlook")
SCHEMA = (
    """CREATE TABLE mail (
    provider TEXT NOT NULL CHECK(provider IN ('gmail', 'outlook')),
    id TEXT NOT NULL,
    short TEXT NOT NULL,
    first_window INTEGER NOT NULL,
    thread TEXT NOT NULL,
    headers TEXT NOT NULL CHECK(json_valid(headers)),
    body TEXT,
    PRIMARY KEY (provider, id)
)""",
    "CREATE INDEX mail_by_short ON mail(provider, short)",
)
# The old layout, in the order it was read: a first-window original wins over a later copy of the same message.
OLD_FOLDERS = (("messages", True), ("observed", False), ("observed-metadata", False))
# Notebooks this process has seen with the table in place: thousands of citations each open the file once, not twice.
_READY: set[Path] = set()
CITED = re.compile(r"(gmail|outlook):(.+)", re.S)


def short_id(message_id: str) -> str:
    """How a page cites a mail: `gmail:<these 12 characters>`."""
    return hashlib.sha256(message_id.encode("utf-8")).hexdigest()[:12]


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _snapshot(row) -> dict:
    provider, message_id, headers, body = row
    return {"provider": provider, "id": message_id, **json.loads(headers), "body": body}


# ---- opening, and the one import ------------------------------------------------------------------------

def _old_files(root: Path):
    """(path, provider, first_window) for each mail file of the old layout."""
    for name, first_window in OLD_FOLDERS:
        for provider in PROVIDERS:
            folder = state_path(root, f"mail/{name}/{provider}")
            for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
                yield path, provider, first_window


def _threads(root: Path) -> dict:
    """First-window files never held their conversation; the map's inventory does."""
    inventory = state_path(root, "source-inventory.jsonl")
    rows = (json.loads(line) for line in inventory.read_text(encoding="utf-8").splitlines() if line.strip()) \
        if inventory.is_file() else ()
    return {(row.get("source"), row.get("id")): row.get("thread") or "" for row in rows if row.get("type") == "mail"}


def _import(db, root: Path) -> None:
    threads, damaged = _threads(root), []
    for path, provider, first_window in _old_files(root):
        try:
            saved = read_json(path, {})
        except RemError:
            saved = {}
        body, message_id = saved.pop("body", None), saved.pop("id", None)
        if (not message_id or saved.pop("provider", saved.get("source")) != provider
                or not (isinstance(body, str) or path.parent.parent.name == "observed-metadata")):
            damaged.append(path.name)
            continue
        if saved.get("type") == "mail":
            saved = {key: value for key, value in saved.items() if key not in ("type", "source")}
        thread = saved.pop("thread", "") or threads.get((provider, message_id), "")
        before = _find(db, provider, message_id)
        _put(db, provider, message_id, saved, body, thread=thread, first_window=first_window)
        if before is None and _find(db, provider, message_id) != {"provider": provider, "id": message_id, **saved, "body": body}:
            raise RemError(f"Saved mail was not moved: the copy of {path.name} differs from the file. Nothing was changed.")
    if damaged:
        logging.getLogger(__name__).warning(
            "%d saved mail file(s) could not be read and were left in .state/mail: %s",
            len(damaged), ", ".join(damaged[:5]))


def _prepare(root: Path) -> None:
    """Create the table and bring the old files in, once, in one transaction."""
    with notebook_db.moving(root, what="mail") as db:
        if not notebook_db.has_table(db, "mail"):
            for statement in SCHEMA:
                db.execute(statement)
            _import(db, root)


@contextmanager
def _open(root: Path, *, write: bool = False):
    """A connection to the mail table. Reading a notebook with no saved mail creates nothing."""
    root = Path(root).resolve()
    if root not in _READY or not notebook_db.path(root).is_file():
        _READY.discard(root)
        if not notebook_db.holds(root, "mail"):
            if not write and next(_old_files(root), None) is None:
                with closing(sqlite3.connect(":memory:")) as db:
                    for statement in (notebook_db.META, *SCHEMA):
                        db.execute(statement)
                    yield db
                return
            _prepare(root)
        _READY.add(root)
    with notebook_db.opened(root, write=write, what="mail") as db:
        if notebook_db.has_table(db, "mail"):
            yield db
            return
    # The file was put back or rebuilt while this process ran, and mail has not moved into the new one yet.
    _READY.discard(root)
    with _open(root, write=write) as db:
        yield db


# ---- one message ------------------------------------------------------------------------------------------

def _find(db, provider, message_id):
    row = db.execute("SELECT provider, id, headers, body FROM mail WHERE provider=? AND id=?",
                     (provider, message_id)).fetchone()
    return _snapshot(row) if row else None


def _put(db, provider, message_id, headers, body, *, thread, first_window) -> None:
    """The first body kept for a message stays; a later save only adds what was missing."""
    db.execute(
        """INSERT INTO mail VALUES (:provider, :id, :short, :first, :thread, :headers, :body)
           ON CONFLICT(provider, id) DO UPDATE SET
             headers = CASE WHEN mail.body IS NULL AND excluded.body IS NOT NULL THEN excluded.headers ELSE mail.headers END,
             body = coalesce(mail.body, excluded.body),
             thread = CASE WHEN mail.thread = '' THEN excluded.thread ELSE mail.thread END,
             first_window = max(mail.first_window, excluded.first_window)""",
        {"provider": provider, "id": message_id, "short": short_id(message_id), "first": int(first_window),
         "thread": thread, "headers": _json(headers), "body": body})
    db.execute("INSERT INTO meta VALUES ('mail:revision', '1') "
               "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")


def save(root: Path, provider: str, message_id: str, headers: dict, body: str | None, *, thread: str = "",
         first_window: bool = False) -> dict:
    """Keep one message, and return what is kept: the body read first, not necessarily this one."""
    if provider not in PROVIDERS or not message_id:
        raise RemError("Saved mail needs a provider and message ID")
    with _open(root, write=True) as db:
        _put(db, provider, message_id, headers, body, thread=thread or "", first_window=first_window)
        return _find(db, provider, message_id)


def keep_in_first_window(root: Path, provider: str, message_id: str, *, thread: str = "") -> bool:
    """Whether the body is already saved; one an investigation read first now counts for the first window too."""
    with _open(root) as db:
        row = db.execute("SELECT first_window FROM mail WHERE provider=? AND id=? AND body IS NOT NULL",
                         (provider, message_id)).fetchone()
    if row and not row[0]:
        save(root, provider, message_id, {}, None, thread=thread, first_window=True)
    return row is not None


def find(root: Path, provider: str, message_id: str) -> dict | None:
    """One saved mail with its body, by the provider's own ID."""
    if provider not in PROVIDERS or not message_id:
        return None
    with _open(root) as db:
        saved = _find(db, provider, message_id)
    return saved if saved and saved["body"] is not None else None


def cited(root: Path, source: str) -> dict | None:
    """The saved mail a citation names, by native ID or by its 12-character form; None when unsure."""
    match = CITED.fullmatch(source or "")
    if not match:
        return None
    provider, name = match.groups()
    if saved := find(root, provider, name):
        return saved
    with _open(root) as db:
        rows = db.execute("SELECT provider, id, headers, body FROM mail WHERE provider=? AND short=?",
                          (provider, name)).fetchmany(2)
    return _snapshot(rows[0]) if len(rows) == 1 and rows[0][3] is not None else None


# ---- all of them ------------------------------------------------------------------------------------------

def listing(root: Path, *, provider: str = "", first_window: bool = False):
    """Every saved mail with a body, with its conversation, in a stable order."""
    with _open(root) as db:
        keys = [key for key, in db.execute(
            "SELECT rowid FROM mail WHERE body IS NOT NULL AND (?1 = '' OR provider = ?1) AND first_window >= ?2 "
            "ORDER BY provider, short", (provider, int(first_window)))]
    # A few at a time: a mailbox does not fit in memory comfortably, and a reader must not hold off a writer.
    for start in range(0, len(keys), 200):
        with _open(root) as db:
            rows = [db.execute("SELECT provider, id, headers, body, thread FROM mail WHERE rowid=?", (key,)).fetchone()
                    for key in keys[start:start + 200]]
        yield from ({**_snapshot(row[:4]), "thread": row[4]} for row in rows)


def headers(root: Path) -> list[dict]:
    """Who, when and about what for every mail kept, without reading the bodies."""
    with _open(root) as db:
        rows = db.execute("SELECT provider, id, thread, headers FROM mail ORDER BY provider, short").fetchall()
    kept = ("date", "from", "to", "cc", "subject", "reply_to")
    return [{"type": "mail", "source": provider, "id": message_id,
             **{key: value for key, value in json.loads(data).items() if key in kept}, "thread": thread}
            for provider, message_id, thread, data in rows]


def count(root: Path, *, first_window: bool = False) -> dict:
    with _open(root) as db:
        return dict(db.execute("SELECT provider, count(*) FROM mail WHERE body IS NOT NULL AND first_window >= ? "
                               "GROUP BY provider", (int(first_window),)))


def revision(root: Path) -> int:
    """Changes whenever a mail is added or completed; what is built from mail compares it."""
    with _open(root) as db:
        row = db.execute("SELECT value FROM meta WHERE key='mail:revision'").fetchone()
    return int(row[0]) if row else 0


def written_out(mail: dict) -> str:
    """One saved mail as text: who, when and about what, then the body."""
    people = {key: "; ".join(value) if isinstance(value, list) else value or ""
              for key, value in mail.items() if key in ("from", "to", "cc")}
    lines = [f"Mail: {mail['provider']}:{short_id(mail['id'])}", f"Date: {mail.get('date', '')}",
             *(f"{key.capitalize()}: {value}" for key, value in people.items() if value),
             f"Subject: {mail.get('subject', '')}", "", mail["body"].rstrip("\n"), ""]
    return "\n".join(lines)


def search_command(root: Path) -> str:
    """What a model runs to look through saved mail; a page or a turn's own files do not hold it all."""
    return selected_command(f"co rem --root {shlex.quote(str(root))} search TEXT --mail")


def search(root: Path, text: str, *, limit: int = 50) -> list[dict]:
    """Saved mail holding `text` in its body, subject, people or conversation, newest first."""
    if not text.strip():
        raise RemError("Search needs a nonempty query")
    needle = "%" + re.sub(r"([\\%_])", r"\\\1", text.strip()) + "%"
    with _open(root) as db:
        rows = db.execute(
            r"""SELECT provider, short, headers, body, thread FROM mail WHERE body IS NOT NULL AND (body LIKE ?1 ESCAPE '\'
                OR headers LIKE ?1 ESCAPE '\' OR thread LIKE ?1 ESCAPE '\')
                ORDER BY json_extract(headers, '$.date') DESC LIMIT ?2""", (needle, limit)).fetchall()
    found = []
    for provider, short, data, body, thread in rows:
        data = json.loads(data)
        line = next((line.strip() for line in body.splitlines() if text.strip().casefold() in line.casefold()), "")
        found.append({"source": f"{provider}:{short}", "thread": thread, "text": line[:500],
                      **{key: data.get(key, "") for key in ("date", "from", "subject")}})
    return found

"""Notebook pages in the authoritative notebook database, one category at a time (#3662).

A page is saved in `notebook.db` first. Then its Markdown file is written where it always was, read-only, for people,
models and file search. REM reads the database, so an edit to that file changes nothing.

`bring_in` runs whenever a command takes the notebook's lock. The first time, it copies the files that are there. After
that it takes in a page file only when REM has no page of that name, so a page moved back from `.state/archived/`
returns, and it writes again any file that is missing or was left unwritten.
"""

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import time
import unicodedata

from . import notebook_db
from .files import Notebook, RemError, _changed, atomic_write, safe_path

# The categories that have moved; the others are still files.
CATEGORIES = ("people", "projects")
SCHEMA = """CREATE TABLE IF NOT EXISTS pages (
    record TEXT PRIMARY KEY,
    body TEXT NOT NULL,
    written INTEGER NOT NULL
)"""
# A page whose file is not up to date yet. It is set in the transaction that changes the page.
WAITING = "page-file:"
# A page the owner deleted, with what a map would find it by. It goes when a page of that name is saved again.
DELETED = "page-deleted:"
# Notebooks this process has seen a category moved in.
_MOVED: set[tuple[Path, str]] = set()


def _moved_key(category: str) -> str:
    return f"pages:{category}"


def stored(root: Path, record: str) -> bool:
    """Whether this page, or category, lives in the database."""
    category = record.split("/", 1)[0]
    if category not in CATEGORIES or record.endswith(".policy.md"):  # a policy sits beside its page and is a file
        return False
    if not notebook_db.path(root).is_file():
        _MOVED.discard((root, category))
        return False
    if (root, category) not in _MOVED:
        if not notebook_db.holds(root, "pages"):
            return False
        with _open(root) as db:
            if not db.execute("SELECT 1 FROM meta WHERE key=?", (_moved_key(category),)).fetchone():
                return False
        _MOVED.add((root, category))
    return True


@contextmanager
def _open(root: Path, *, write: bool = False):
    with notebook_db.opened(root, write=write, what="a page") as db:
        if not notebook_db.has_table(db, "pages"):  # an older notebook.db was put back while this process ran
            _MOVED.clear()
            raise RemError("notebook.db was replaced by one without pages. Try again: REM reads the files until they move in.")
        yield db


def _same_name(record: str) -> str:
    return unicodedata.normalize("NFC", record).casefold()


def _row(db, root: Path, record: str, columns: str = "record"):
    """The page's row. Where the disk treats `Ada.md` and `ada.md` as one file, they are one page."""
    row = db.execute(f"SELECT {columns} FROM pages WHERE record=?", (record,)).fetchone()
    if row is None and (root / record).is_file():
        for name, in db.execute("SELECT record FROM pages").fetchall():
            if _same_name(name) == _same_name(record):
                return db.execute(f"SELECT {columns} FROM pages WHERE record=?", (name,)).fetchone()
    return row


def read(root: Path, record: str) -> str | None:
    """The page exactly as saved, line endings included."""
    with _open(root) as db:
        row = _row(db, root, record, "body")
    return row[0] if row else None


def _in(category: str) -> tuple[str, str]:
    return category + "/", category + "0"  # "0" is the character after "/"


def records(root: Path, category: str) -> list[str]:
    """The pages of a category, in the order a folder listing gives."""
    with _open(root) as db:
        rows = db.execute("SELECT record FROM pages WHERE record >= ? AND record < ?", _in(category)).fetchall()
    return sorted((record for record, in rows), key=lambda record: record.split("/"))


def bodies(root: Path, category: str) -> dict[str, str]:
    with _open(root) as db:
        rows = db.execute("SELECT record, body FROM pages WHERE record >= ? AND record < ?", _in(category)).fetchall()
    return dict(sorted(rows, key=lambda row: row[0].split("/")))


def stamps(root: Path, category: str) -> dict[str, tuple[int, int]]:
    """{page: (when it was written in ns, its size)}, what a file's own time and size used to say."""
    with _open(root) as db:
        rows = db.execute("SELECT record, written, length(CAST(body AS BLOB)) FROM pages WHERE record >= ? AND record < ?",
                          _in(category)).fetchall()
    return {record: (written, size) for record, written, size in rows}


def stamp(root: Path, record: str) -> tuple[int, int] | None:
    with _open(root) as db:
        return _row(db, root, record, "written, length(CAST(body AS BLOB))")


def write(root: Path, record: str, body: str) -> None:
    with _open(root, write=True) as db:
        row = _row(db, root, record)
        _put(db, row[0] if row else record, body, time.time_ns())
    publish(root)


def delete(root: Path, record: str) -> bool:
    with _open(root, write=True) as db:
        if (row := _row(db, root, record)) is None:
            return False
        db.execute("DELETE FROM pages WHERE record=?", row)
        db.execute("INSERT OR IGNORE INTO meta VALUES (?, '')", (WAITING + row[0],))
    publish(root)
    return True


def _put(db, record: str, body: str, written: int) -> None:
    # Two writes never share a time, even if the clock is set back: what is built from pages compares it.
    db.execute("INSERT INTO pages VALUES (?, ?, ?) ON CONFLICT(record) DO UPDATE SET body=excluded.body, "
               "written=max(excluded.written, pages.written + 1)", (record, body, written))
    db.execute("INSERT OR IGNORE INTO meta VALUES (?, '')", (WAITING + record,))
    db.execute("DELETE FROM meta WHERE key=?", (DELETED + record,))


def mark_deleted(root: Path, record: str, mark: str) -> None:
    with _open(root, write=True) as db:
        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (DELETED + record, mark))


def deleted(root: Path) -> dict[str, str]:
    if not any(stored(root, category) for category in CATEGORIES):
        return {}
    with _open(root) as db:
        rows = db.execute("SELECT key, value FROM meta WHERE key GLOB ?", (DELETED + "*",)).fetchall()
    return {key.removeprefix(DELETED): mark for key, mark in rows}


# ---- the Markdown files -----------------------------------------------------------------------------------

def publish(root: Path) -> None:
    """Bring the files that wait up to date. The page is already saved, so a file that cannot be written is only
    reported, and the next write or command tries it again."""
    with _open(root) as db:
        if not db.execute("SELECT 1 FROM meta WHERE key GLOB ? LIMIT 1", (WAITING + "*",)).fetchone():
            return
    failed = []
    # Writers take turns here, so an older text never lands on a newer one.
    with _open(root, write=True) as db:
        for key, in db.execute("SELECT key FROM meta WHERE key GLOB ?", (WAITING + "*",)).fetchall():
            record = key.removeprefix(WAITING)
            row = db.execute("SELECT body FROM pages WHERE record=?", (record,)).fetchone()
            try:
                _write_file(safe_path(root, record), row[0] if row else None)
            except (OSError, RemError) as error:
                failed.append(f"{record} ({getattr(error, 'strerror', None) or error})")
            else:
                db.execute("DELETE FROM meta WHERE key=?", (key,))
    if failed:
        logging.getLogger(__name__).warning(
            "Saved, but %d Markdown file(s) could not be brought up to date: %s", len(failed), ", ".join(failed[:5]))


def _write_file(file: Path, body: str | None) -> None:
    if os.name == "nt" and file.exists():
        file.chmod(0o600)  # Windows neither replaces nor removes a read-only file
    if body is None:
        file.unlink(missing_ok=True)
        _changed(file)
    else:
        atomic_write(file, body, newline="", mode=0o400)


# ---- taking files in --------------------------------------------------------------------------------------

def bring_in(root: Path) -> None:
    """Move each category's files in the first time, and settle the folder afterwards. Call it with the notebook's lock."""
    root = Path(root).resolve()
    _MOVED.difference_update({(root, category) for category in CATEGORIES})  # the file may have been put back since
    for category in CATEGORIES:
        first = not stored(root, category)
        if first and not (root / category).is_dir():
            continue
        known = set() if first else set(records(root, category))
        # Names only: this runs under every lock, and thousands of pages are nearly always as they were left.
        there = {f"{within}/{name}" for folder, _, names in os.walk(root / category)
                 for within in [Path(folder).relative_to(root).as_posix()] for name in names if name.endswith(".md")}
        gone = [record for record in known - there if not (root / record).is_file()]
        files = dict(Notebook(root).files(category, only=[root / record for record in there - known]))
        if first or gone or files:
            _take(root, category, files, gone)
            for record in files:
                (root / record).chmod(0o400)
    if any(stored(root, category) for category in CATEGORIES):
        publish(root)


def _take(root: Path, category: str, files: dict[str, str], gone: list[str]) -> None:
    with notebook_db.moving(root, what="a page") as db:
        db.execute(SCHEMA)
        for record, text in files.items():
            if db.execute("SELECT 1 FROM meta WHERE key=?", (WAITING + record,)).fetchone():
                continue  # deleted, and its file is still to go
            if _row(db, root, record):
                continue  # the same page spelled another way, on a disk that does not tell them apart
            file = root / record
            db.execute("INSERT INTO pages VALUES (?, ?, ?)", (record, text, file.stat().st_mtime_ns))
            db.execute("DELETE FROM meta WHERE key=?", (DELETED + record,))
            if db.execute("SELECT body FROM pages WHERE record=?", (record,)).fetchone()[0].encode("utf-8") != file.read_bytes():
                raise RemError(f"{record} was not moved: its copy differs from the file. Nothing was changed.")
        db.executemany("INSERT OR IGNORE INTO meta VALUES (?, '')", [(WAITING + record,) for record in gone])
        db.execute("INSERT OR IGNORE INTO meta VALUES (?, '')", (_moved_key(category),))

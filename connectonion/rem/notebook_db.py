"""`notebook.db`: the one authoritative file each part of the notebook moves into (#3662).

Each part owns its tables and creates them when it moves: Tasks in task_db.py, saved mail in mail_store.py, pages in
page_store.py, project updates in project_log.py.
"""

from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import stat
import threading

from .files import RemError

NAME = "notebook.db"
APPLICATION_ID = int.from_bytes(b"core", "big")
VERSION = 1
# Shared by every part; keys carry the part's name in front.
META = "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
# An import holds one write transaction; a second process waits for it rather than failing.
WAIT_SECONDS = 120
_CREATING = threading.Lock()


def path(root: Path) -> Path:
    return Path(root) / NAME


def create(root: Path) -> None:
    """An empty owner-only file, when there is none. Never open the file outside SQLite once it is there: closing any
    descriptor of it drops every lock this process holds on it, and another thread may be halfway through a write."""
    with _CREATING:
        try:
            os.close(os.open(path(root), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        except FileExistsError:
            pass


def _connect(file: Path, *, write: bool = False):
    # A journal beside the file means a write is under way, or one was cut off and has to be rolled back;
    # a read-only connection cannot do that.
    mode = "rw" if write or file.with_name(file.name + "-journal").exists() else "ro"
    return closing(sqlite3.connect(f"{file.absolute().as_uri()}?mode={mode}", uri=True, timeout=WAIT_SECONDS))


def holds(root: Path, table: str) -> bool:
    """Whether a part has moved. A file this code did not make counts as moved: opening it says what is wrong,
    and falling back to the old files would hide that."""
    file = path(root)
    # Looked at once: another process may be making the file right now.
    kind = file.lstat().st_mode if os.path.lexists(file) else None
    if kind is None or not stat.S_ISREG(kind):
        return kind is not None
    try:
        with _connect(file) as db:
            tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.OperationalError as error:  # busy or out of reach just now: that says nothing about what is in it
        raise RemError(f"{NAME} could not be opened ({error}).") from error
    except sqlite3.DatabaseError:
        return True
    return table in tables or bool(tables) and "meta" not in tables


def has_table(db, name: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _check(db) -> None:
    if (db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != VERSION):
        raise RemError(f"{NAME} has an unsupported schema. Keep the database and check the installed version.")


@contextmanager
def _named(what: str):
    try:
        yield
    except sqlite3.DatabaseError as error:
        raise RemError(f"{NAME} could not safely read or save {what} ({type(error).__name__}).") from error


@contextmanager
def opened(root: Path, *, write: bool = False, what: str):
    """One transaction on the file that is there. `what` names the part in an error."""
    file = path(root)
    if file.is_symlink() or not file.is_file():
        raise RemError(f"Expected a regular {NAME}.")
    with _named(what), _connect(file, write=write) as db, db:
        _check(db)
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


@contextmanager
def moving(root: Path, *, what: str):
    """One write transaction for a part that is moving in; the file is made when it is the first."""
    from . import task_db
    task_db.active(root)  # a lost task database stops here instead of being replaced by a new, empty one
    file = path(root)
    if file.is_symlink():
        raise RemError(f"Expected a regular {NAME}.")
    create(root)
    with _named(what), closing(sqlite3.connect(file, timeout=WAIT_SECONDS, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={VERSION}")
            _check(db)
            db.execute(META)
            yield db
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

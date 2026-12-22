"""`notebook.db`: the one authoritative file each part of the notebook moves into (#3662).

Each part owns its tables and creates them when it moves: Tasks in task_db.py, saved mail in mail_store.py.
"""

from contextlib import closing
from pathlib import Path
import sqlite3

NAME = "notebook.db"
APPLICATION_ID = int.from_bytes(b"core", "big")
VERSION = 1
# Shared by every part; keys carry the part's name in front.
META = "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"


def path(root: Path) -> Path:
    return Path(root) / NAME


def holds(root: Path, table: str) -> bool:
    """Whether a part has moved. A file this code did not make counts as moved: opening it says what is wrong,
    and falling back to the old files would hide that."""
    file = path(root)
    if not file.is_file() or file.is_symlink():
        return file.exists() or file.is_symlink()
    try:
        with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db:
            tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError:
        return True
    return table in tables or bool(tables) and "meta" not in tables

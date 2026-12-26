"""
Purpose: One-time invites that name the level they grant, for one person each (#3559)
LLM-Note:
  Dependencies: imports from [hashlib, os, secrets, sqlite3, time] | imported by [trust_agent.py (redeem), ws_admin.py (any_open), cli/commands/invite_commands.py] | tested by [tests/unit/test_invites.py]
  Data flow: mint(co_dir, level, name, days) → the code, shown once | redeem(co_dir, code) → that invite, and it is spent | waiting(co_dir) → those nobody used yet | remove(co_dir, id)
  State/Effects: <co_dir>/invites.db (0600), one row per invite, holding the code's sha256 and never the code. A spent or expired row is deleted
  Integration: exposes LEVELS, mint, redeem, waiting, remove, any_open | CO_INVITE_CODE, the code everyone may share, is not kept here and always makes a contact

No invite makes an admin: an admin decides who else is trusted, so that stays `co trust admin add`.
"""

import hashlib
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

FILE = "invites.db"
LEVELS = ("contact", "whitelist")
DAY = 24 * 60 * 60


@contextmanager
def _open(co_dir):
    path = Path(co_dir) / FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("create table if not exists invite (id integer primary key, code text unique not null, "
                   "level text not null, name text not null, until real not null)")
        db.execute("delete from invite where until < ?", (time.time(),))
        yield db


def _digest(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def mint(co_dir, level: str, name: str, days: float) -> str:
    """A new code for one person. It is not kept, so this is the only time it can be shown."""
    from ...cli.commands.project_cmd_lib import mint_invite_code
    if level not in LEVELS:
        raise ValueError(f"an invite grants {' or '.join(LEVELS)}, not {level!r}")
    code = mint_invite_code()
    with _open(co_dir) as db:
        db.execute("insert into invite (code, level, name, until) values (?, ?, ?, ?)",
                   (_digest(code), level, name, time.time() + days * DAY))
    return code


def redeem(co_dir, code) -> dict | None:
    """The invite this code is for, once: two people who send it at the same moment don't both get in."""
    if not isinstance(code, str) or not code.strip() or not (Path(co_dir) / FILE).is_file():
        return None
    with _open(co_dir) as db:
        row = db.execute("delete from invite where code = ? returning level, name", (_digest(code),)).fetchall()
    return dict(row[0]) if row else None


def waiting(co_dir) -> list[dict]:
    if not (Path(co_dir) / FILE).is_file():
        return []
    with _open(co_dir) as db:
        return [dict(row) for row in db.execute("select id, level, name, until from invite order by id")]


def any_open(co_dir) -> bool:
    return isinstance(co_dir, (str, os.PathLike)) and bool(waiting(co_dir))


def remove(co_dir, invite_id: int) -> None:
    with _open(co_dir) as db:
        db.execute("delete from invite where id = ?", (invite_id,))

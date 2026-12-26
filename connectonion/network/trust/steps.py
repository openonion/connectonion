"""
Purpose: Steps one yes covered: each may run once, in the session that asked, for an hour (#3853)
LLM-Note:
  Dependencies: imports from [os, sqlite3, time] | imported by [useful_tools/ask_user.py (allow, use), cli/commands/trust_commands.py (waiting, stop)] | tested by [tests/unit/test_steps_used_up.py]
  Data flow: allow(co_dir, session, commands) after a yes → use(co_dir, session, command) before a call would be asked about → that step, spent, or None
  State/Effects: <co_dir>/steps.db (0600), one row per step that has not run. A step is deleted before it runs, so a crash or a second caller never runs it twice
  Integration: exposes HOUR, allow, use, waiting, stop | the record of what was asked and what ran is approvals.jsonl, not this
"""

import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

FILE = "steps.db"
HOUR = 60 * 60


@contextmanager
def _open(co_dir):
    path = Path(co_dir) / FILE
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("create table if not exists step (id integer primary key, session text not null, "
                   "command text not null, place text not null, until real not null)")
        db.execute("delete from step where until < ?", (time.time(),))
        yield db


def allow(co_dir, session: str, commands: list[str]) -> float:
    """Each of these may run once in this session, and nothing an earlier yes there covered. Returns when that ends."""
    until = time.time() + HOUR
    with _open(co_dir) as db:
        db.execute("delete from step where session = ?", (session,))
        db.executemany("insert into step (session, command, place, until) values (?, ?, ?, ?)", [
            (session, command, f"step {n} of {len(commands)}", until) for n, command in enumerate(commands, 1)])
    return until


def use(co_dir, session: str, command: str) -> str | None:
    """'step 2 of 3' when a yes covered exactly this command here, and it is spent now. None otherwise."""
    if not session or not (Path(co_dir) / FILE).is_file():
        return None
    with _open(co_dir) as db:
        row = db.execute("delete from step where id = (select min(id) from step where session = ? and command = ?) "
                         "returning place", (session, command)).fetchall()
    return row[0]["place"] if row else None


def waiting(co_dir) -> list[dict]:
    if not (Path(co_dir) / FILE).is_file():
        return []
    with _open(co_dir) as db:
        return [dict(row) for row in db.execute("select id, session, command, place, until from step order by id")]


def stop(co_dir) -> int:
    """Take back every step that has not run. Returns how many."""
    if not (Path(co_dir) / FILE).is_file():
        return 0
    with _open(co_dir) as db:
        return db.execute("delete from step").rowcount

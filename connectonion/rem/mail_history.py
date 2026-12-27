"""How far reading years of old mail has come, in the authoritative notebook database (#2298, #3662).

One row per stretch of a mailbox's past. `found` is NULL while the stretch is unread, and holds what its listing
returned once it is read, so a run cut off by a dropped connection goes on where it stopped. The rows are
dropped when a first run has read everything: a later `--all-history` reads the mailbox afresh.
"""

from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path

from . import mail_store
from .notebook_db import holds

TABLE = "mail_history"
SCHEMA = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    provider TEXT NOT NULL,
    since TEXT NOT NULL,
    until TEXT NOT NULL,
    tries INTEGER NOT NULL,
    found TEXT CHECK(found IS NULL OR json_valid(found)),
    PRIMARY KEY (provider, since)
)"""


class MailHistory:
    """Times are UTC and stored as ISO text, which sorts the way time does."""

    def __init__(self, root: Path):
        self.root = Path(root)

    @contextmanager
    def _write(self):
        with mail_store._open(self.root, write=True) as db:
            db.execute(SCHEMA)
            yield db

    def _rows(self, query: str, *values) -> list:
        # Asking creates nothing: most notebooks never read a mailbox's whole past.
        if not holds(self.root, TABLE):
            return []
        with mail_store._open(self.root) as db:
            return db.execute(query, values).fetchall()

    def begin(self, provider: str, start: datetime, end: datetime) -> None:
        """Everything up to `end` that no earlier run has listed or left waiting is now waiting."""
        with self._write() as db:
            last = db.execute(f"SELECT max(until) FROM {TABLE} WHERE provider=?", (provider,)).fetchone()[0]
            if (last or start.isoformat()) < end.isoformat():
                db.execute(f"INSERT INTO {TABLE} VALUES (?, ?, ?, 0, NULL)",
                           (provider, last or start.isoformat(), end.isoformat()))

    def kept(self, provider: str):
        """(since, until, mails) for each stretch an earlier run read, newest first."""
        for since, in self._rows(f"SELECT since FROM {TABLE} WHERE provider=? AND found IS NOT NULL "
                                 "ORDER BY since DESC", provider):
            for until, found in self._rows(f"SELECT until, found FROM {TABLE} WHERE provider=? AND since=?",
                                           provider, since):
                yield datetime.fromisoformat(since), datetime.fromisoformat(until), json.loads(found)

    def unread(self, provider: str) -> list[tuple[datetime, datetime, int]]:
        """(since, until, tries), the least tried first and then the newest."""
        return [(datetime.fromisoformat(since), datetime.fromisoformat(until), tries) for since, until, tries in
                self._rows(f"SELECT since, until, tries FROM {TABLE} WHERE provider=? AND found IS NULL "
                           "ORDER BY tries, since DESC", provider)]

    def _replace(self, provider, since, until, pieces) -> None:
        """Put `pieces`, (since, until, tries, found), where the unread stretch around them was."""
        since, until = since.isoformat(), until.isoformat()
        with self._write() as db:
            around = db.execute(f"SELECT since, until, tries FROM {TABLE} WHERE provider=? AND found IS NULL "
                                "AND since<=? AND until>=?", (provider, since, until)).fetchone()
            if around is None:
                return  # another run read it meanwhile
            db.execute(f"DELETE FROM {TABLE} WHERE provider=? AND since=?", (provider, around[0]))
            rest = [(around[0], since, around[2], None), (until, around[1], around[2], None)]
            db.executemany(f"INSERT INTO {TABLE} VALUES (?, ?, ?, ?, ?)", [
                (provider, *piece) for piece in [*rest, *pieces(around[2])] if piece[0] < piece[1]])

    def tried(self, provider: str, since: datetime, until: datetime) -> None:
        """Before asking: a stretch that never answers goes behind the others, even if it ends the process."""
        self._replace(provider, since, until,
                      lambda tries: [(since.isoformat(), until.isoformat(), tries + 1, None)])

    def read(self, provider: str, since: datetime, until: datetime, mails: list, failed=()) -> None:
        """This stretch was listed, except for the parts in `failed`, which stay unread."""
        def pieces(tries):
            made, cursor, found = [], since, json.dumps(mails, ensure_ascii=False, default=str)
            for start, end in sorted(failed):
                if cursor < start:
                    made.append((cursor.isoformat(), start.isoformat(), tries, found))
                    found = "[]"  # the mails go with the first part that was read
                made.append((start.isoformat(), end.isoformat(), tries + 1, None))
                cursor = end
            return [*made, (cursor.isoformat(), until.isoformat(), tries, found)]
        self._replace(provider, since, until, pieces)

    def finish(self) -> None:
        """Every mailbox was read to the end: nothing is left to go on from."""
        if self._rows(f"SELECT 1 FROM {TABLE} LIMIT 1") and not self._rows(
                f"SELECT 1 FROM {TABLE} WHERE found IS NULL LIMIT 1"):
            with self._write() as db:
                db.execute(f"DELETE FROM {TABLE}")


def left_in_words(root: Path, provider: str) -> str:
    """"1970-01-01 to 2014-03-02": the unread span, or '' when nothing waits."""
    waiting = MailHistory(root).unread(provider)
    if not waiting:
        return ""
    first, last = min(row[0] for row in waiting), max(row[1] for row in waiting)
    parts = "" if len(waiting) == 1 else f", in {len(waiting)} parts"
    return f"{first.date().isoformat()} to {last.date().isoformat()}{parts}"

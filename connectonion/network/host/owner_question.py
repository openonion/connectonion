"""
Purpose: A question from a co command to the owner's phone, for a process that is not the Host
LLM-Note:
  Dependencies: imports from [hashlib, json, sqlite3, time, uuid, address, phones (describe, verify, load, wake_all), push.wake] | imported by [vault/ask.py, network/host/phones.py] | tested by [tests/unit/test_owner_question.py]
  Data flow: ask() writes one row in <co_dir>/owner_questions.db and wakes the phones → the running Host lists it with its own open questions (phones.py) → the phone's signed answer is saved in the row → ask() checks the signature itself, deletes the row and returns YES or NO
  State/Effects: <co_dir>/owner_questions.db (0600). A row lives OPEN_FOR seconds and is spent by the first process that takes its answer
  Integration: the phone sees the same body as for a tool approval, so it needs nothing new

Only a phone answers. There is no question on this computer to fall back to: an agent that runs commands here
could answer that one itself. A question stays open after the command that asked has given up, so the owner can
answer minutes later and the same command, run again, finds the answer.
"""

import hashlib
import json
import logging
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path

FILE = "owner_questions.db"
SESSION = "co"      # what the phone is told as the session: there is no chat behind it
OPEN_FOR = 600      # seconds
LOOK = 0.5

logger = logging.getLogger(__name__)

YES, NO = "yes", "no"
NO_ANSWER = "no answer"      # a phone showed it, and nobody answered yet
NOT_SHOWN = "not shown"      # no phone has fetched it: the app is closed, or no Host runs
NO_PHONE = "no phone"        # none is paired


@contextmanager
def _open(co_dir, wait: float = 10):
    path = Path(co_dir) / FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=wait)) as db, db:
        db.execute("create table if not exists question (id text primary key, same text unique, event text not null, "
                   "until real not null, shown integer not null default 0, answer text)")
        yield db


# ----------------------------------------------------------------- the command that asks

def ask(co_dir, tool: str, arguments: dict, wait: float) -> str:
    """Ask on the owner's paired phones and wait. The same question asked again is the same question."""
    from . import phones

    if not phones.load(co_dir):
        return NO_PHONE
    event, new = _put(co_dir, tool, arguments)
    if new:
        _wake(co_dir)
    deadline = time.monotonic() + wait
    while True:
        answer = _take(co_dir, event)
        if answer or time.monotonic() >= deadline:
            return answer or _why_not(co_dir, event["id"])
        time.sleep(LOOK)


def _put(co_dir, tool, arguments) -> tuple[dict, bool]:
    said = json.dumps([tool, arguments], sort_keys=True)
    same = hashlib.sha256(said.encode()).hexdigest()
    now = time.time()
    event = {"type": "approval_needed", "id": uuid.uuid4().hex, "ts": now, "tool": tool, "arguments": arguments}
    with _open(co_dir) as db:
        db.execute("delete from question where until < ?", (now,))
        new = db.execute("insert or ignore into question (id, same, event, until) values (?, ?, ?, ?)",
                         (event["id"], same, json.dumps(event), now + OPEN_FOR)).rowcount == 1
        kept = db.execute("select event from question where same = ?", (same,)).fetchone()[0]
    return json.loads(kept), new


def _take(co_dir, event: dict) -> str:
    """The answer, once: two commands waiting for one yes don't both get it."""
    with _open(co_dir) as db:
        row = db.execute("delete from question where id = ? and answer is not null and until >= ? returning answer",
                         (event["id"], time.time())).fetchall()
    return _checked(co_dir, event, json.loads(row[0][0])) if row else ""


def _checked(co_dir, event: dict, given: dict) -> str:
    """The Host checked the signature already. It is checked here too, where the yes is used."""
    from ... import address
    from . import phones

    if given["answer"] != phones.APPROVE:
        return NO
    entry, me = phones.load(co_dir).get(given["phone"]), address.load(Path(co_dir))
    body = given["body"]
    right = body == phones.describe(event, SESSION, json.loads(body)["agent"])
    if entry and me and right and phones.verify(
            entry["approval_key"],
            phones.answer_message(me["address"], given["phone"], event["id"], body, phones.APPROVE),
            given["signature"]):
        return YES
    return NO


def _why_not(co_dir, question_id: str) -> str:
    with _open(co_dir) as db:
        row = db.execute("select shown from question where id = ?", (question_id,)).fetchone()
    return NO_ANSWER if row and row[0] else NOT_SHOWN


def _wake(co_dir) -> None:
    from ... import address
    from .phones import wake_all
    from .push import wake

    me = address.load(Path(co_dir))
    if me:
        wake_all(co_dir, partial(wake, me))


# ----------------------------------------------------------------- the Host that shows it

class Asked:
    """One open row, for phones.py: it takes the place of a running session."""

    session_id = SESSION

    def __init__(self, co_dir, question_id: str):
        self.co_dir, self.id = co_dir, question_id

    def take_signed(self, given: dict) -> bool:
        """Save the phone's answer. False when it is no longer open."""
        with _open(self.co_dir) as db:
            return db.execute("update question set answer = ? where id = ? and answer is null and until >= ?",
                              (json.dumps(given), self.id, time.time())).rowcount == 1


class Questions:
    """Every row a phone may answer now, as the running Host shows them.

    The Host looks twice a second, on the loop that serves everybody. So a file that is busy or broken holds it up
    for a moment only, and doesn't hide the questions of running turns. While the file is busy, what was read last
    stands: a question that vanished for one look would close on the phone. A question that this Host took an answer
    for, or whose time is over, is left out of that too.
    """

    def __init__(self, co_dir):
        self.co_dir, self._last, self._answered = co_dir, [], set()

    def open(self) -> list[tuple]:
        """(Asked, event) for each. Reading them for a phone marks them as shown."""
        if not (Path(self.co_dir) / FILE).is_file():
            return []
        try:
            self._last = self._read()
        except sqlite3.Error as error:
            logger.exception("Could not read what co commands ask the owner")
            if not _is_busy(error):
                self._last = []
        oldest = time.time() - OPEN_FOR
        return [(Asked(self.co_dir, event["id"]), event) for event in self._last
                if event["ts"] >= oldest and event["id"] not in self._answered]

    def take_signed(self, asked: Asked, given: dict) -> bool:
        taken = asked.take_signed(given)
        self._answered.add(asked.id)
        return taken

    def _read(self) -> list[dict]:
        with _open(self.co_dir, wait=0.2) as db:
            rows = db.execute("select event, shown from question where answer is null and until >= ?",
                              (time.time(),)).fetchall()
            if any(not shown for _, shown in rows):
                db.execute("update question set shown = 1 where answer is null")
        return [json.loads(event) for event, _ in rows]


def _is_busy(error: sqlite3.Error) -> bool:
    """Another process is writing: the file is fine and will be free in a moment."""
    return getattr(error, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_BUSY

"""Opt-in Task storage in the authoritative notebook database (#3662)."""

from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import logging
import os
import re
import shlex
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from yaml import YAMLError

from . import page_store, task_records
from .files import RemError, maintenance_lock, safe_path
from .notebook_db import APPLICATION_ID, META, NAME, VERSION, holds, path

MARKER = ".tasks-sqlite"
TASKS = """CREATE TABLE tasks (
    id TEXT PRIMARY KEY, title TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('idea', 'open', 'doing', 'done', 'ignored')),
    projection TEXT NOT NULL CHECK(json_valid(projection))
)"""
SCHEMA = META + ";\n" + TASKS + """;
CREATE TABLE task_events (
    id TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES tasks(id),
    at TEXT NOT NULL, who TEXT NOT NULL, verb TEXT NOT NULL, line TEXT NOT NULL
);
CREATE INDEX task_events_by_task ON task_events(task);
CREATE TABLE task_contexts (
    task TEXT NOT NULL REFERENCES tasks(id), name TEXT NOT NULL,
    position INTEGER NOT NULL, data TEXT NOT NULL CHECK(json_valid(data)),
    PRIMARY KEY (task, name)
);
CREATE TABLE changes (
    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
    origin TEXT NOT NULL, task TEXT NOT NULL REFERENCES tasks(id),
    kind TEXT NOT NULL CHECK(kind IN ('task-event', 'task-context')),
    payload TEXT NOT NULL CHECK(json_valid(payload))
);
"""


def active(root: Path) -> bool:
    """Whether Tasks have moved. The file can be there without them: saved mail lives in it too.
    A lost database stops here, before anyone reads the old files (#4026)."""
    if holds(root, "tasks"):
        return True
    marker = Path(root) / MARKER
    # Notebooks that moved before the marker existed still have their generated copies.
    if marker.exists() or marker.is_symlink() or _has_copies(root):
        raise RemError(_how_to_restore(root))
    return False


def _has_copies(root: Path) -> bool:
    folder = Path(root) / "markdown" / "tasks"
    if folder.parent.is_symlink() or folder.is_symlink() or not folder.is_dir():
        return False
    return any(re.fullmatch(r"t-[0-9A-Z]{26}\.md", item.name) for item in folder.iterdir())


def _mark_sqlite(root: Path) -> Path:
    marker = Path(root) / MARKER
    try:
        marker.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        if marker.is_symlink() or not marker.is_file():
            raise RemError(f"Expected a regular {MARKER} file inside the notebook.") from None
    return marker


def _last_backup(root):
    """The newest backup taken of this notebook, if it is still where it was written."""
    marker = Path(root) / MARKER
    name = marker.read_text(encoding="utf-8").strip() if marker.is_file() and not marker.is_symlink() else ""
    if not name or not Path(name).is_file():
        return None
    with open(name, "rb") as file:
        head = file.read(72)
    return Path(name) if head.startswith(b"SQLite format 3") and head[68:] == b"core" else None


def _how_to_restore(root):
    root, saved = Path(root).resolve(), _last_backup(root)
    lines = [f"{NAME} is missing from {root}. REM stopped here because the old files in tasks/ are out of date "
             f"and would bring finished tasks back. Put the original {NAME} back if you have it."]
    if saved:
        copy, quote = ("copy", '"{}"'.format) if os.name == "nt" else ("cp", shlex.quote)
        day = datetime.fromtimestamp(saved.stat().st_mtime).date()
        lines.append(f"Or restore the newest backup, from {day}: {copy} {quote(str(saved))} {quote(str(path(root)))}")
    if _has_copies(root):
        lines.append("Or rebuild it from the read-only copies in markdown/tasks, which are usually the most recent: "
                     "`co rem task migrate --sqlite` shows how many tasks come back, and --write does it. "
                     "Mail REM saved since 1.9.9 and project updates are only in the original and in backups.")
    elif not saved:
        lines.append(f"With no backup, delete {MARKER} in that folder to start again from the old files.")
    return "\n".join(lines)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@contextmanager
def _open(file: Path, mode: str = "ro"):
    if file.is_symlink() or not file.is_file():
        active(file.parent)  # a lost database says how to get it back
        raise RemError(f"Expected a regular {NAME}. Run `co rem task migrate --sqlite` to check the notebook.")
    try:
        db = sqlite3.connect(f"{file.resolve().as_uri()}?mode={mode}", uri=True, timeout=10)
        with closing(db), db:
            db.execute("PRAGMA foreign_keys=ON")
            if (db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
                    or db.execute("PRAGMA user_version").fetchone()[0] != VERSION):
                raise RemError(f"{NAME} has an unsupported schema. Keep the database and check the installed version.")
            if mode == "rw":
                _mark_sqlite(file.parent)
            yield db
    except sqlite3.DatabaseError as error:
        raise RemError(f"{NAME} could not safely complete the operation ({type(error).__name__}).") from None


def _initialize(db, origin):
    db.execute("PRAGMA foreign_keys=ON")
    # The script leaves its transaction open: the tables and what is imported into them appear together.
    db.executescript(f"BEGIN IMMEDIATE; PRAGMA application_id={APPLICATION_ID}; PRAGMA user_version={VERSION};" + SCHEMA)
    db.execute("INSERT INTO meta VALUES ('origin', ?)", (origin,))


def widen(db):
    """Let a notebook made before project updates hold the states `idea` and `doing`.
    SQLite cannot change a CHECK, so the table is copied. Call it in a write transaction with foreign keys off."""
    if "'doing'" in db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='tasks'").fetchone()[0]:
        return
    db.execute(TASKS.replace("TABLE tasks", "TABLE wider_tasks", 1))
    db.execute("INSERT INTO wider_tasks SELECT id, title, status, projection FROM tasks")
    db.execute("DROP TABLE tasks")
    db.execute("ALTER TABLE wider_tasks RENAME TO tasks")
    _check(db)


def _origin(db):
    return db.execute("SELECT value FROM meta WHERE key='origin'").fetchone()[0]


def _history(db, task_id):
    lines = db.execute("SELECT line FROM task_events WHERE task=?", (task_id,))
    return sorted((task_records._parse_line(line) for line, in lines), key=task_records._order)


def _projection(task_id, history):
    state = task_records._summary(history)
    if state["asking"] is not None:
        state["asking"]["id"] = f"{task_id}#{state['asking']['q']}"
    return state


def _task(db, task_id, projection):
    blocks = db.execute("SELECT data FROM task_contexts WHERE task=? ORDER BY position", (task_id,))
    return {"id": task_id, **json.loads(projection), "context": [json.loads(data) for data, in blocks],
            "history": _history(db, task_id)}


def find(root: Path, task_id: str) -> dict | None:
    with _open(path(root)) as db:
        db.execute("BEGIN")
        row = db.execute("SELECT projection FROM tasks WHERE id=?", (task_id,)).fetchone()
        task = _task(db, task_id, row[0]) if row else None
    return task_records._with_policy_receipts(root, [task])[0] if task else None


def read(root: Path, task_id: str) -> dict:
    task = find(root, task_id)
    if task is None:
        raise RemError(f"No task {task_id}")
    return task


def listing(root: Path, *, source_prefix: str = "", project: str | None = None) -> list[dict]:
    """Load tasks and their two independent child collections in one snapshot.
    `project` keeps the tasks of one project, or of any project when it is ""."""
    with _open(path(root)) as db:
        db.execute("BEGIN")
        query, chosen = "SELECT id, projection FROM tasks", ()
        if source_prefix:
            query, chosen = query + " WHERE instr(json_extract(projection, '$.source[0]'), ?) = 1", (source_prefix,)
        elif project:
            query, chosen = query + " WHERE json_extract(projection, '$.project') = ?", (project,)
        elif project is not None:
            query += " WHERE json_extract(projection, '$.project') IS NOT NULL"
        rows = db.execute(query + " ORDER BY id", chosen)
        tasks = {key: {"id": key, **json.loads(data), "context": [], "history": []}
                 for key, data in rows}
        if not tasks:
            return []
        # A single JSON parameter avoids the SQLite variable limit for large selections.
        some = source_prefix or project is not None
        where = " WHERE task IN (SELECT value FROM json_each(?))" if some else ""
        params = (_json(list(tasks)),) if some else ()
        contexts = "SELECT task, data FROM task_contexts" + where + " ORDER BY task, position"
        for key, data in db.execute(contexts, params):
            if key not in tasks:
                raise RemError("Orphan task context in notebook.db")
            tasks[key]["context"].append(json.loads(data))
        for key, line in db.execute("SELECT task, line FROM task_events" + where, params):
            if key not in tasks:
                raise RemError("Orphan task event in notebook.db")
            tasks[key]["history"].append(task_records._parse_line(line))
        for task in tasks.values():
            task["history"].sort(key=task_records._order)
    return task_records._with_policy_receipts(root, list(tasks.values()))


def _ensure_task(db, task_id):
    db.execute("INSERT INTO tasks VALUES (?, '', 'open', '{}') ON CONFLICT(id) DO NOTHING", (task_id,))


def _record_change(db, origin, task_id, kind, payload):
    encoded = _json(payload)
    key = hashlib.sha256(_json([task_id, kind, payload]).encode("utf-8")).hexdigest()
    change = db.execute("INSERT INTO changes(id, origin, task, kind, payload) VALUES (?, ?, ?, ?, ?)"
                        " ON CONFLICT(id) DO NOTHING", (key, origin, task_id, kind, encoded))
    if not change.rowcount:
        return
    if kind == "task-event":
        event = task_records._parse_line(payload)
        db.execute("INSERT INTO task_events VALUES (?, ?, ?, ?, ?, ?)",
                   (key, task_id, event["at"], event["who"], event["verb"], event["text"]))
    else:
        db.execute("INSERT INTO task_contexts VALUES (?, ?, ?, ?)",
                   (task_id, payload["name"], change.lastrowid, encoded))


def _refresh(db, task_id):
    history = _history(db, task_id)
    if not history or history[0]["verb"] != "create":
        raise RemError(f"Task {task_id} needs a create event before further history.")
    state = _projection(task_id, history)
    db.execute("UPDATE tasks SET title=?, status=?, projection=? WHERE id=?",
               (state["title"], state["status"], _json(state), task_id))


def _save(db, origin, task):
    task_id = task["id"]
    _ensure_task(db, task_id)
    for block in task["context"]:
        _record_change(db, origin, task_id, "task-context", block)
    for event in task["history"]:
        _record_change(db, origin, task_id, "task-event", event["text"])
    _refresh(db, task_id)
    # Commit the retry marker with the task, including during the initial import.
    db.execute("INSERT OR IGNORE INTO meta VALUES ('markdown:' || ?, ?)", (task_id, task_id))


def _publish_task(root, task):
    name = task_records._path(root, task["id"]).name
    target = safe_path(Path(root), f"markdown/tasks/{name}")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    text = task_records.render(task["id"], task["history"], task["context"])
    with TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / name
        with staged.open("w", encoding="utf-8", newline="\n") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        staged.chmod(0o400)
        if os.name == "nt" and target.exists():
            target.chmod(0o600)  # Windows cannot replace a read-only destination.
        staged.replace(target)


def _publish(root):
    """Acknowledge each copy only after replacement. A crash leaves a retryable marker."""
    try:
        with _open(path(root), "rw") as db:
            # Serialize publishers so an older snapshot cannot replace a newer one.
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT key, value FROM meta WHERE key GLOB 'markdown:*'").fetchall()
            pending = 0
            for key, task_id in rows:
                row = db.execute("SELECT projection FROM tasks WHERE id=?", (task_id,)).fetchone()
                try:
                    if row is None:
                        raise RemError("Missing task for Markdown copy")
                    _publish_task(root, _task(db, task_id, row[0]))
                except (OSError, RemError, ValueError):
                    pending += 1
                else:
                    db.execute("DELETE FROM meta WHERE key=?", (key,))
    except (OSError, RemError):
        pending = None  # A committed write must never be reported as a failed task action.
    if pending != 0:
        logging.getLogger(__name__).warning(
            "Tasks committed. Markdown refresh incomplete. Retry on the same notebook with "
            "co rem --root <notebook> task migrate --sqlite --write.")
    return pending


def save_many(root: Path, tasks) -> None:
    with _open(path(root), "rw") as db:
        db.execute("BEGIN IMMEDIATE")
        origin = _origin(db)
        for task in tasks:
            _save(db, origin, task)
    _publish(root)


def _file_tasks(root):
    # Copies exist only once Tasks have moved, and they are newer than the files the move left behind.
    directory = Path(root) / ("markdown/tasks" if _has_copies(root) else "tasks")
    if directory.is_symlink():
        raise RemError("The tasks folder must be inside the notebook before it can be migrated.")
    for record in sorted(directory.glob("t-*.md")):
        if record.is_symlink():
            raise RemError(f"Task {record.name} is a symlink. Copy it into the notebook before migrating.")
        task_records._path(root, record.stem)
        try:
            task = task_records.parse(record.read_text(encoding="utf-8"))
            if task["id"] != record.stem:
                raise RemError("the task id does not match its filename")
            if not task["history"] or task["history"][0]["verb"] != "create":
                raise RemError("the task needs a create event before further history")
            if len({event["text"] for event in task["history"]}) != len(task["history"]):
                raise RemError("the task repeats a history event")
            if len({block["name"] for block in task["context"]}) != len(task["context"]):
                raise RemError("the task repeats a context name")
        except (RemError, ValueError, TypeError, AttributeError, YAMLError) as error:
            raise RemError(f"Check {record.name} before copying it to {NAME}: {error}") from None
        yield task


def _import(root):
    file = path(root)
    if file.is_file():  # saved mail got here first
        count = _import_into(root, file)
        _mark_sqlite(root)
        return count
    with TemporaryDirectory(prefix=".task-import-", dir=root) as folder:
        staged = Path(folder) / NAME
        staged.touch(mode=0o600)
        count = _import_into(root, staged)
        os.link(staged, file)
    _mark_sqlite(root)
    return count


def _import_into(root, file):
    try:
        with closing(sqlite3.connect(file)) as db, db:
            # This origin belongs to the local notebook preview. Replication will bind origins to devices.
            origin = f"notebook:{uuid4().hex}"
            _initialize(db, origin)
            for task in _file_tasks(root):
                _save(db, origin, task)
            return db.execute("SELECT count(*) FROM tasks").fetchone()[0]
    except sqlite3.DatabaseError as error:
        raise RemError(f"Task migration could not prepare {NAME} ({type(error).__name__}).") from None


def _imports(root):
    """Tasks are in no database, and importing is right: a first move, or a rebuild from the copies."""
    return not holds(root, "tasks") and (_has_copies(root) or not active(root))


def _migration_report(root):
    if not _imports(root):
        with _open(path(root)) as db:
            db.execute("SELECT 1 FROM tasks LIMIT 1")
        return {"active": True, "imported": 0, "would_import": 0}
    return {"active": False, "imported": 0, "would_import": sum(1 for _ in _file_tasks(root))}


def migrate(root: Path, *, write=False) -> dict:
    root = Path(root)
    if not write:
        return _migration_report(root)
    with maintenance_lock(root, bring_in=False):
        if not _imports(root):
            report = _migration_report(root)
            with _open(path(root), "rw") as db:
                db.execute("INSERT OR IGNORE INTO meta SELECT 'markdown:' || id, id FROM tasks")
        else:
            report = {"active": True, "imported": _import(root), "would_import": 0}
        page_store.bring_in(root)
        pending = _publish(root)
        if pending != 0:
            report["markdown_pending"] = pending
        return report


def _check(db):
    if db.execute("PRAGMA quick_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
        raise RemError(f"{NAME} failed its integrity check. Keep it and use a checked backup.")


def verify(root: Path) -> dict:
    with _open(path(root)) as db, closing(sqlite3.connect(":memory:")) as replay:
        db.execute("BEGIN")
        _check(db)
        _initialize(replay, _origin(db))
        changes = db.execute("SELECT origin, task, kind, payload FROM changes ORDER BY seq").fetchall()
        for origin, task_id, kind, payload in changes:
            _ensure_task(replay, task_id)
            _record_change(replay, origin, task_id, kind, json.loads(payload))
        for task_id, in replay.execute("SELECT id FROM tasks"):
            _refresh(replay, task_id)
        for table in ("tasks", "task_events", "task_contexts", "changes"):
            statement = f"SELECT * FROM {table} ORDER BY 1, 2"
            if db.execute(statement).fetchall() != replay.execute(statement).fetchall():
                raise RemError(f"{NAME} Task data and its changes do not agree. Keep the database for review.")
        return {"tasks": db.execute("SELECT count(*) FROM tasks").fetchone()[0], "changes": len(changes)}


def _new_path(destination: Path) -> Path:
    destination = destination.expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise RemError("The destination already exists. Choose a new path.")
    if not destination.parent.is_dir():
        raise RemError("The destination's parent folder needs to exist.")
    return destination


def export(root: Path, destination: Path) -> dict:
    destination = _new_path(destination)
    records = listing(root)
    with TemporaryDirectory(prefix=".task-export-", dir=destination.parent) as folder:
        output = Path(folder) / "export"
        task_dir = output / "tasks"
        task_dir.mkdir(parents=True, mode=0o700)
        for task in records:
            file = task_records._path(output, task["id"])
            file.touch(mode=0o600)
            with file.open("w", encoding="utf-8", newline="\n") as stream:
                stream.write(task_records.render(task["id"], task["history"], task["context"]))
        destination.mkdir(mode=0o700)
        try:
            task_dir.rename(destination / "tasks")
        except OSError:
            destination.rmdir()
            raise
    return {"tasks": len(records), "directory": str(destination)}


def backup(root: Path, destination: Path) -> dict:
    """Copy the database, then compare the copy's tasks with its journal. A mismatch is reported and still saved."""
    destination = _new_path(destination)
    with TemporaryDirectory(prefix=".task-backup-", dir=destination.parent) as folder:
        staged = Path(folder) / NAME
        staged.touch(mode=0o600)
        with _open(path(root)) as db, closing(sqlite3.connect(staged)) as copy:
            db.backup(copy)
            _check(copy)
        report = {"backup": str(destination), "checked": True}
        try:
            verify(Path(folder))  # the copy itself: the live journal can move on meanwhile
        except RemError as error:
            report.update(checked=False, problem=str(error))
        os.link(staged, destination)
    if report["checked"]:  # only a backup that matches its journal is named for a restore
        _mark_sqlite(root).write_text(f"{destination}\n", encoding="utf-8")
    return report

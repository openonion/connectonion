"""A project is a log of updates in `notebook.db`; where it stands now is worked out from the log.

`project_updates` is the record and only grows. `projects` holds the current state, folded from the log again after
every update, so it can always be rebuilt. An update's tasks are REM's own tasks (task_records.py) and are saved in the
same transaction. Its new decisions and principles are pages, which are still files, so they are written last, before
the transaction commits.

The schema of an update is in project_form.py; what `co project show` prints is worked out in project_state.py.
"""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import difflib
import hashlib
import json
from pathlib import Path
import re

from . import notebook_db, project_form, task_db, task_records
from .files import KEY_SHAPES, MAINTENANCE_BUSY, Notebook, RemError, maintenance_lock, record_path_error
from .service import now
from .tags import PRIVACY_LABELS, PRIVATE, privacy_marks, tag_rows, with_tags, without_tags

SCHEMA_VERSION = 1
UPDATES = """CREATE TABLE IF NOT EXISTS project_updates (
    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, project TEXT NOT NULL,
    at TEXT NOT NULL, who TEXT NOT NULL, schema_version INTEGER NOT NULL,
    body TEXT NOT NULL CHECK(json_valid(body)), created TEXT NOT NULL CHECK(json_valid(created))
)"""
PROJECTS = """CREATE TABLE IF NOT EXISTS projects (
    record TEXT PRIMARY KEY, status TEXT NOT NULL, state TEXT NOT NULL CHECK(json_valid(state))
)"""
WHAT = "a project"
LINKS = ("decisions", "principles")
AT = "%Y-%m-%dT%H:%M:%SZ"
# A clock can be a little off. An hour ahead is local time written as UTC, and it would win over every later update.
AHEAD = timedelta(minutes=5)
# How long an update with new pages waits for the night's own writing before it says so.
WAIT_SECONDS = 60


# ----------------------------------------------------------------- the log and the state

def fold(rows) -> dict:
    """The state after these (body, who) rows, oldest first: new values replace old ones, and lists grow."""
    state = {"status": "active", "readings": [], "decisions": [], "principles": []}
    for body, who in rows:
        for key, value in body.get("set", {}).items():
            state[key] = value
        state["readings"] += [{**reading, "who": who} for reading in body.get("readings", [])]
        for kind in LINKS:
            pages = [entry.get("page") or page_of(kind, entry["title"]) for entry in body.get(kind, [])]
            state[kind] += [page for page in dict.fromkeys(pages) if page not in state[kind]]
    return {key: value for key, value in state.items() if value is not None}


def _log(db, record: str) -> list[tuple]:
    rows = db.execute("SELECT body, who FROM project_updates WHERE project=? ORDER BY at, seq", (record,))
    return [(json.loads(body), who) for body, who in rows]


def _refresh(db, record: str) -> dict:
    state = fold(_log(db, record))
    db.execute("INSERT INTO projects VALUES (?, ?, ?) ON CONFLICT(record) DO UPDATE SET "
               "status=excluded.status, state=excluded.state", (record, state["status"], task_db._json(state)))
    return state


def states(root: Path) -> dict[str, dict]:
    """{projects/<name>.md: its state} for every project that has updates."""
    if not notebook_db.holds(root, "projects"):
        return {}
    with notebook_db.opened(root, what=WHAT) as db:
        return {record: json.loads(state) for record, state in db.execute("SELECT record, state FROM projects ORDER BY record")}


def updates(root: Path, record: str = "") -> list[dict]:
    """The log of one project, or of all of them, oldest first."""
    if not notebook_db.holds(root, "project_updates"):
        return []
    with notebook_db.opened(root, what=WHAT) as db:
        where, chosen = (" WHERE project=?", (record,)) if record else ("", ())
        return [json.loads(body) for body, in
                db.execute(f"SELECT body FROM project_updates{where} ORDER BY at, seq", chosen)]


def tasks(root: Path, record: str = "") -> list[dict]:
    """The tasks of one project, or of all of them."""
    return task_db.listing(root, project=record) if notebook_db.holds(root, "projects") else []


# ----------------------------------------------------------------- saving one update

def put(root: Path, update) -> dict:
    """Save one update, all of it or none of it. Returns {project, created, new}; sent again, it changes nothing."""
    update = project_form.check(update)
    _refuse_early(update)
    try:
        return _put(root, update)
    except RemError as error:
        if str(error) != MAINTENANCE_BUSY:
            raise
        raise RemError("Nothing was saved. REM is writing its own pages right now. Send the same update again in a few "
                       "minutes.") from None


def _put(root: Path, update: dict) -> dict:
    _tasks_in_sqlite(root)
    new_pages = any("page" not in entry for kind in LINKS for entry in update.get(kind, []))
    # Only pages need the notebook's lock, which the night can hold for minutes. The rest is one transaction, and
    # every other writer of tasks only adds rows.
    with maintenance_lock(root, wait=WAIT_SECONDS) if new_pages else nullcontext():
        saved = _save(root, update)
    if saved["new"] and update.get("tasks"):
        task_db._publish(root)
    return saved


def _refuse_early(update: dict) -> None:
    if wrong := record_path_error(update["project"]):
        raise RemError(f"Nothing was saved. project: {wrong}.")
    if KEY_SHAPES.search(json.dumps(update, ensure_ascii=False)):
        raise RemError("Nothing was saved. The update holds something shaped like a key or token. Leave it out.")
    moment, current = datetime.strptime(update["at"], AT).replace(tzinfo=timezone.utc), now()
    if moment > current + AHEAD:
        raise RemError(f"Nothing was saved. at: {update['at']} has not happened yet. It is {current.strftime(AT)} in UTC.")


def _tasks_in_sqlite(root: Path) -> None:
    """A project's tasks have to be in notebook.db. With no task files there is nothing to move, so it starts there;
    a notebook that has them moves them only when asked (#3662)."""
    if not Path(root).is_dir():
        raise RemError(f"Nothing was saved. There is no REM notebook at {root}. Run `co rem init` first.")
    if task_db.active(root):
        return
    waiting = task_db.migrate(root)["would_import"]
    if waiting:
        raise RemError(f"Nothing was saved. Projects need REM's tasks in notebook.db, and {waiting} "
                       f"{'is' if waiting == 1 else 'are'} still in files. Copy them with "
                       "`co rem task migrate --sqlite --write`, which leaves the files as they are. Then send this again.")
    task_db.migrate(root, write=True)


def _save(root: Path, update: dict) -> dict:
    encoded = json.dumps(update, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    key = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    with notebook_db.moving(root, what=WHAT) as db:
        db.execute(UPDATES)
        db.execute(PROJECTS)
        task_db.widen(db)
        if row := db.execute("SELECT project, created FROM project_updates WHERE id=?", (key,)).fetchone():
            return {"project": row[0], "created": json.loads(row[1]), "new": False}
        update = {**update, "project": _project(db, root, update)}
        book = Notebook(root)
        pages = _pages(book, update)
        created = [*_save_tasks(db, root, update), *({"page": page} for page in pages if not book.exists(page))]
        db.execute("INSERT INTO project_updates(id, project, at, who, schema_version, body, created) VALUES (?,?,?,?,?,?,?)",
                   (key, update["project"], update["at"], update["who"], SCHEMA_VERSION, task_db._json(update),
                    task_db._json(created)))
        _refuse_done_with_open_tasks(db, update["project"], _refresh(db, update["project"]))
        for page, text in pages.items():
            book.write(page, text)
    return {"project": update["project"], "created": created, "new": True}


def _project(db, root: Path, update: dict) -> str:
    """The project this update is for. A name REM has no updates for starts one, and needs a name and a goal."""
    record, sent = update["project"], update.get("set", {})
    known = [name for name, in db.execute("SELECT record FROM projects")]
    for name in known:
        if name.casefold() == record.casefold():
            return name
    if sent.get("name") and "goal" in sent:
        return record
    pages = Notebook(root).list("projects")
    if record in pages:
        raise RemError(f"Nothing was saved. {record} has a page, but no updates yet. Read `co rem show {record}`, then send "
                       "its first update with set.name and set.goal. The goal can be \"unknown\".")
    similar = _similar(record, [*known, *pages])
    raise RemError(f"Nothing was saved. {record} is a new project, so its first update needs set.name and set.goal. The goal "
                   "can be \"unknown\"." + (f" Did you mean {' or '.join(similar)}?" if similar else ""))


def _similar(record: str, others: list[str]) -> list[str]:
    stems = {Path(name).stem.casefold(): name for name in others}
    stem = Path(record).stem.casefold()
    inside = [name for other, name in stems.items() if stem in other or other in stem]
    return list(dict.fromkeys([*inside, *(stems[near] for near in difflib.get_close_matches(stem, stems, 3))]))[:3]


def _refuse_done_with_open_tasks(db, record: str, state: dict) -> None:
    if state["status"] != "done":
        return
    left = db.execute("SELECT id, title FROM tasks WHERE status IN ('open', 'doing') AND "
                      "json_extract(projection, '$.project')=? ORDER BY id", (record,)).fetchall()
    if left:
        shown = "; ".join(f'{key} "{title}"' for key, title in left[:5])
        raise RemError(f"Nothing was saved. {record} can't be done while a task is open: {shown}. "
                       "Close each one, or send status active for the project.")


# ----------------------------------------------------------------- its tasks

def _save_tasks(db, root: Path, update: dict) -> list[dict]:
    """Save each task the update adds or changes; returns the added ones."""
    created, origin = [], task_db._origin(db)
    for sent in update.get("tasks", []):
        task = _found(db, sent["id"], update["project"]) if "id" in sent else {
            "id": task_records._new_id(), "context": [], "history": []}
        if not task["history"]:
            created.append({"id": task["id"], "title": sent["title"]})
        _change(root, task, sent, update)
        task_db._save(db, origin, task)
    return created


def _found(db, task_id: str, record: str) -> dict:
    row = db.execute("SELECT projection FROM tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise RemError(f"Nothing was saved. There is no task {task_id}. Leave out the id to add a new task.")
    task = task_db._task(db, task_id, row[0])
    if task.get("project", record) != record:
        raise RemError(f"Nothing was saved. {task_id} belongs to {task['project']}. Send it in an update for that project.")
    return task


def _change(root: Path, task: dict, sent: dict, update: dict) -> None:
    """Add what was sent to the task's history, as one line and one context block."""
    at, status = _moment(task, update["at"]), sent.get("status")
    keys = {"project": update["project"], **{key: sent[key] for key in ("title", "about", "source") if key in sent},
            **{key: sent[key] or "" for key in ("owner", "due", "blocked") if key in sent}}
    if update.get("level"):
        keys["level"] = update["level"]
    if task["history"]:
        verb = {status: verb for verb, status in task_records.STATUS_VERBS.items()}.get(status, "change")
    else:
        verb = "create"
    if status and verb in ("create", "change"):
        keys["status"] = status
    task["history"].append(task_records._history_line(at, update["who"], verb, keys))
    if sent.get("context"):
        name = f"c{1 + max((int(block['name'][1:]) for block in task['context']), default=0)}"
        task["context"].append({"name": name, "at": at, "for": sent.get("owner", ""), "by": update["who"],
                                "items": [_cited(root, item) for item in sent["context"]]})
        task["history"].append(task_records._history_line(at, update["who"], "context", {"c": name}))


def _moment(task: dict, at: str) -> str:
    """When this change is filed. Never before the task was made, and never at the same second as another change:
    history keeps no order within one, so the wrong one could win."""
    taken = {line["at"] for line in task["history"]}
    at = max([at, *(line["at"] for line in task["history"] if line["verb"] == "create")])
    while at in taken:
        at = (datetime.strptime(at, AT) + timedelta(seconds=1)).strftime(AT)
    return at


def _cited(root: Path, item: dict) -> dict:
    """A page is cited at the version it has now, as every task context does."""
    page = item.get("page", "")
    if record_path_error(page) or not Notebook(root).exists(page):
        return item
    return {**item, "rev": task_records.page_rev(root, page)}


# ----------------------------------------------------------------- its decisions and principles

def page_of(kind: str, title: str) -> str:
    words = re.sub(r"[^\w]+", "-", re.sub(r"['’`]", "", title).casefold(), flags=re.UNICODE).strip("-_")
    while len(words.encode("utf-8")) > 200:
        words = words[:-1]
    if not words:
        raise RemError(f"Nothing was saved. {kind}: a title needs a word in it, not {title!r}.")
    return f"{kind}/{words}.md"


def _pages(book: Notebook, update: dict) -> dict[str, str]:
    """{page: its text} for what this update writes down for the first time or changes. A link has to lead somewhere."""
    found = {}
    linked = [entry["page"] for kind in LINKS for entry in update.get(kind, []) if "page" in entry]
    for page in dict.fromkeys([*linked, *update.get("based_on", [])]):
        if not book.exists(page):
            raise RemError(f"Nothing was saved. There is no {page}. Look for it with `co project find --in "
                           f"{page.partition('/')[0]}`.")
    for kind in LINKS:
        for entry in update.get(kind, []):
            if "page" in entry:
                continue
            page = page_of(kind, entry["title"])
            if page in found:
                raise RemError(f"Nothing was saved. This update has {page} twice.")
            found[page] = _page_text(book.read(page) if book.exists(page) else "", page, entry, update)
    return {page: text for page, text in found.items() if text}


def _marks(old: str, update: dict) -> str:
    """The privacy in the title: this update's, and what the title had before."""
    found = privacy_marks(old.partition("\n")[0]) | {update.get("level")} & set(PRIVACY_LABELS)
    return "".join(f" [{mark}]" for mark in sorted(found))


def _page_text(old: str, page: str, entry: dict, update: dict) -> str:
    """The page as this update leaves it, or "" when it says the same already."""
    day, sources = update["at"][:10], update.get("source") or [update["project"]]
    cites = " ".join(f"[{number}]" for number in range(1, len(sources) + 1))
    parts = [f"# {_line(entry['title'])}{_marks(old, update)}", f"{_line(entry['text'])} {cites}",
             f"## Why\n{_line(entry['why'])}"]
    if old:
        if says(old) == _line(entry["text"]) and f"## Why\n{_line(entry['why'])}\n" in old:
            return ""
        parts.append(_before(old, page, entry, day))
    parts.append("## Sources\n" + "\n".join(
        f"- [{number}] {_line(source)} — written by {update['who']}, {day}; originating page: `{update['project']}`."
        for number, source in enumerate(sources, 1)))
    text = "\n\n".join(parts) + "\n"
    return with_tags(text, tag_rows(old)) if tag_rows(old) else text


def _line(text: str) -> str:
    """One paragraph: sent text must not open a heading or a source of its own."""
    return " ".join(text.split())


def title_of(text: str) -> str:
    return PRIVATE.sub("", text.partition("\n")[0].removeprefix("# ")).strip()


def says(text: str) -> str:
    """What a decision or principle says, in its first paragraph, without citations."""
    for part in text.partition("\n")[2].split("\n\n"):
        part = _line(part)
        if part and not part.startswith(("#", "- Tags:", "Tags:")):
            return re.sub(r"\s*\[W?\d{1,3}\]", "", PRIVATE.sub("", part)).strip()
    return ""


def _before(old: str, page: str, entry: dict, day: str) -> str:
    """A changed decision edits its page and keeps what the page said. A principle holds for many projects, so one
    project does not reword it."""
    if page.startswith("principles/") or title_of(old).casefold() != _line(entry["title"]).casefold():
        raise RemError(f"Nothing was saved. {page} is there already. If it says the same, link it: {{\"page\": \"{page}\"}}. "
                       "If not, give yours another title.")
    body = without_tags(old).partition("\n")[2].strip()
    # Its own citations stay with their own list, one heading level down, so [1] here is never read as [1] there.
    body = re.sub(r"^(#+) ", r"##\1 ", body, flags=re.M)
    return f"## Before {day}\n{body}"

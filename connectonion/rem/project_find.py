"""`co project find`: exact text in what REM has saved about projects. No model, and nothing outside REM is opened."""

from pathlib import Path

from . import project_log, task_records
from .files import Notebook, RemError
from .project_form import _day, schema
from .project_state import _listed, command, task_view

KINDS = ("tasks", "updates", "readings", "resources", "decisions", "principles")
STATUSES = tuple(schema()["properties"]["tasks"]["items"]["properties"]["status"]["enum"])
LIMIT = 50
# What each filter can be asked of. A filter with no --in looks only there.
FILTERS = {"status": ("tasks",), "owner": ("tasks",), "since": ("tasks", "updates", "readings")}


def one_task(root: Path, task_id: str) -> dict:
    """One task with its whole history, whether or not it belongs to a project."""
    task = task_records.read(root, task_id)
    return {**({"project": task["project"]} if "project" in task else {}), **task_view(task),
            "history": [line["text"].removeprefix("- ") for line in task["history"]]}


def _rows(root: Path, kind: str, states: dict, project: str):
    """(result, the texts to look in, its day) for everything of one kind."""
    chosen = {project: states[project]} if project else states
    if kind == "tasks":
        for task in project_log.tasks(root, project) if states else []:
            view = task_view(task)
            notes = [value for item in view.get("context", []) for value in item.values()]
            row = {key: view[key] for key in ("id", "title", "status", "owner", "due", "blocked") if key in view}
            yield ({"project": task["project"], **row, "open": command(root, "project", "find", task["id"])},
                   [task["title"], task["id"], view.get("blocked", ""), *view.get("source", []), *view.get("about", []),
                    view.get("owner", ""), *notes], task["history"][-1]["at"][:10])
    elif kind == "updates":
        for update in reversed(project_log.updates(root, project)):
            row = {key: update[key] for key in ("project", "at", "who", "text", "source", "based_on") if key in update}
            yield ({**row, "open": command(root, "project", "show", update["project"])},
                   [update["text"], update["who"], *update.get("source", []), *update.get("based_on", []),
                    *(value for value in update.get("set", {}).values() if isinstance(value, str))], update["at"][:10])
    elif kind in ("readings", "resources"):
        for record, state in chosen.items():
            for entry in state["readings"] if kind == "readings" else _listed(state, "resources"):
                yield ({"project": record, **entry, "open": command(root, "project", "show", record)},
                       [str(value) for value in entry.values()], entry.get("day", ""))
    else:
        yield from _page_rows(root, kind, states, project)


def _page_rows(root: Path, kind: str, states: dict, project: str):
    """All of REM's decisions or principles, or the ones a project links to."""
    book = Notebook(root)
    for page in states[project][kind] if project else book.list(kind):
        if book.exists(page):
            text = book.read(page)
            linked = [record for record, state in states.items() if page in state[kind]]
            yield ({"page": page, "title": project_log.title_of(text), "says": project_log.says(text),
                    **({"projects": linked} if linked else {}), "open": command(root, "rem", "show", page)}, [text], "")


def _checked(words: str, project: str, kind: str, status: str, owner: str, since: str) -> None:
    if not any((words.strip(), project, kind, status, owner, since)):
        raise RemError("Name the words to look for, or a filter such as --in tasks.")
    if status and status not in STATUSES:
        raise RemError(f"--status takes {', '.join(STATUSES)}, not {status!r}.")
    if since and not _day(since):
        raise RemError(f"--since takes a day such as 2026-12-01, not {since!r}.")


def _kinds(wanted: str, filters: dict) -> list[str]:
    if wanted and wanted not in KINDS:
        raise RemError(f"--in takes {', '.join(KINDS)}, not {wanted!r}.")
    kinds = [wanted] if wanted else list(KINDS)
    for name, value in filters.items():
        if value:
            if wanted and wanted not in FILTERS[name]:
                raise RemError(f"--{name} looks only in {', '.join(FILTERS[name])}, not in {wanted}.")
            kinds = [kind for kind in kinds if kind in FILTERS[name]]
    return kinds


def find(root: Path, words: str, *, project: str = "", kind: str = "", status: str = "", owner: str = "",
         since: str = "") -> dict:
    """Everything that has these words, whatever their case, and passes the filters."""
    _checked(words, project, kind, status, owner, since)
    kinds, wanted, found = _kinds(kind, {"status": status, "owner": owner, "since": since}), words.strip().casefold(), []
    states = project_log.states(root)
    for name in kinds:
        for row, texts, day in _rows(root, name, states, project):
            if (any(wanted in text.casefold() for text in texts) and (not status or row["status"] == status)
                    and (not owner or row.get("owner") == owner) and (not since or day >= since)):
                found.append({"in": name, **row})
    more = {"more": f"{len(found) - LIMIT} more. Add words, --in, --project or --since."} if len(found) > LIMIT else {}
    return {"found": len(found), "results": found[:LIMIT], **more}

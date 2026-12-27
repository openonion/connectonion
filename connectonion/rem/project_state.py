"""Where a project stands: what `co project show` prints, and the list of what needs attention.

Everything here is worked out when it is asked for, from the log (project_log.py) and the project's tasks. Nothing is
stored and no model is called.
"""

from datetime import date, timedelta
from pathlib import Path
import re
import shlex

from . import project_log, task_records
from .files import Notebook, RemError, read_json
from .service import now

ATTENTION = 5
SOON = 7        # days before a due date
WAITED = 14     # days someone has waited
STILL = 14      # days with nothing new
QUIET = 30      # days without activity
OPEN = ("open", "doing")
RECENT_UPDATES = 5
# Older closed tasks and readings stay in the log. `show` names the command that finds them.
CLOSED_SHOWN = 10
READINGS_SHOWN = 10


def today() -> date:
    return now().astimezone().date()


def day(value) -> date | None:
    """A date that was sent, or None for "unknown" and nothing."""
    return date.fromisoformat(value) if value and value != "unknown" else None


def command(root: Path, *words: str) -> str:
    """A command to copy. The notebook is named only when it isn't the usual one."""
    usual = Path(root).resolve() == (Path.home() / ".co/rem").resolve()
    return shlex.join(["co", words[0], *([] if usual else ["--root", str(root)]), *words[1:]])


# ----------------------------------------------------------------- one project, read once

def load(root: Path, record: str, state: dict) -> dict:
    """The project's state with its tasks and its log. Every function below takes this."""
    log, tasks = project_log.updates(root, record), project_log.tasks(root, record)
    return {"project": record, "state": state, "tasks": tasks, "log": log, "issues": _issues(root, state),
            "owner": next((row["who"] for row in state.get("members", []) if row["role"] == "owner"), None)}


def _issues(root: Path, state: dict) -> list[dict]:
    """The open GitHub issues REM last read for the project's repositories. Nothing is fetched here."""
    from .project_pages import code_cache_path, code_repo_valid
    found = []
    for name in _repos(state):
        host, _, repo = name.partition("/")
        if host == "github.com" and code_repo_valid(repo):
            found += read_json(code_cache_path(root, repo), {}).get("issues", [])
    return found


def _listed(state: dict, key: str) -> list:
    return state[key] if isinstance(state.get(key), list) else []


def _repos(state: dict) -> list[str]:
    from .scan import canonical_origin
    return [canonical_origin(row["url"]) for row in _listed(state, "resources") if row.get("kind") == "repo"]


def resolve(root: Path, name: str) -> str:
    """projects/harbour-search.md, for that path, its short form or the project's name."""
    states = project_log.states(root)
    wanted = _plain(name.removeprefix("projects/").removesuffix(".md"))
    found = [record for record, state in states.items()
             if wanted in (_plain(Path(record).stem), _plain(state.get("name", "")))]
    if len(found) == 1:
        return found[0]
    if found:
        raise RemError(f"{len(found)} projects are called {name!r}: {', '.join(found)}. Use one of these.")
    record = name if name.startswith("projects/") else f"projects/{name}.md"
    if record in Notebook(root).list("projects"):
        raise RemError(f"{record} has a page, but no updates yet. Read `co rem show {record}`, then send its first update. "
                       "See `co project update --help`.")
    similar = project_log._similar(record, list(states))
    raise RemError(f"There is no project {name!r}." + (f" Did you mean {' or '.join(similar)}?" if similar else
                   " `co project show` outside a project lists the active ones."))


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def here(root: Path, folder: Path) -> list[str]:
    """The projects whose repository or local folder this folder is in."""
    from urllib.parse import urlsplit
    from urllib.request import url2pathname
    from .scan import _repo_identity, canonical_origin
    states = project_log.states(root)
    origin = canonical_origin(_repo_identity(folder).get("origin", "")).casefold() if states else ""
    inside = [folder.resolve(), *folder.resolve().parents]
    found = []
    for record, state in states.items():
        paths = [Path(url2pathname(urlsplit(row["url"]).path)) for row in _listed(state, "resources")
                 if row["url"].startswith("file:")]
        if origin and origin in map(str.casefold, _repos(state)) or any(path in inside for path in paths):
            found.append(record)
    return found


# ----------------------------------------------------------------- numbers over time

def series(state: dict) -> dict[tuple, list[dict]]:
    """{(item, metric): its readings by day}, in the order the numbers first came in."""
    found = {}
    for reading in state["readings"]:
        found.setdefault((reading.get("item", ""), reading["metric"]), []).append(reading)
    return {key: sorted(rows, key=lambda row: row["day"]) for key, rows in found.items()}


def target_of(state: dict, item: str, metric: str) -> dict | None:
    """The target for this number: one named for the item first, else one for every item."""
    fitting = [row for row in _listed(state, "targets") if row["metric"] == metric and row.get("item", item) == item]
    return next(iter(sorted(fitting, key=lambda row: "item" not in row)), None)


def _better(target: dict, one, other) -> bool:
    return one < other if target["better"] == "lower" else one > other


def _name(item: str, metric: str) -> str:
    return f"{item}, {metric}" if item else metric


def reading_lines(state: dict) -> list[str]:
    lines = []
    for (item, metric), rows in series(state).items():
        value, target = rows[-1]["value"], target_of(state, item, metric)
        line = f"{_name(item, metric)}: " + (f"{rows[-2]['value']} to {value}" if len(rows) > 1 else f"{value}")
        if target:
            line += f", target {target['value']}" + ("" if _better(target, target["value"], value) else " reached")
        lines.append(line)
    return lines


# ----------------------------------------------------------------- what needs attention

def _days(number: int) -> str:
    return f"{number} day{'' if number == 1 else 's'}"


def _timing(left: int) -> str:
    return f"{_days(-left)} late" if left < 0 else "due today" if left == 0 else f"due in {_days(left)}"


def blocked_since(task: dict) -> str:
    """The day the task was blocked, from its history: rewording the reason doesn't restart it."""
    since = ""
    for line in task["history"]:
        sent = dict(line["keys"])
        if line["verb"] in ("done", "ignore") or sent.get("blocked") == "":
            since = ""
        elif "blocked" in sent:
            since = since or line["at"][:10]
    return since


def waiting(task: dict) -> list[str]:
    """Who asked for the task or waits for it, apart from whoever does it."""
    return [who for who in task["about"] if who not in ("unknown", task.get("owner"))]


def _ask_first(who: str | None, project: dict) -> str:
    """Writing to someone reaches outside the project, so its owner decides that."""
    owner = project["owner"] if project["owner"] != "unknown" else None
    if not who or who == "unknown" or who.startswith(("bots/", "agents/")):
        return ""
    return f"Ask {who} about it." if who == owner else f"To remind {who}, ask {owner or 'the owner of the project'} first."


def _task_attention(task: dict, project: dict, on: date) -> tuple | None:
    """(rule, order, item) for the first rule this task meets, so it is listed once."""
    due, reason, since = day(task.get("due")), task.get("blocked"), task["history"][0]["at"][:10]
    left, name, item = (due - on).days if due else None, f"\"{task['title']}\"", {"task": task["id"]}
    near, waited = left is not None and left <= SOON, (on - date.fromisoformat(since)).days
    if near or reason:
        states = [f"blocked since {blocked_since(task)}"] if reason else []
        states += [_timing(left)] if near else []
        item["what"] = f"{name} is {' and '.join(states)}" + (f": {reason.rstrip('.')}." if reason else ".")
        way = "Look for another way forward." if reason else "Finish it, or send a new date with the reason."
        item["do"] = f"{way} {_ask_first(task.get('owner'), project)}".strip()
        return (1, due.isoformat(), item) if near else (2, blocked_since(task), item)
    if waiting(task) and waited > WAITED:
        who = waiting(task)[0]
        item["what"] = f"{who} has waited for {name} since {since}, {_days(waited)}."
        item["do"] = f"Move it forward, or give it a date. {_ask_first(who, project)}".strip()
        return 3, since, item
    return _missing(task, name, item)


def _missing(task: dict, name: str, item: dict) -> tuple | None:
    lacks = [key for key in ("owner", "due") if not task.get(key)]
    if not lacks:
        return None
    item["what"], item["do"] = {
        ("due",): (f"{name} has no date, so it can never show as late.", 'Send its date, or "unknown" if nobody set one.'),
        ("owner",): (f"{name} has no owner, so nobody will do it.",
                     'Send who does it, or "unknown" if you looked and found nobody.'),
    }.get(tuple(lacks), (f"{name} has no owner and no date, so nobody will do it and it can never show as late.",
                         'Send both, or "unknown" for what you looked for and didn\'t find.'))
    # Neither is accepted as it is, so a blank sent back unfilled is refused.
    blank = {"owner": "<people/NAME.md>", "due": "YYYY-MM-DD"}
    item["send"] = {"id": task["id"], **{key: blank[key] for key in lacks}}
    return 6, task["id"], item


def _number_attention(project: dict, on: date):
    """A number that moved away from its target, and a target nobody has measured lately."""
    state, started = project["state"], date.fromisoformat(project["log"][0]["at"][:10])
    measured = series(state)
    for (item, metric), rows in measured.items():
        target = target_of(state, item, metric)
        if target and len(rows) > 1 and _better(target, rows[-2]["value"], rows[-1]["value"]):
            yield 4, rows[-1]["day"], {
                "what": f"{_name(item, metric)} went from {rows[-2]['value']} to {rows[-1]['value']}, away from its target of "
                        f"{target['value']}.",
                "do": f"Find out what changed since {rows[-2]['day']}, and send what you find."}
    for target in _listed(state, "targets"):
        days = [date.fromisoformat(rows[-1]["day"]) for (item, metric), rows in measured.items()
                if target_of(state, item, metric) == target]
        last, name = max(days, default=None), _name(target.get("item", ""), target["metric"])
        if (on - (last or started)).days >= STILL:
            yield 5, (last or started).isoformat(), {
                "what": f"{name} was last measured on {last}, {_days((on - last).days)} ago." if last else
                        f"{name} has a target and was never measured.",
                "do": "Measure it and send the number in readings.",
                "send": {"readings": [{**({"item": target["item"]} if "item" in target else {}),
                                       "metric": target["metric"], "value": "NUMBER", "day": "YYYY-MM-DD"}]}}


def _project_attention(project: dict, on: date):
    state, last = project["state"], date.fromisoformat(project["log"][-1]["at"][:10])
    due = day(state.get("due"))
    if due and (due - on).days <= SOON:
        yield 1, due.isoformat(), {"what": f"The project is {_timing((due - on).days)}.",
                                   "do": "Finish the open tasks, or send a new date with the reason."}
    if (on - last).days >= STILL:
        yield 5, last.isoformat(), {"what": f"No update since {last}, {_days((on - last).days)} ago.",
                                    "do": "Check the open tasks and send where it stands. If it stopped, send status paused."}
    if not state.get("goal"):
        yield 6, "", {"what": "The project has no goal, so nobody can tell when it is done.",
                      "do": 'Send what will be true when it is done, or "unknown" if nobody said.'}


def attention(project: dict, on: date) -> list[dict]:
    """At most five things, the most pressing first, each with what to do about it. Only an active project has any."""
    if project["state"]["status"] != "active":
        return []
    rows = [row for task in project["tasks"] if task["status"] in OPEN and (row := _task_attention(task, project, on))]
    rows += [*_project_attention(project, on), *_number_attention(project, on)]
    return [item for _, _, item in sorted(rows, key=lambda row: row[:2])[:ATTENTION]]


def health(project: dict, on: date) -> str | None:
    """off_track, at_risk, quiet or on_track. A project that is over has none."""
    from .project_priority import issue_deadlines, issue_reasons
    state = project["state"]
    if state["status"] in ("done", "dropped"):
        return None
    tasks, page = [task for task in project["tasks"] if task["status"] in OPEN], {"path": project["project"]}
    dates = [found for value in [state.get("due"), *(task.get("due") for task in tasks)] if (found := day(value))]
    dates += [date.fromisoformat(row["date"]) for row in issue_deadlines(project["issues"], page)]
    nearest = (min(dates) - on).days if dates else SOON + 1
    if nearest < 0:
        return "off_track"
    long_ago = (on - timedelta(days=WAITED)).isoformat()
    if (nearest <= SOON or any(task.get("blocked") for task in tasks)
            or any(waiting(task) and task["history"][0]["at"][:10] < long_ago for task in tasks)
            or any(row["points"] == 1 for row in issue_reasons(project["issues"], page, on))):
        return "at_risk"
    last = max([project["log"][-1]["at"], *(task["history"][-1]["at"] for task in project["tasks"])])
    return "quiet" if (on - date.fromisoformat(last[:10])).days > QUIET else "on_track"


# ----------------------------------------------------------------- what the commands print

def task_view(task: dict) -> dict:
    """A task as an update would send it, with its id."""
    about, source = ([value for value in task[key] if value != "unknown"] or task[key] for key in ("about", "source"))
    context = [{key: value for key, value in item.items() if key != "rev"}
               for block in task["context"] for item in block["items"]]
    view = {"id": task["id"], "title": task["title"], "status": task["status"], "owner": task.get("owner"),
            "due": task.get("due"), "about": about, "source": source, "context": context, "blocked": task.get("blocked")}
    return {key: value for key, value in view.items() if value}


def counted(tasks: list[dict]) -> str:
    """"1 of 3 done, 1 idea": ideas and dropped tasks are not work to do."""
    work = [task for task in tasks if task["status"] in (*OPEN, "done")]
    ideas = sum(task["status"] == "idea" for task in tasks)
    line = f"{sum(task['status'] == 'done' for task in work)} of {len(work)} done"
    return line + (f", {ideas} idea{'' if ideas == 1 else 's'}" if ideas else "")


def _links(root: Path, pages: list[str]) -> list[dict]:
    book = Notebook(root)
    return [{"page": page, "says": project_log.says(book.read(page))} if book.exists(page) else {"page": page}
            for page in pages]


def _shown_tasks(tasks: list[dict]) -> list[dict]:
    closed = sorted((task for task in tasks if task["status"] in task_records.CLOSED),
                    key=lambda task: task["history"][-1]["at"])[-CLOSED_SHOWN:]
    return [task for task in tasks if task["status"] not in task_records.CLOSED or task in closed]


def _older(root: Path, project: dict, tasks: int, readings: int) -> dict:
    """What `show` left out, and the command that finds it."""
    record = project["project"]
    found = {}
    if tasks < len(project["tasks"]):
        found["tasks"] = f"{len(project['tasks']) - tasks} closed: " + command(
            root, "project", "find", "--in", "tasks", "--project", record)
    if readings < len(project["state"]["readings"]):
        found["readings"] = f"{len(project['state']['readings']) - readings}: " + command(
            root, "project", "find", "--in", "readings", "--project", record)
    return {"older": found} if found else {}


def _shared(root: Path, record: str) -> dict:
    """Who may read it, when anyone may. Members are not on this list unless it was shared with them."""
    if not (Path(root) / record).with_suffix(".policy.md").is_file():
        return {}   # and the trust system isn't loaded to say so
    from .project_share import readers
    who = readers(root, record)
    return {"shared_with": who} if who else {}


def show(root: Path, record: str) -> dict:
    """Everything needed to start work on a project, in one read."""
    states, on = project_log.states(root), today()
    state = states[record]
    project = load(root, record, state)
    tasks = _shown_tasks(project["tasks"])
    readings = [row for _, rows in sorted(series(state).items()) for row in rows[-READINGS_SHOWN:]]
    log = project["log"]
    known = {key: state[key] for key in ("goal", "why", "summary", "status", "members", "resources") if key in state}
    dates = {"started": state["started"] if day(state.get("started")) else log[0]["at"][:10],
             **{key: state[key] for key in ("due", "targets", "parent") if key in state}}
    recent = [{key: row[key] for key in ("at", "who", "text")} for row in reversed(log[-RECENT_UPDATES:])]
    return {"schema_version": project_log.SCHEMA_VERSION, "project": record, "name": state["name"],
            "health": health(project, on), "attention": attention(project, on), **known, **_shared(root, record), **dates,
            "tasks": [task_view(task) for task in tasks], "readings": readings,
            **{kind: _links(root, state[kind]) for kind in project_log.LINKS}, "recent": recent,
            **_older(root, project, len(tasks), len(readings))}


def active(root: Path, records=None) -> list[dict]:
    """Every active project, or the ones named, each with what needs attention."""
    on, found = today(), []
    for record, state in project_log.states(root).items():
        if record in records if records else state["status"] == "active":
            project = load(root, record, state)
            found.append({"project": record, "name": state["name"], "health": health(project, on),
                          "attention": attention(project, on), "open": command(root, "project", "show", record)})
    return found


def reply(root: Path, saved: dict) -> dict:
    """What `co project update` answers: where the project stands after the update, and what to do next."""
    record, on = saved["project"], today()
    project = load(root, record, project_log.states(root)[record])
    known = {} if saved["new"] else {"note": "This update was saved before. Nothing changed."}
    return {"saved": True, **known, "project": record,
            "now": {"status": project["state"]["status"], "health": health(project, on),
                    "tasks": counted(project["tasks"]), "readings": reading_lines(project["state"])},
            "attention": attention(project, on), "created": saved["created"]}

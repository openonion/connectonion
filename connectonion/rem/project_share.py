"""`co project share`: let someone read a project, and print what they may read.

Being a member gives nobody access. Access is an entry in the project's own policy file
(network/trust/access.py), and three things can settle it, in this order:

1. **Code.** Someone who is blocked, or whose `never` line names the project, is refused.
2. **The Trust Agent**, when one of the owner's written policies covers the case. It must quote the rule.
3. **The owner**, once, as a card on his To Do. His yes takes effect when he gives it.

Nothing is sent. What a reader may read is worked out from the log each time (`view`): whatever is marked sensitive,
whatever matches a `never` line, local paths, and the notebook's other pages are left out.
"""

import json
from pathlib import Path

from ..network.trust import access, flow, nodes, record
from . import policy, project_log, project_state
from .files import Notebook, RemError, maintenance_lock, record_path_error

VIA = "co project share"
READERS = ("people", "orgs", "agents", "devices")
# What a written policy can settle: nothing covers this reader yet, or the owner already opened the topic to them.
# Every other reason to stop (ask first, a red line, someone unknown) is the owner's to answer.
ASKED_OF_TRUST = ("nothing opened to ", "every topic is public or already open ")


def reader(root: Path, who: str) -> str:
    """`people/fern`, for people/fern.md. It has to be someone REM knows."""
    page = who if who.endswith(".md") else who + ".md"
    if page.count("/") != 1 or page.split("/")[0] not in READERS or record_path_error(page):
        raise RemError(f"--with takes one page of {', '.join(READERS[:-1])} or {READERS[-1]}, such as people/fern.md, "
                       f"not {who!r}.")
    if page == policy._owner(root):
        raise RemError(f"{page} is the owner of this notebook, who reads every project already.")
    node, book = page[:-3], Notebook(root)
    if not book.exists(page) and not nodes._path(root, node).is_file():
        similar = project_log._similar(page, book.list(page.split("/")[0]))
        raise RemError(f"REM has no page {page}." + (f" Did you mean {' or '.join(similar)}?" if similar else
                       f" See the names with `co rem search --in {page.split('/')[0]}`."))
    return node


def readers(root: Path, project: str) -> list[str]:
    """The pages of everyone who may read this project."""
    node = nodes.index(root)["nodes"].get(project[:-3], {})
    return [entry["topic"] + ".md" for entry in node.get("open", [])]


def share(root: Path, project: str, who: str, *, trust=None) -> dict:
    """Give `who` access if somebody or something says yes. `trust(question)` is the Trust Agent's verdict."""
    node, title = reader(root, who), project_log.states(root)[project]["name"]
    what = [{"title": title, "page": project, "tags": [project[:-3]], "level": "personal"}]
    said, rule = _settled(root, project[:-3], node, what)
    if said in ("yes", "waiting"):
        return _answer(root, project, node, said, rule)
    verdict = trust(f"May {node} read {project[:-3]}, \"{title}\"?") if rule.startswith(ASKED_OF_TRUST) and trust else None
    with maintenance_lock(root, wait=project_log.WAIT_SECONDS):
        said, now = _settled(root, project[:-3], node, what)   # someone may have answered while the Trust Agent read
        if said == "none":
            _decide(root, project[:-3], node, what, verdict if now == rule else None)
            said, now = _settled(root, project[:-3], node, what)
        if said == "yes":
            access.grant(root, project[:-3], node)
    return _answer(root, project, node, said, now)


def _settled(root: Path, project: str, node: str, what: list) -> tuple[str, str]:
    """Where it stands: ('yes' | 'waiting' | 'none', why). A no is refused here, whoever or whatever said it."""
    cls, rule, _ = flow.classify(nodes.compile(root), nodes.red_lines(root), what, [node])
    if cls == "denied":
        raise RemError(f"Not shared: {rule}. That is the owner's own rule, so don't look for another way.")
    said, row = access.standing(record.rows(root), project, node)
    if said == "no":
        raise RemError(f"Not shared: the owner said no on {row['at'][:10]}. Don't ask again unless they bring it up. If they do, "
                       f"`{_command(root, project, node)} --stop` clears that no, and sharing asks them once more.")
    return said, rule if said == "none" else row["rule"] if said == "yes" else row["at"]


def _decide(root: Path, project: str, node: str, what: list, verdict) -> None:
    """One row in the record: the Trust Agent's yes or no when a policy settled it, else the owner's question."""
    row = {"flow": access.FLOW, "what": what, "to": [node], "via": VIA, "ref": access.ref(project, node)}
    if verdict is not None and verdict.outcome != "ask":
        yes = verdict.outcome == "answered" and verdict.answer == "Yes"
        record.append(root, **row, outcome="allow" if yes else "deny", decided_by="agent", rule=verdict.basis)
        if not yes:
            raise RemError(f"Not shared: the Trust Agent said no. It goes by {verdict.basis}.")
        return
    flow.should_flow(root, what, [node], VIA, flow=access.FLOW, ref=row["ref"])


def answered(root: Path, flow_id: str) -> None:
    """The owner said yes to a waiting question. If it was one of these, write the access down now."""
    row = next(row for row in record.rows(root) if row["id"] == flow_id)
    if row["flow"] == access.FLOW:
        access.grant(root, row["what"][0]["page"][:-3], row["to"][0])


def stop(root: Path, project: str, who: str) -> dict:
    """Take the access away, or clear a no. It only narrows, so it asks nobody."""
    node, title = reader(root, who), project_log.states(root)[project]["name"]
    with maintenance_lock(root, wait=project_log.WAIT_SECONDS):
        for row in flow.pending(root):   # a question nobody has to answer any more
            if row.get("ref") == access.ref(project[:-3], node):
                flow.answer(root, row["id"], False, decided_by="rule", rule="sharing stopped")
        access.stop(root, project[:-3], node, title, VIA)
    return {"shared": False, "project": project, "with": node + ".md",
            "do": "Nothing more. What they already received stays with them."}


def _command(root: Path, project: str, node: str) -> str:
    return project_state.command(root, "project", "share", project + ".md", "--with", node + ".md")


def _answer(root: Path, project: str, node: str, said: str, why: str) -> dict:
    known = {"project": project, "with": node + ".md"}
    if said == "waiting":
        until = policy._utc(why) + flow.ASK_EXPIRES
        return {"shared": False, **known,
                "waiting": f"The owner is asked on their To Do, until {until.strftime('%Y-%m-%dT%H:%M:%SZ')}. Without an answer it is a no.",
                "do": f"Go on with other work. Their yes takes effect at once; `{_command(root, project[:-3], node)}` then "
                      "prints what to pass on."}
    seen, left_out = view(root, project, node)
    return {"shared": True, **known, "because": "the owner said yes" if why == "owner" else why, "they_see": seen,
            **({"left_out": left_out} if left_out else {}),
            "do": "Nothing was sent. Pass on only they_see, and ask before you send it, as for any message."}


# ----------------------------------------------------------------- what a reader may read

def view(root: Path, project: str, node: str) -> tuple[dict, str]:
    """(the project as this reader may see it, whether anything was left out). The second is for the owner's side only."""
    log = project_log.updates(root, project)
    last = {key: update for update in log for key in update.get("set", {})}
    hidden = {key for key, update in last.items() if _sensitive(update)}
    state = project_log.fold([(update, update["who"]) for update in log if not _sensitive(update)])
    known = nodes.index(root)["nodes"].get(node, {})
    kept = _Kept([*known.get("never", []), *nodes.red_lines(root)])
    every = project_log.tasks(root, project)
    tasks = [task for task in every if not any(dict(line["keys"]).get("level") == "sensitive" for line in task["history"])]
    facts = {key: state[key] for key in ("name", "goal", "why", "summary", "status", "started", "due")
             if key in state and key not in hidden and kept.may({key: state[key]})}
    lists = {key: kept.only(state[key]) for key in ("members", "targets")
             if key not in hidden and isinstance(state.get(key), list)}
    if "resources" not in hidden and isinstance(state.get("resources"), list):
        lists["resources"] = kept.only([_resource(row) for row in state["resources"]])
    seen = {"project": project, **facts, **lists,
            "tasks": kept.only([_task(task) for task in project_state._shown_tasks(tasks) if task["status"] != "ignored"]),
            "readings": kept.only([row for rows in project_state.series(state).values()
                                   for row in rows[-project_state.READINGS_SHOWN:]]),
            "recent": kept.only([{key: update[key] for key in ("at", "who", "text")}
                                 for update in reversed(log) if not _sensitive(update)])[:project_state.RECENT_UPDATES]}
    left_out = kept.dropped or len(tasks) < len(every) or any(map(_sensitive, log))
    return ({key: value for key, value in seen.items() if value},
            "Some of it, because it is sensitive or never to be mentioned to them. Don't say what it is." if left_out else "")


def _sensitive(update: dict) -> bool:
    return update.get("level") == "sensitive"


class _Kept:
    """Keeps what no `never` line and no red line names, and remembers whether anything went."""

    def __init__(self, terms: list):
        self.terms, self.dropped = terms, False

    def may(self, entry: dict) -> bool:
        text = json.dumps(entry, ensure_ascii=False).casefold()
        named = any(term in text for term in self.terms)
        self.dropped = self.dropped or named
        return not named

    def only(self, rows: list) -> list:
        return [row for row in rows if self.may(row)]


def _resource(row: dict) -> dict:
    """A folder on somebody's own device is named, without its path or the device."""
    if not row["url"].startswith("file:"):
        return {key: row[key] for key in ("name", "url", "kind") if key in row}
    return {**{key: row[key] for key in ("name", "kind") if key in row}, "local": True}


def _task(task: dict) -> dict:
    """What it is and where it stands. Who asked, the sources and the notes can quote other people, so they stay."""
    view = project_state.task_view(task)
    return {key: view[key] for key in ("title", "status", "owner", "due", "blocked") if key in view}

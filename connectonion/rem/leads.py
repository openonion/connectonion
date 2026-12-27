"""Which existing pages a maintenance batch most likely concerns, found without a model.

A real maintenance pass on a 1,187-page notebook spent six of its sixteen turns
running `rg` over every page to find where its material belonged, each turn
re-sending the whole context, and timed out at twenty minutes. The map already
knows what a script can know: a coding session names the directory it ran in,
which is on a project page's Paths; and a person is named in the material by a
title or alias the roster holds. Those are handed over as the place to start.
Judgement -- whether "Briar" here is that Briar -- stays with the model.
"""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .files import Notebook, read_json, split_handles, state_path, write_json
from .investigate import project_paths

MAX_LEADS = 15


def _under(path: str, roots: list[str]) -> bool:
    return any(path == root or path.startswith(root.rstrip("/") + "/") for root in roots)


def _named(name: str, text: str) -> int:
    """How often a title or alias appears as a word. Short Latin names must match
    case exactly ("One" the project, not "one" the word); Chinese names are
    usually two characters, so they get their own floor."""
    if "@" in name or len(name) < (3 if name.isascii() else 2):
        return 0
    flags = re.I if len(name) >= 4 or not name.isascii() else 0
    return len(re.findall(rf"(?<![\w@./-]){re.escape(name)}(?![\w@-])", text, flags))


def _not_leads(notebook: Notebook) -> set:
    """The owner's page and pages that may be the owner's: every session is the
    owner's own, so their name is in all of it and says nothing about where a
    batch belongs. Automated senders are not people."""
    state = read_json(state_path(notebook.root, "map.json"), {})
    skip = {(state.get("owner") or {}).get("record")}
    skip |= {row.get("record") for row in state.get("possible_own_addresses", [])}
    skip |= {row.get("record") for row in state.get("people", [])
             if row.get("classification") == "automated candidate"}
    return skip


def _wechat_handle(item):
    from .chat import WECHAT_CITATION, _one_to_one

    handle = item.get("correspondent") or ""
    if handle and _one_to_one(handle) and WECHAT_CITATION.fullmatch(item.get("source") or ""):
        return handle.casefold()
    return ""


def direct_wechat_ids(record, page, items):
    """A direct contact owns both sides of chats with its handles, regardless of speaker."""
    if not record.startswith("people/"):
        return set()
    handles = _own_ids(page, handles_only=True)
    return {item["source"] for item in items if _wechat_handle(item) in handles}


def wechat_page_material(record, page, items, originals=None):
    """A mixed digest cannot be split safely. Give each direct contact its own originals."""
    from .chat import WECHAT_CITATION, retry_material

    if not record.startswith("people/"):
        return items
    expanded = originals or retry_material(items)
    own = direct_wechat_ids(record, page, expanded)
    if not own:
        return items  # A name-only lead can still be mentioned in someone else's chat.
    scoped = [item for item in expanded if item.get("source") in own
              or not WECHAT_CITATION.fullmatch(item.get("source") or "")]
    return scoped if len(scoped) < len(expanded) else items


def held_wechat_material(notebook, record, items, *, retry=False):
    """Scope older mixed ledgers before deciding which sources a retry can clear."""
    if record.startswith("people/") and any(_wechat_handle(i) for i in items) and notebook.exists(record):
        page = notebook.read(record)
        if retry and _own_ids(page, handles_only=True):
            # A previous retry can leave only foreign DMs. They are still held,
            # not a fresh name-only lead for this person.
            own = direct_wechat_ids(record, page, items)
            return [i for i in items if not _wechat_handle(i) or i["source"] in own]
        return wechat_page_material(record, page, items)
    return items


def wechat_pages(notebook, items):
    """Resolve direct chats only when exactly one eligible page owns the handle."""
    wanted = {handle for item in items if (handle := _wechat_handle(item))}
    if not wanted:
        return []
    skip = _not_leads(notebook)
    matches = {}
    for record in notebook.list("people"):
        for handle in wanted.intersection(_own_ids(notebook.read(record), handles_only=True)):
            matches[handle] = record if handle not in matches else None
    return sorted({record for record in matches.values() if record and record not in skip})


def page_leads(notebook: Notebook, items: list[dict]) -> list[str]:
    text = "\n".join(str(item.get("text", "")) for item in items)
    skip = _not_leads(notebook)
    directories = {str(item["project"]) for item in items if item.get("project")}
    leads = []
    if directories:
        pages = {record: project_paths(notebook.read(record)) for record in notebook.list("projects")}
        for directory in directories:
            # The most specific project holding this folder, not every ancestor:
            # a page for the home directory holds every session there is.
            depth = {record: max(len(root) for root in roots if _under(directory, [root]))
                     for record, roots in pages.items() if roots and _under(directory, roots)}
            if depth:
                deepest = max(depth.values())
                leads += [(10_000, record) for record, size in depth.items() if size == deepest]
    leads += _people_named(notebook, text, skip, items)
    for record in notebook.list("projects"):
        page = notebook.read(record)
        if project_paths(page):
            # A project with folders is found by the folder a session ran in,
            # never by its name: "browser" and "connectonion" are words in nearly
            # every session, and projects/browser got a turn on 12 of 26 syncs,
            # 9 of them NO CHANGE, 5.36M tokens (2026-10-10..15).
            continue
        title = next((line[2:].strip() for line in page.splitlines() if line.startswith("# ")), "")
        hits = _named(title, text)
        if hits and all(record != lead for _, lead in leads):
            leads.append((hits, record))
    leads.sort(key=lambda lead: (-lead[0], lead[1]))
    direct = wechat_pages(notebook, items)
    ordered = list(dict.fromkeys(direct + [record for _, record in leads]))
    return _with_agendas(notebook, ordered[:MAX_LEADS])


def _own_ids(page: str, *, handles_only=False) -> set[str]:
    """The addresses, handles and phone a page lists: what only that person's own material carries."""
    ids = set()
    for line in page.splitlines()[:40]:
        label, _, value = line.strip().lstrip("-").strip().partition(":")
        if handles_only and label.casefold() != "handles":
            continue
        if label.casefold() in ("email", "emails", "handles", "phone"):
            ids |= {part.casefold() for part in split_handles(re.sub(r"\([^()]*\)", "", value)) if handles_only or len(part) > 4}
    return ids


def _people_named(notebook: Notebook, text: str, skip: set, items: list[dict]) -> list[tuple[int, str]]:
    """(hits, record) for each person page the text names by its title or an alias.

    A never-investigated page is left out when every name it was found by is also a name of an
    investigated page the text names, unless the batch carries the stub's own address, handle or
    phone: then it is the stub's own chat, about someone else who shares a first name (review of
    #3537). #3537: mail about "Mia" went to her investigated page and to a chat stub titled "Mia";
    the stub's turn copied her facts onto it and People showed her twice. Whether the stub is her
    as well is the same-person pass's question, not a maintenance turn's.
    """
    import json
    from .merge import mapped_only
    carried = json.dumps(items, ensure_ascii=False, default=str).casefold()
    found = []
    for person in notebook.people():
        if person["path"] in skip:
            continue
        names = {name for name in {person.get("title", ""), *person.get("aliases", [])} if _named(name, text)}
        if names:
            found.append((sum(_named(name, text) for name in names), person["path"], names,
                          mapped_only(notebook.read(person["path"]))))
    known = {name.casefold() for _, _, names, stub in found if not stub for name in names}
    return [(hits, record) for hits, record, names, stub in found
            if not stub or any(name.casefold() not in known for name in names)
            or any(own in carried for own in _own_ids(notebook.read(record)))]


def _with_agendas(notebook: Notebook, leads: list[str]) -> list[str]:
    """The leads, then each project lead's agenda pages after all of them.

    An agenda page keeps one dated line per item of one project. It names the
    project, never the item, so a batch about the item never names it: a moved
    due date reached the project page and left the agenda on the old date
    (2026-11-14). An agenda page belongs to a project when it shares the
    project page's file name or links to it (any link the reader follows:
    a relative Markdown link or a [[projects/name]] wikilink), whatever source
    wrote it.

    Agendas come after every page the material named, never between them: a
    batch reads only its first PAGES_PER_BATCH leads, and an agenda placed
    after its project pushed a named project out of the batch. They fill only
    the room left under MAX_LEADS, and each is added once.
    """
    from .reader_model import notebook_links
    projects = [lead for lead in leads if lead.startswith("projects/")]
    if not projects:
        return leads
    agendas = {record: notebook_links(record, notebook.read(record)) for record in notebook.list("agenda")}
    added = []
    for lead in projects:
        name = lead.removeprefix("projects/")
        added += [record for record, links in sorted(agendas.items())
                  if record not in leads and record not in added
                  and (record.removeprefix("agenda/") == name or lead in links)]
    return leads + added[:max(0, MAX_LEADS - len(leads))]


def project_writer_pages(notebook: Notebook, leads: list[str]) -> list[str]:
    """Leads that are project pages with folders: the project writer's, not the sync's.

    Two writers rewrote projects/connectonion 16 times in 5 days, and the sync's
    one-page turn shrank it each time the project writer grew it (2026-10-13/14).
    Its sessions are filed under the page by folder and written by
    `project_pages.write_page` in the daily round."""
    return [lead for lead in leads if lead.startswith("projects/") and project_paths(notebook.read(lead))]


# A page whose last one-page turn changed nothing is not given another for a
# day: projects/browser ended NO CHANGE on 9 of its 12 turns, each re-sending
# the page and the batch (2026-10-10..15).
NO_CHANGE = "no-change.json"
NO_CHANGE_HOURS = 24


def remember_no_change(root: Path, record: str, unchanged: bool) -> None:
    from .catchup import marker
    path = marker(root, NO_CHANGE)
    seen = read_json(path, {})
    if unchanged:
        seen[record] = datetime.now(timezone.utc).isoformat()
    elif seen.pop(record, None) is None:
        return
    write_json(path, seen)


def cooling(root: Path, records: list[str], *, now: datetime | None = None) -> list[str]:
    """The records whose last turn, within NO_CHANGE_HOURS, changed nothing."""
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(hours=NO_CHANGE_HOURS)).isoformat()
    from .catchup import marker
    seen = read_json(marker(root, NO_CHANGE), {})
    return [record for record in records if seen.get(record, "") > cutoff]


def named_projects(notes: str) -> list[str]:
    """The project names an extraction wrote under `## Projects` (`- **Name** — …`)."""
    section = re.search(r"(?ms)^## Projects\s*$(.*?)(?=^## |\Z)", notes)
    return list(dict.fromkeys(m.strip() for m in re.findall(r"(?m)^\s*-\s+\*\*([^*]+)\*\*", section[1])))\
        if section else []


def note_leads(notebook: Notebook, notes: str) -> tuple[list[str], list[str]]:
    """Project pages the extraction names, and the names no page answers to.

    Page leads come from the raw material, by the folder a session ran in or a
    page's title in the text. Sessions typed in the workspace root match no
    folder, and "the Wiki/REM work" names no title: ten of eleven project notes
    in one sync reached no page and the run said nothing (#1985). The notes
    name the project; match that name to a page's title or its folders' names.
    """
    pages = {}
    for record in notebook.list("projects"):
        text = notebook.read(record)
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
        keys = {title.casefold(), *(Path(p).name.casefold() for p in project_paths(text))}
        pages[record] = {k for k in keys if k}
    found, unrouted = [], []
    for name in named_projects(notes):
        matches = [record for record, keys in pages.items() if name.casefold() in keys]
        if matches:
            found += [m for m in matches if m not in found]
        else:
            unrouted.append(name)
    return found, unrouted


def nothing_new(notebook: Notebook, record: str, items: list[dict]) -> bool:
    """Whether the page has already read every message here that points at it.

    A page turn re-sends the page and the material, about 110k tokens, and two
    of three leads in a measured batch changed nothing (#1846). What points at a
    page is what made it a lead: a message typed in its folders, or one naming
    it. The page has read a message it cites, and a project page has read the
    messages `co rem projects write` wrote it from. One unread message, or none
    pointing at it, and the page gets its turn.
    """
    from .page_review import SOURCE_ID
    from .project_material import page_state, stored
    text = notebook.read(record)
    roots = project_paths(text) if record.startswith("projects/") else []
    person = next((p for p in notebook.people() if p["path"] == record), {})
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
    # A project with folders is pointed at by its folders alone, as page_leads routes it.
    names = set() if roots else {person.get("title", title), *person.get("aliases", [])}
    handles = _own_ids(text, handles_only=True) if record.startswith("people/") else set()
    pointing = {source for item in items
                if (item.get("project") and _under(str(item["project"]), roots))
                or _wechat_handle(item) in handles
                or any(_named(name, str(item.get("text", ""))) for name in names)
                for source in item.get("sources") or [item.get("source")] if source}
    read = {source.rstrip(".,;") for source in SOURCE_ID.findall(text)}
    if roots:
        through = page_state(notebook.root, record).get("written_through") or ""
        read |= {m["source"] for m in stored(notebook.root, record) if m["timestamp"] <= through}
    # A page that cites a message by its pre-hash id has read it.
    from .source import legacy_session_source
    return bool(pointing) and all(source in read or legacy_session_source(source) in read for source in pointing)

"""Tidy a notebook an older version made, by today's rules (#1999, #2008).

Maps get better and the pages an older one made stay. The owner's upgraded
notebook kept services as people (Apple ID, notify@x.com, GitHub's unsub+
reply addresses), two of the owner's own addresses queued as people, three
pairs of pages for one skill, and old pages carrying `web: not searched` and
`investigation:coverage` citations. Every map and every sync calls `tidy`
first, and a map calls it again at its end (#2018). It is idempotent and calls no model. Pages move to
`.state/archived/` (folded ones leave an alias, as `merge.merge_into` does),
and every action -- each removed line with its text -- is appended to
`.state/tidy.json`. Disposable task material, old uncited attachments and
finished-run evidence are pruned. Written pages are preserved, including
organisation pages moved out of People.
"""

from __future__ import annotations

import json
import posixpath
import re
import shutil
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .files import (WRITE_WAIT_SECONDS, Notebook, archive_path, maintenance_lock, notebook_path,
                    read_json, state_path, write_json)
from .source import SESSION_SOURCE_PATTERN, parse_session_source, session_source

LOG = "tidy.json"
WEB_LINE = re.compile(r"^\s*- web: not searched\b.*$")
COVERAGE = re.compile(r"^\s*- \[(W?\d+)\] investigation:coverage\b.*$")
# Older runners added this citation to project pages; preserve those existing notes.
RUNNER_COVERAGE = "source-collection record for this investigation"


def notebook_checks(root: Path) -> list[dict]:
    """Read-only doctor findings: broken affiliations and entities filed as people."""
    from .census import pages
    from .reader_model import organisation_links
    book, checks = Notebook(root), []
    found = pages(root)
    paths = set(book.list())
    for person in book.people():
        path = person['path']
        if found[path]['service']:
            checks.append({'check': 'non-person page', 'ok': False, 'page': True, 'detail': path,
                           'fix': f'Review {path}; move this entity out of people/ to orgs/ or notes/ and update its links.'})
        for org in organisation_links(path, book.read(path)):
            if org not in paths:
                checks.append({'check': 'organisation link', 'ok': False, 'page': True, 'detail': f'{path} → {org}',
                               'fix': f'Correct Company in {path} to an existing orgs/ page, or create {org} from cited evidence.'})
    from . import facts
    from .org_hierarchy import structure
    from .reader_model import notebook_links
    orgs = [{'path': path, 'category': 'orgs', 'text': book.read(path),
             'facts': facts.parse(book.read(path), path), 'people': []}
            for path in book.list('orgs')]
    structure(orgs)
    for org in orgs:
        for problem in org['hierarchy_issues']:
            checks.append({'check': 'organisation hierarchy', 'ok': False, 'page': True,
                           'detail': f"{org['path']}: {problem}",
                           'fix': f"Correct Parent in {org['path']} to one cited, existing org without a cycle; use a unit Kind."})
    units = {org['path'] for org in orgs if org['unit_kind']}
    for person in book.people():
        for value in facts.parse(book.read(person['path']), person['path'])['Unit']:
            for unit in notebook_links(person['path'], value['value']):
                if unit not in units:
                    checks.append({'check': 'unit link', 'ok': False, 'page': True, 'detail': f"{person['path']} → {unit}",
                                   'fix': f"Correct Unit in {person['path']} to a cited unit orgs/ page, or create {unit} from evidence."})
    return checks


def tidy(root: Path, *, lock_held: bool = False, own_addresses: bool = True) -> dict:
    """Tidy under the notebook lock; returns {action: [pages]} for what changed."""
    root = Path(root)
    if not (root / ".state").is_dir():
        return {}
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        notebook, actions = Notebook(root), []
        state = read_json(state_path(root, "map.json"), {})
        actions += _non_people(notebook, state)
        actions += _services(notebook, state)
        actions += _strangers(notebook, state)
        actions += _empty_orgs(notebook, state)
        actions += _own_addresses(notebook, state) if own_addresses else []
        actions += _skills(notebook)
        actions += _orgs(notebook, state)
        actions += _lines(notebook)
        actions += _not_typed(notebook)
        actions += _map_history(notebook)
        actions += _dead_links(notebook)
        actions += _link_people(notebook, state)
        actions += _storage(notebook)
        if not actions:
            return {}
        log = read_json(state_path(root, LOG), [])
        from .service import notebook_today
        write_json(state_path(root, LOG), log + [{"date": notebook_today(root).isoformat(), **action} for action in actions])
        summary = {}
        for action in actions:
            summary.setdefault(action["action"], []).append(action["page"])
        return {key: sorted(set(pages)) for key, pages in summary.items()}


def _non_people(notebook: Notebook, state: dict) -> list[dict]:
    """Explicit organisations and written service pages keep their text outside People."""
    from .census import written
    from .map import service_page
    actions = []
    owner = (state.get("owner") or {}).get("record")
    rows = {row.get("record"): row for row in state.get("people", []) if row.get("address")}
    automated = {row["address"].casefold() for row in state.get("automated_correspondents", []) if row.get("address")}
    for person in notebook.people():
        record = person["path"]
        text = notebook.read(record)
        org = bool(re.search(r"^## Domains\n- [A-Za-z0-9.-]+\s*$", text, re.M))
        service = written(text) and service_page(person["title"], person["emails"], rows.get(record), automated)
        if record == owner or not (org or service):
            continue
        target = ("orgs/" if org else "notes/") + Path(record).name
        if notebook.path(target).exists():
            continue  # A collision needs a merge decision, never an overwrite.
        notebook.path(target).parent.mkdir(parents=True, exist_ok=True)
        notebook.path(record).replace(notebook.path(target))
        _moved_links(notebook, record, target)
        actions.append({"action": "moved non-person page", "page": record, "into": target})
    return actions


def _moved_links(notebook: Notebook, old: str, new: str) -> None:
    for page in notebook.list():
        origin = old if page == new else page

        def relink(match):
            linked = _normal(f"{Path(origin).parent}/{match[2]}{match[3]}")
            if not notebook_path(linked) or (linked != old and page != new):
                return match[0]
            linked = new if linked == old else linked
            return f"[{match[1]}]({posixpath.relpath(linked, str(Path(page).parent))}{match[4] or ''})"

        original = notebook.read(page)
        updated = MOVED_LINK.sub(relink, original)
        if updated != original:
            notebook.write(page, updated)


def _storage(notebook: Notebook) -> list[dict]:
    """Drop disposable copies; pages and their cited originals remain authoritative."""
    from .runner import scrub_finished_tasks
    tasks = state_path(notebook.root, "tasks")
    before = {path for path in tasks.glob("*") if path.is_dir() and not path.is_symlink()}
    if tasks.is_dir():
        scrub_finished_tasks(tasks)
    actions = [{"action": "removed task workspace", "page": path.relative_to(notebook.root).as_posix()}
               for path in sorted(before) if not path.exists()]
    pages = [notebook.path(record) for record in notebook.list()]
    pages += [path for path in state_path(notebook.root, "archived").rglob("*.md") if not path.is_symlink()]
    text = "\n".join(path.read_text(encoding="utf-8") for path in pages)
    return actions + _turn_scratch(notebook.root) + _attachments(notebook.root, text) + _evidence(notebook.root)


def _turn_scratch(root: Path) -> list[dict]:
    """Keep durable turn receipts and active work; prune finished logs and abandoned copies."""
    from .runner import ABANDONED_TASK_SECONDS, FINISHED_TASK_GRACE_SECONDS
    from .service import now

    directory = state_path(root, "turns")
    if not directory.is_dir():
        return []
    receipts = {path.stem: read_json(path, {}) for path in directory.glob("*.json")
                if path.is_file() and not path.is_symlink()}
    owners = [*receipts.values(), read_json(state_path(root, "last-turn.json"), {})]
    for name in ("task.json", "receipt.json"):
        owners.extend(read_json(path, {}) for path in state_path(root, "tasks").glob(f"*/{name}")
                      if not path.is_symlink() and not path.parent.is_symlink())
    active = [owner for owner in owners if not owner.get("finished_at")
              and (owner.get("result") in ("running", "pending")
                   or owner.get("status") in ("running", "pending")
                   or owner.get("outcome") in ("running", "pending"))]
    turn_ids = {owner["turn_id"] for owner in active if owner.get("turn_id")}
    protected = {(root / owner[key]).absolute() for owner in active
                 for key in ("log", "last_message", "directory") if owner.get(key)}
    moment, actions = now().timestamp(), []
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or any(path.absolute() == target or path.absolute() in target.parents
                                    for target in protected):
            continue
        if any(path.name == turn or path.name.startswith(turn + ".") for turn in turn_ids):
            continue
        receipt = receipts.get(path.stem, {}) if path.suffix == ".json" else {}
        if receipt.get("turn_id") or (receipt.get("started_at") and receipt.get("result")):
            continue  # Night statistics and orphan recovery read these durable receipts.
        contents = [path, *(path.rglob("*") if path.is_dir() else [])]
        if any(item.is_symlink() for item in contents):
            continue
        owner = next((value for key, value in receipts.items() if path.name.startswith(key + ".")), {})
        finished = owner.get("finished_at") and owner.get("result") not in ("running", "pending")
        grace = FINISHED_TASK_GRACE_SECONDS if finished else ABANDONED_TASK_SECONDS
        if max(item.stat().st_mtime for item in contents) >= moment - grace:
            continue
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        actions.append({"action": "pruned turn scratch", "page": path.relative_to(root).as_posix()})
    return actions


def _attachments(root: Path, pages: str) -> list[dict]:
    from .service import now
    cutoff = (now() - timedelta(days=30)).timestamp()
    actions = []
    for path in state_path(root, "attachments").glob("*/*/*"):
        if (any(p.is_symlink() for p in (path, path.parent, path.parent.parent))
                or not path.is_file() or path.name == ".fetched"):
            continue
        provider, message = path.parts[-3:-1]
        source = f"{provider}:{message}:{path.name}"
        relative = path.relative_to(root).as_posix()
        if source in pages or relative in pages or path.as_uri() in pages:
            continue
        stat = path.stat()
        if max(stat.st_atime, stat.st_mtime) < cutoff:
            path.unlink()
            actions.append({"action": "pruned attachment", "page": relative})
    return actions


def _evidence(root: Path) -> list[dict]:
    from .service import run_logs, seen_outcome
    runs = run_logs(root)
    finished = [datetime.fromisoformat(run["finished_at"]).timestamp() for run in runs
                if run.get("finished_at") and run.get("outcome") not in ("running", "pending")]
    if not finished:
        return []
    # UUID evidence directories predate per-run ownership. Only prune copies
    # older than a finished run, and never material from an unfinished run.
    cutoff = min([max(finished), *(datetime.fromisoformat(run["started_at"]).timestamp()
                                  for run in runs if seen_outcome(run) in ("running", "pending"))])
    actions = []
    for path in state_path(root, "evidence").glob("*"):
        if path.is_symlink():
            continue
        contents = [path, *(path.rglob("*") if path.is_dir() else [])]
        if any(p.is_symlink() for p in contents) or max(p.stat().st_mtime for p in contents) >= cutoff:
            continue
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        actions.append({"action": "pruned evidence", "page": path.relative_to(root).as_posix()})
    return actions


def _archive(notebook: Notebook, record: str, into: str = "") -> str:
    """Move the page out, and leave no link to it behind.

    Org pages kept `[Airbnb](../people/airbnb-….md)` to a service page tidy had
    archived; the reader showed the name and the click went nowhere (#2054).
    A page folded into another is relinked there, as `merge` does; an archived
    one keeps its name as text."""
    target = archive_path(notebook.root, record, new=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    notebook.path(record).replace(target)
    if into:
        from .merge import _relink
        _relink(notebook, record, into)
    return target.relative_to(notebook.root).as_posix()


LINK = re.compile(r"\[([^\]]+)\]\(((?:\.\./|\./)*)([\w./-]+\.md)\)")
MOVED_LINK = re.compile(r"\[([^\]]+)\]\(((?:\.\./|\./)*)([\w./-]+\.md)(#[^)]*)?\)")


def _dead_links(notebook: Notebook) -> list[dict]:
    """Links to a page this tidy (or an earlier one) archived keep their name as text."""
    actions = []
    for page in notebook.list():
        text = notebook.read(page)

        def unlink(match):
            # A Markdown link is relative to the page's own folder.
            target = _normal(f"{Path(page).parent.as_posix()}/{match[2]}{match[3]}")
            if not notebook_path(target):
                return match[0]
            if (notebook.root / target).is_file() or not archive_path(notebook.root, target).is_file():
                return match[0]
            actions.append({"action": "unlinked archived page", "page": page, "target": target})
            return match[1]
        updated = LINK.sub(unlink, text)
        if updated != text:
            notebook.write(page, updated)
    return actions


def _link_people(notebook: Notebook, state: dict) -> list[dict]:
    """Written pages link the first mention of each person the notebook has a page for (#2060)."""
    from .census import written
    from .page_review import link_people, person_names
    names = person_names(notebook, (state.get("owner") or {}).get("record", ""))
    actions = []
    for page in notebook.list():
        if not page.startswith(("people/", "orgs/", "projects/", "decisions/", "notes/", "agenda/")):
            continue
        text = notebook.read(page)
        if not written(text):
            continue
        linked = link_people(page, text, names)
        if linked != text:
            notebook.write(page, linked)
            actions.append({"action": "linked people named on the page", "page": page})
    return actions


def _normal(path: str) -> str:
    parts = []
    for part in path.split("/"):
        if part == ".." and parts and parts[-1] != "..":
            parts = parts[:-1]
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _services(notebook: Notebook, state: dict) -> list[dict]:
    """People pages for services and automated senders, never investigated: archived."""
    from .census import written
    from .map import service_page
    rows = {row.get("record"): row for row in state.get("people", []) if row.get("record") and row.get("address")}
    automated = {row["address"].casefold() for row in state.get("automated_correspondents", []) if row.get("address")}
    owner = (state.get("owner") or {}).get("record")
    moved = []
    for person in notebook.people():
        record = person["path"]
        if record == owner or written(notebook.read(record)):
            continue
        if service_page(person["title"], person["emails"], rows.get(record), automated):
            moved.append({"action": "archived service", "page": record, "archived": _archive(notebook, record)})
    return moved


def _strangers(notebook: Notebook, state: dict) -> list[dict]:
    """People pages the map made for someone the owner never corresponded with, never written: archived.

    One mail either way, or a newsletter that never heard back: 295 of the
    owner's 367 correspondents, and most of 374 empty people pages (#2057).
    A later map makes the page again once mail goes both ways."""
    from .census import written
    from .map import worth_a_page
    owner = (state.get("owner") or {}).get("record")
    moved = []
    # A map that gave no page names the old one it left in `without_page`;
    # an older map's row is judged by its counts.
    rows = [*state.get("people", []), *({**row, "sent": 0, "received": 0} for row in state.get("without_page", []))]
    for row in rows:
        record = row.get("record")
        if (not record or record == owner or "sent" not in row or not notebook.path(record).is_file()
                or written(notebook.read(record))):
            continue
        if row.get("classification") == "automated candidate" or not worth_a_page(row.get("sent", 0),
                                                                                  row.get("received", 0)):
            moved.append({"action": "archived one-way correspondent", "page": record,
                          "archived": _archive(notebook, record)})
    return moved


def _empty_orgs(notebook: Notebook, state: dict) -> list[dict]:
    """Archive unwritten orgs whose people lost their pages; our company still has owner-side evidence."""
    from .census import written
    from .queue import own_orgs
    companies = own_orgs(notebook, state.get("owner"))
    moved = []
    for row in state.get("orgs", []):
        record = row.get("record")
        if (not record or record in companies or not row.get("people") or not notebook.path(record).is_file()
                or written(notebook.read(record))
                or any(notebook.path(person).is_file() for person in row["people"])):
            continue
        moved.append({"action": "archived organisation", "page": record, "archived": _archive(notebook, record)})
    return moved


def _orgs(notebook: Notebook, state: dict) -> list[dict]:
    """Unwritten organisation pages for a mailbox provider or an event relay are archived (#2018).

    Where someone keeps their mail is not who they work for: orgs/yahoo-com-hk
    and orgs/luma-mail-com were on the 1.9.0a5 acceptance notebook.
    """
    from .census import written
    from .map import RELAY
    from .scan import personal_mailbox
    moved = []
    for record in notebook.list("orgs"):
        text = notebook.read(record)
        section = text.partition("## Domains\n")[2].split("\n## ", 1)[0]
        domains = re.findall(r"^- ([A-Za-z0-9.-]+)\s*$", section, re.M)
        if written(text) or not domains:
            continue
        if all(personal_mailbox(domain) or RELAY.search("x@" + domain)
               for domain in domains):
            moved.append({"action": "archived organisation", "page": record, "archived": _archive(notebook, record)})
    return moved


def _own_addresses(notebook: Notebook, state: dict) -> list[dict]:
    """The owner's own addresses on pages of their own: folded into the owner's page.

    Own means confirmed (already one of the owner's addresses) or clearly own:
    never replied to, and carrying the owner's name or confirmed address
    (`map.looks_own`). Also narrows the saved "Possibly yours" list the same way.
    """
    from .census import written
    from .map import looks_own, owner_tokens
    owner = state.get("owner") or {}
    record = owner.get("record")
    if not record or not notebook.path(record).is_file():
        return []
    title = notebook.read(record).split("\n", 1)[0].lstrip("# ").strip()
    confirmed = {address.casefold() for address in owner.get("addresses") or []}
    tokens = owner_tokens(confirmed, "" if "@" in title or title == "Account owner" else title)
    rows = {row.get("record"): row for row in state.get("people", []) if row.get("record")}
    folded, added = [], []
    for person in notebook.people():
        page, emails = person["path"], {email.casefold() for email in person["emails"]}
        if page == record or not emails or written(notebook.read(page)):
            continue
        row = rows.get(page) or {}
        group = [{"address": email, "name": row.get("name", ""), "sent": row.get("sent", 0),
                  "received": row.get("received", 1)} for email in sorted(emails)]
        if emails <= confirmed or (tokens and len(group) == 1 and looks_own(group, tokens)):
            evidence = ("confirmed as the owner's own address (owner.addresses)" if emails <= confirmed else
                        f"{group[0]['sent']} sent, none received, carrying the owner's name (people)")
            _fold_owner(notebook, record, page, sorted(emails), evidence)
            folded.append({"action": "folded into the owner's page", "page": page, "into": record,
                           "addresses": sorted(emails),
                           "archived": archive_path(notebook.root, page).relative_to(notebook.root).as_posix()})
            added += sorted(emails - confirmed)
    asked = state.get("possible_own_addresses") or []
    kept = [row for row in asked if row.get("address", "").casefold() not in confirmed | set(added)
            and (not tokens or looks_own([{**rows.get(row.get("record"), {}), **row, "received": 0}], tokens))]
    if added or kept != asked:
        owner["addresses"] = sorted(confirmed | set(added))
        state.update(owner=owner, possible_own_addresses=kept)
        write_json(state_path(notebook.root, "map.json"), state)
    own = confirmed | set(added)
    return (folded + _resolved_uncertainties(notebook, record, own)
            + _owner_lines(notebook, record, {row.get("address", "").casefold() for row in kept}))


ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
CITED = re.compile(r"(?:\s*\[W?\d+\])+\s*$")


def _resolved_uncertainties(notebook: Notebook, record: str, own: set[str]) -> list[dict]:
    """Uncertainties lines about addresses that are now all the owner's: removed (#2028).

    The 1.9.0a6 acceptance page still said whether two folded addresses were
    his "remains unresolved". A line that also names an address still open
    stays, since it is still true of that one; "Possibly" lines are `_owner_lines`'s.
    """
    from .map import POSSIBLY
    text = notebook.read(record)
    head, found, rest = text.partition("## Uncertainties\n")
    if not found:
        return []
    body, sep, tail = rest.partition("\n## ")
    kept, gone = [], []
    for line in body.split("\n"):
        named = {address.casefold() for address in ADDRESS.findall(line)}
        if line.startswith("- ") and not line.startswith(POSSIBLY) and named and named <= own:
            gone.append(line)
        else:
            kept.append(line)
    if not gone:
        return []
    if not any(line.startswith("- ") for line in kept):
        kept.insert(0, "- Unknown")
    notebook.write(record, head + found + "\n".join(kept) + sep + tail)
    return [{"action": "removed line", "page": record, "line": line} for line in gone]


def _cite(text: str, evidence: str) -> tuple[str, int]:
    """`text` with a new numbered source for `evidence` in its Sources section, and its number."""
    head, found, rest = text.partition("## Sources\n")
    numbers = [int(n) for n in re.findall(r"^- \[(\d+)\]", rest.split("\n## ", 1)[0], re.M)]
    number = max(numbers, default=0) + 1
    line = f"- [{number}] .state/map.json — {evidence}"
    if not found:
        return text.rstrip("\n") + f"\n\n## Sources\n{line}\n", number
    if rest.startswith("- (none yet)"):
        return head + found + line + rest[len("- (none yet)"):], number
    body, sep, tail = rest.partition("\n\n")
    return head + found + body + "\n" + line + sep + tail, number


def _owner_lines(notebook: Notebook, record: str, asked: set[str]) -> list[dict]:
    """The owner's "Possibly also the owner's" lines: one per address still asked, no others (#2017)."""
    from .map import POSSIBLY, owner_possibly
    text, seen, lines, gone = notebook.read(record), set(), [], []
    for line in text.split("\n"):
        if not line.startswith(POSSIBLY):
            continue
        address = line[len(POSSIBLY):].split(" ", 1)[0].casefold()
        if address in asked and address not in seen:
            seen.add(address)
            lines.append(line)
        else:
            gone.append(line)
    if not gone:
        return []
    notebook.write(record, owner_possibly(text, lines))
    return [{"action": "removed line", "page": record, "line": line} for line in gone]


def _fold_owner(notebook: Notebook, owner: str, page: str, emails: list[str], evidence: str) -> None:
    """The addresses join the owner's contact lines, each cited to the map's evidence
    (#2028); the page, map output only, is archived with an alias. Its
    correspondent lines ("classification unassessed", a mail count as someone
    else) would say the wrong thing on the owner's page."""
    from .skill_map import _alias
    text, number = notebook.read(owner), 0
    for label in ("Email", "Handles", "Also known as"):
        match = re.search(rf"^(- {label}: )(.*)$", text, re.M)
        if not match:
            continue
        known = [part.strip() for part in match[2].split(",") if part.strip()
                 and CITED.sub("", part).strip() != "Unknown"]
        bare = {CITED.sub("", part).strip().casefold() for part in known}
        new = [email for email in emails if email not in bare]
        if not new:
            continue
        if not number:
            text, number = _cite(text, evidence)
        line = match[1] + ", ".join([*known, *(f"{email} [{number}]" for email in new)])
        text = re.sub(rf"^- {label}: .*$", lambda _: line, text, count=1, flags=re.M)
    notebook.write(owner, text)
    _archive(notebook, page, into=owner)
    _alias(notebook, page, owner, "the owner's own address")


def _skills(notebook: Notebook) -> list[dict]:
    """Two catalog pages for one skill: the page named by its folder folds into the named one.

    Read from the pages, not from a scan, so it needs no working directory: a
    page titled `changxing-nonfiction-refine` joins `nonfiction-refine` when
    the two describe the skill the same way or list files with the same bytes
    (`skill_map._join_renamed` keeps a fresh map from making the pair).
    """
    from .census import written
    from .merge import merge_into
    from .skill_map import _title
    pages = {record: notebook.read(record) for record in notebook.list("skills")
             if record.startswith("skills/catalog/") and record != "skills/catalog/index.md"}
    titles = {_title(text).casefold(): record for record, text in pages.items()}
    folded = []
    for record, text in pages.items():
        title = _title(text).casefold()
        target = next((titles[name] for name in titles if name != title and title.endswith("-" + name)), None)
        if not target or written(text) or not _same_skill(text, pages[target]):
            continue
        merge_into(notebook, target, record, "same skill, named by its folder")
        folded.append({"action": "folded duplicate skill", "page": record, "into": target,
                       "archived": archive_path(notebook.root, record).relative_to(notebook.root).as_posix()})
    return folded


def _described(text: str) -> str:
    match = re.search(r"^## What it does\n(.+)$", text, re.M)
    value = match.group(1).strip() if match else ""
    return "" if value.startswith("Unknown") else value


def _same_skill(one: str, other: str) -> bool:
    from .skill_map import _listed_files

    def contents(text):
        return {Path(path).read_bytes() for path in _listed_files(text) if Path(path).is_file()}
    return bool(_described(one) and _described(one) == _described(other)) or bool(contents(one) & contents(other))


MAP_COUNT = re.compile(r"^- Observed mail count: (\d+); first: [^;]*; last: ([^;]*); mailboxes: ([^.]*)\. \[1\]\n",
                       re.M)
MAP_SOURCE = re.compile(r"^- \[1\] Enumeration metadata, observed [^\n]*\n", re.M)
UNASSESSED = "- Correspondent classification unassessed; mapping does not establish a person or employer.\n"


def _map_history(notebook: Notebook) -> list[dict]:
    """A map-only person page's mail count moves from History to the lead (#2059).

    379 of 424 History bullets on the owner's people pages were the map's
    "Observed mail count: N; first: …; last: …" line, cited to `.state/map.json`.
    The lead keeps the date (the census dates the page by it) and the count."""
    from .census import written
    from .files import Notebook as Book
    changed = []
    for record in notebook.list("people"):
        page = notebook.read(record)
        match = MAP_COUNT.search(page)
        if not match or written(page):
            continue
        mails, last, boxes = int(match[1]), match[2].strip(), match[3].strip()
        lead = (f"Unknown — not investigated yet. Last contact: {last if last != 'unknown' else 'Unknown'}; "
                f"{mails} mail{'' if mails == 1 else 's'} ({boxes if boxes != 'unknown' else 'mail'}).")
        page = MAP_COUNT.sub("- Unknown — not investigated yet\n", page, count=1).replace(UNASSESSED, "")
        if Book.PERSON_LEAD in page:
            page = page.replace(Book.PERSON_LEAD, lead, 1)
        else:
            # Older maps wrote no lead: the date would otherwise leave the page.
            title, _, rest = page.partition("\n")
            page = f"{title}\n\n{lead}\n{rest if rest.startswith(chr(10)) else chr(10) + rest}"
        if not re.search(r"\[1\](?!\()", page.partition("\n## Sources\n")[0]):
            page = MAP_SOURCE.sub("- (none yet)\n", page, count=1)
        notebook.write(record, page)
        changed.append({"action": "moved the map's count to the lead", "page": record})
    return changed


def _lines(notebook: Notebook) -> list[dict]:
    """Lines about the run rather than the subject, and model-written coverage citations, removed line by line.

    `web: not searched` at first; then any bullet `page_review.TOOL_TEXT`
    recognises above Sources, such as Greta's "The current collector reports
    50 matching Outlook messages" (#2058). A contact field keeps its label."""
    from .page_review import CONTACT_LINE, TOOL_TEXT
    removed = []
    for record in notebook.list():
        text = notebook.read(record)
        head = text.partition("\n## Sources\n")[0]
        if "investigation:coverage" not in text and not any(
                TOOL_TEXT.search(line) for line in head.split("\n") if line.lstrip().startswith("- ")):
            continue
        keys = [match[1] for match in map(COVERAGE.match, text.split("\n"))
                if match and RUNNER_COVERAGE not in match[0]]
        kept, gone, above = [], [], True
        for line in text.split("\n"):
            above = above and line != "## Sources"
            match = COVERAGE.match(line)
            run_text = above and line.lstrip().startswith("- ") and TOOL_TEXT.search(line)
            if WEB_LINE.match(line) or (match and match[1] in keys) or run_text:
                gone.append(line)
                contact = CONTACT_LINE.match(line) if run_text and record.startswith("people/") else None
                if contact:
                    kept.append(f"- {contact[1]}: Unknown")
                continue
            for key in keys:
                line = re.sub(rf" ?\[{key}\](?!\()", "", line)
            kept.append(line)
        if gone:
            notebook.write(record, "\n".join(kept))
            removed += [{"action": "removed line", "page": record, "line": line} for line in gone]
    return removed


# Which cited session lines the user typed, checked once each: the session
# files are read only for ids no earlier tidy has seen.
TYPED = "typed-sources.json"
SESSION_SOURCE = re.compile(rf"(?m)^\s*- \[(W?\d+)\]\s*:?\s*({SESSION_SOURCE_PATTERN})(?![\w-])")


def _not_typed(notebook: Notebook) -> list[dict]:
    """Citations of a session line the user did not type, gone with what rests on them alone.

    The owner's page cited REM's own model-access probe ("Reply READY only")
    as the user's open thread, four times; it was written on 2026-10-10, before
    the source filter, and nothing repaired it. projects/layeredvisions cited
    a launchd job's prompt as the user's request (2026-10-14)."""
    cited = {}
    for record in notebook.list():
        sources = notebook.read(record).partition("\n## Sources\n")[2]
        cited[record] = {match[1]: match[2] for match in SESSION_SOURCE.finditer(sources)}
    path = state_path(notebook.root, TYPED)
    typed = read_json(path, {})
    unseen = {source for ids in cited.values() for source in ids.values()} - set(typed)
    if unseen:
        files = _session_files(notebook.root)
        typed.update({source: _typed(files, source) for source in sorted(unseen)})
        write_json(path, typed)
    removed = []
    for record, ids in cited.items():
        bad = {key for key, source in ids.items() if not typed[source]}
        if bad:
            text, gone = _without_citations(notebook.read(record), bad)
            notebook.write(record, text)
            removed += [{"action": "removed a citation the user did not type", "page": record,
                         "source": ids[key]} for key in sorted(bad)]
            removed += [{"action": "removed line", "page": record, "line": line} for line in gone]
    return removed


def _session_files(root: Path) -> dict[str, list[tuple[str, Path]]]:
    """Every subscribed Codex and Claude Code session file by its session id, without opening them."""
    from .service import subscriptions
    files = {}
    for subscription in subscriptions(root).values():
        kind, folder = subscription.get("kind"), Path(subscription.get("root") or "")
        if kind in ("codex", "claude-code") and folder.is_dir():
            for found in folder.rglob("rollout-*.jsonl" if kind == "codex" else "*.jsonl"):
                session = found.stem[-36:] if kind == "codex" else found.stem
                files.setdefault(session, []).append((kind, found))
    return files


def _typed(files: dict, source: str) -> bool:
    """Did the user type this citation's line? Missing or unreadable evidence is kept."""
    kind, session, offset = parse_session_source(source)
    for _, path in files.get(session, []):
        typed = _typed_line(path, kind, session, offset, source)
        if typed is not None:
            return typed
    return True


def _typed_line(path: Path, kind: str, session: str, offset: int, source: str) -> bool | None:
    from .files import RemError
    from .source import KINDS, SKIPPED, open_session
    with open_session(path) as transcript:
        first = transcript.readline(1_000_000)
        transcript.seek(offset)
        line = transcript.readline()
    try:
        meta = KINDS[kind]["meta"](json.loads(first))
        item = None if meta.get("skip") else KINDS[kind]["message"](
            json.loads(line), datetime.min.replace(tzinfo=timezone.utc), meta)
    except (ValueError, TypeError, AttributeError, RemError):
        return None
    if kind == "codex" and "-" in source.rsplit(":", 1)[1]:
        if not isinstance(item, dict) or session_source(kind, session, offset, item["text"]) != source:
            return None
    return not (meta.get("skip") or item is SKIPPED)


def _without_citations(text: str, keys: set[str]) -> tuple[str, list[str]]:
    """The page without citations `keys`: a line resting on them alone goes (a contact
    field keeps its label as Unknown), a marker beside another citation goes, and so
    do their Sources entries."""
    from .page_review import CITATION, CONTACT_LINE, _fill_emptied_sections, renumber_sources
    head, marker, tail = text.partition("\n## Sources\n")
    kept, gone = [], []
    for line in head.split("\n"):
        cited = set(CITATION.findall(line))
        if not cited & keys:
            kept.append(line)
        elif cited <= keys:
            gone.append(line)
            if CONTACT_LINE.match(line):
                kept.append(CONTACT_LINE.match(line).group(0) + " Unknown")
        else:
            kept.append(re.sub(r"[ \t]*\[(?:" + "|".join(sorted(keys)) + r")\](?!\()", "", line))
    tail = "".join(line for line in tail.splitlines(keepends=True)
                   if not ((match := re.match(r"^\s*(?:- )?\[(W?\d+)\]", line)) and match[1] in keys))
    return renumber_sources(_fill_emptied_sections("\n".join(kept)) + marker + tail), gone

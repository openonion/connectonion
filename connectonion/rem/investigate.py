"""One subject, every source at once: the first-run stage, and the daily deep pass.

Identity is the input. The subject arrives with its handles, every handle is
searched in every source, and a handle that finds nothing is reported rather
than passed over -- "searched Gmail for X, none" and "did not mention Gmail"
read alike on a page and mean different things.
"""

import hashlib
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

from . import fetch_stalls
from .config import read_config
from ..provider_credentials import ProviderCredentialError
from .files import DOMAIN_HANDLE, WRITE_WAIT_SECONDS, KEY_SHAPES, Notebook, RemError, is_address, maintenance_lock, read_json, state_path, write_json
# A refused turn's material, by source id, per page (#2041): one ledger every refusing path writes.
from .refusals import forget_refusal, refused_for, remember_refusal
from .mail import _address, _list_all, correspondent, on_domains, org_mail, org_member, notice_addresses, participants, RELATED_ORG_SCOPE, strip_noise, strip_quoted
from .mail import MissingMail, SERVER_ERRORS, error_status, read_mail
from .source import KINDS, collect, parse_session_source, timestamp, with_local_times
from .scan import is_repository

MAIL_KINDS = ("outlook", "gmail")
SESSION_WIDEST_DAYS = 730
# Shared by every page in flight, one pool per mailbox: Gmail takes many
# concurrent reads; Microsoft Graph allows four per mailbox (8 drew HTTP 429). One shared
# 10 left half of a 10-page init waiting on mail (2026-10-08).
MAIL_FETCH_SLOTS = {"gmail": threading.BoundedSemaphore(20), "outlook": threading.BoundedSemaphore(4)}


def _fetch_slot(kind: str):
    return MAIL_FETCH_SLOTS.get(kind) or MAIL_FETCH_SLOTS["outlook"]
DOMAIN_RESULTS = 10_000
TOPIC_RESULTS = 500


class NothingFound(RemError):
    """The gather found nothing about the subject, so no model turn runs and no page is stamped (#1974).

    1.9.0a2 stamped a mailbox page "investigated" after a 919k-token turn whose
    only material was the page and the coverage note. `usage` is what the digest
    calls cost before it was known that nothing was there.
    """

    def __init__(self, message, usage=None):
        super().__init__(message)
        self.usage = usage


class NothingNew(NothingFound):
    """A page investigated before whose window since then gathered nothing: no model turn (#1984).

    1.9.0a3 made a 92k-token turn for a person whose since-window held 0 mails
    and 0 sessions; its only change was deleting one Uncertainties line. For a
    project the file list is always there, so it alone does not count as new.
    """


def _searched(coverage: list[str]) -> str:
    searched = "; ".join(line for line in coverage
                         if not line.startswith(("Requested investigation window", "Quick first pass",
                                                 "Page last updated from its sources")))
    return searched if len(searched) <= 400 else searched[:400] + "…"


def _nothing_new(record: str, subject: str, coverage: list[str], last) -> NothingNew:
    return NothingNew(f"Nothing new since {last.isoformat()} for {subject} ({_searched(coverage) or 'no source searched'}). "
                      f"No model was called; {record} is unchanged and keeps its status line.")


def _refused_again(record: str, subject: str, refusal: dict) -> NothingNew:
    return NothingNew(f"Nothing new since this material was refused on {refusal['at'][:10]} for {subject} "
                      f"({refusal.get('why', '')}). No model was called; {record} is unchanged and waits for "
                      f"newer material. To try these sources again, run `co rem investigate {record}`.")


def _nothing_found(record: str, subject: str, coverage: list[str], *, me: bool = False,
                   digested: bool = False, usage=None) -> NothingFound:
    searched = _searched(coverage)
    why = ("every digest of the material came back empty" if digested
           else "no mail, attachment, session or chat message about them was found")
    target = "me" if me else record
    handle = "NAME" if record.startswith("projects/") else "ADDRESS"
    return NothingFound(f"Not written: {why} for {subject} ({searched or 'no source searched'}). {record} "
                        f"was not changed and is not marked investigated. Name another address or name with "
                        f"`co rem investigate {target} --handle {handle}`.", usage)


def org_domains(text: str) -> list[str]:
    """Mail domains from the page, even after its title becomes a company name."""
    section = text.partition("## Domains\n")[2].split("\n## ", 1)[0]
    values = [line[2:].split()[0].casefold() for line in section.splitlines() if line.startswith("- ") and line[2:].strip()]
    return sorted({match[1] for value in values if (match := DOMAIN_HANDLE.fullmatch(value))})


OWN_COMPANY_NOTE = ("This is the user's own company. Write it from the user's side: what it is and does, "
                    "its products, customers and partners, team, live deals and what is owed. The user is its "
                    "founder or owner: name their role. Never list the user's own addresses or agents as other "
                    "people. The main evidence is the user's outbound mail and typed coding sessions. Quote "
                    "the user's own sent words for each product, customer and deal, with dates. Notices and "
                    "receipts sent to the company's addresses are not the company's work. Only sent mail "
                    "addressed to or mentioning the company, its products or projects is supplied. Notebook "
                    "page leads below are uncited context, not evidence; verify against original sources.")


def company_owner(notebook: Notebook, domains: list[str]) -> dict:
    """Recognise a named company or an owned project's organisation."""
    from .map import spells_owner
    from .org_map import own_company

    state = read_json(state_path(notebook.root, 'map.json'), {})
    owner = state.get('owner') or {}
    record = owner.get('record')
    if not record or not notebook.path(record).is_file():
        return {}  # project evidence alone cannot supply the owner's identity or sent-mail scope
    page = notebook.read(record)
    name = page.split('\n', 1)[0].removeprefix('# ').split(' (')[0]
    addresses = [*owner.get('addresses', []), *[row['address'] for row in state.get('possible_own_addresses', [])
                 if spells_owner(row['address'], name)]]
    owner = {**owner, 'addresses': sorted({a.casefold() for a in addresses}), 'name': name}
    projects = [notebook.read(p) for p in notebook.list('projects')]
    return owner if any(own_company(domain, page, projects, owner['addresses']) for domain in domains) else {}


def company_projects(notebook: Notebook, record: str, subject: str, domains: list[str]) -> list[str]:
    """Match company/product names against repository and folder names, not project prose."""
    page = notebook.read(record)
    owner = (read_json(state_path(notebook.root, 'map.json'), {}).get('owner') or {}).get('record')
    if owner and notebook.path(owner).is_file():
        page += '\n' + notebook.read(owner)
    products = re.findall(r'(?im)^- (?:Products?|Projects?): (.+)$', page)
    products += re.findall(r'(?ms)^## (?:Products|Projects)[^\n]*\n(.*?)(?=^## |\Z)', page)
    names = [subject, *(d.split('.')[0] for d in domains),
             *re.findall(r'(?im)^- (?:Company|Signing entity): (.+)$', page)]
    names += [part.strip(' -`').split(' — ', 1)[0] for text in products for part in re.split(r'[,;\n]', text)]
    names = [re.sub(r'\[\d+\]', '', re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', name)) for name in names]
    names = {re.sub(r'[^a-z0-9]', '', name.casefold()) for name in names} - {'', 'unknown'}
    found = []
    for project in notebook.list('projects'):
        text = notebook.read(project)
        paths = project_paths(text) + re.findall(r'(?im)^- Repositor(?:y|ies): (.+)$', text)
        if any(name in re.sub(r'[^a-z0-9]', '', path.casefold()) for name in names for path in paths):
            found.append(project)
    return found


def company_context(notebook: Notebook, record: str, owner: dict) -> str:
    """Project leads and the 15 busiest contacts give the writer leads, never citations."""
    state = read_json(state_path(notebook.root, 'map.json'), {})
    counts = {row['record']: row.get('mails', 0) for row in state.get('people', []) if row.get('record')}
    counts.update({row['record']: sum(counts.get(person, 0) for person in row.get('people', []))
                   for row in state.get('orgs', []) if row.get('record')})
    mine = {record, owner.get('record')} | {row.get('record') for row in state.get('possible_own_addresses', [])
                                          if row['address'].casefold() in owner['addresses']}
    contacts = sorted((path for path in counts if path not in mine), key=lambda p: -counts[p])[:15]
    lines = []
    for path in dict.fromkeys([*notebook.list('projects'), *contacts]):
        if notebook.path(path).is_file():
            lead = re.split(r'(?m)^## ', notebook.read(path).partition('\n')[2], maxsplit=1)[0].strip()
            if lead:
                paragraph = lead.split('\n\n', 1)[0]
                lines.append(f'{path}: {paragraph}')
    return '\n'.join(lines)


def company_names(notebook: Notebook, record: str, owner: dict, projects: list[str]) -> list[str]:
    """Company and product names are leads for sent-mail relevance, not evidence of ownership."""
    page = notebook.read(record) + '\n' + notebook.read(owner['record'])
    names = [page_handles(notebook, p)[0] for p in [record, *projects]]
    names += re.findall(r'(?im)^- (?:Company|Signing entity|Products?|Projects?): (.+)$', page)
    names += re.findall(r'(?ms)^## (?:Products|Projects)[^\n]*\n(.*?)(?=^## |\Z)', page)
    names = [re.sub(r'\[\d+\]', '', re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', name)) for name in names]
    names = [part.strip(' -`').split(' — ', 1)[0].strip() for name in names for part in re.split(r'[,;\n]', name)]
    return [name for name in names if name.casefold() not in ('', 'unknown')]


def company_mentions(names: list[str]) -> re.Pattern:
    """Whole-word mentions of the company's names; a short name only as written and capitalised.

    A two- or three-letter product name ("go") matched unrelated mail; a short
    name counts only with a capital, as written ("REM", "Pix") (#2615 review).
    """
    long = [re.escape(name) for name in names if len(name) >= 4]
    short = [re.escape(name) for name in names if 2 <= len(name) < 4 and any(c.isupper() for c in name)]
    patterns = ([f"(?i:{'|'.join(long)})"] if long else []) + (['|'.join(short)] if short else [])
    return re.compile(r'(?<!\w)(?:' + '|'.join(patterns) + r')(?!\w)') if patterns else re.compile(r'(?!)')


def company_material(notebook: Notebook, owner: dict, projects: list[str], *, record: str, days: int,
                     clients: dict, subscriptions: dict, **kwargs) -> tuple[list[dict], list[str]]:
    """Read the owner's work about this company without supplying unrelated private mail."""
    domains = org_domains(notebook.read(record))
    names = company_names(notebook, record, owner, projects) + domains
    mentions = company_mentions(names)
    sent = kept = 0

    def keep_mail(row, body):
        nonlocal sent, kept
        sent += 1
        relevant = on_domains(row, domains) or bool(mentions.search(row.get('subject', '') + '\n' + body))
        kept += relevant
        return relevant

    items, coverage = gather(owner['name'], [*owner['addresses'], owner['name']], days=days, clients=clients,
                             subscriptions={k: v for k, v in subscriptions.items() if k in MAIL_KINDS},
                             sent_only=True, record=owner['record'], mail_filter=keep_mail, **kwargs)
    sessions = {k: v for k, v in subscriptions.items() if v.get('kind') in KINDS}
    for project in projects:
        title, handles = page_handles(notebook, project)
        found, searched = gather(title, handles, days=days, clients={}, subscriptions=sessions,
                                 record=project, **kwargs)
        items.extend(found)
        coverage.extend(searched)
    items = list({item['source']: item for item in items}.values())
    messages = sum(item['source'].split(':')[0] in KINDS and item.get('role') == 'user' for item in items)
    coverage.append(f"owner's company: written from the owner's sent mail ({kept} of {sent}) and sessions ({messages})")
    return items, coverage


def org_pages(notebook: Notebook, record: str, handles: list[str], *, limit: int = 40) -> list[str]:
    """Organisation pages the subject's Company (a project's Organisation) can link to (#1974).

    The page Skills say to link them, but the turn was never told which org
    pages exist: 0 of 4 person pages linked one that did. For a person, the
    pages whose Domains hold one of their mail domains (or a parent of it);
    for a project, the notebook's organisations. Context, never evidence.
    """
    if not record.startswith(("people/", "projects/")):
        return []
    mine = {handle.rpartition("@")[2].casefold() for handle in handles if is_address(handle)}
    found = []
    for org in notebook.list("orgs"):
        text = notebook.read(org)
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), org)
        domains = org_domains(text)
        if record.startswith("projects/"):
            found.append(f"{org} — {title}")
            continue
        matched = [domain for domain in domains
                   if any(own == domain or own.endswith("." + domain) for own in mine)]
        if matched:
            found.append(f"{org} — {title} ({', '.join(matched)})")
    return found[:limit]


WEBSITE_PAGES = 3
WEBSITE_CHARS = 12_000
WEBSITE_LINK = re.compile(r"\[([^\]]{1,80})\]\((https?://[^)\s]+)\)")
WEBSITE_WORDS = re.compile(r"about|company|who-we-are|what-we-do|product|platform|solution|service|team|people", re.I)


def website_items(domains: list[str], fetch=None) -> tuple[list[dict], list[str]]:
    """Enrich (#2315): what an organisation says about itself, from its own site.

    The home page of each mail domain and up to three of its own about,
    product, service or team pages, as citable public sources. A site that
    cannot be read is a coverage note, not the page's end.
    """
    from urllib.parse import urlparse

    import httpx

    from ..useful_tools.page_fetch import FetchError, fetch_page
    fetch = fetch or fetch_page
    items, coverage = [], []
    now = datetime.now(timezone.utc).isoformat()
    for domain in domains:
        try:
            home = fetch(f"https://{domain}/")
        except (FetchError, httpx.HTTPError) as error:
            coverage.append(f"web: https://{domain}/ could not be read ({type(error).__name__})")
            continue
        host = urlparse(home["url"]).netloc
        links = [url for text, url in WEBSITE_LINK.findall(home["markdown"])
                 if urlparse(url).netloc == host and WEBSITE_WORDS.search(url + " " + text)]
        pages = [home]
        for url in list(dict.fromkeys(links))[:WEBSITE_PAGES]:
            try:
                pages.append(fetch(url))
            except (FetchError, httpx.HTTPError):
                continue
        for page in pages:
            if page.get("redirect") or not page.get("markdown"):
                continue
            items.append({"role": "website", "source": page["url"], "timestamp": now, "captured_at": now,
                          "subject": page.get("title", ""), "speaker": host,
                          "text": "Public web page, the organisation's own words, fetched " + now[:10]
                                  + ":\n\n" + page["markdown"][:WEBSITE_CHARS]})
        coverage.append(f"web: read {sum(1 for i in items if urlparse(i['source']).netloc == host)} page(s) of {host}")
    return items, coverage


def org_contact_context(notebook: Notebook, record: str) -> dict:
    """Other domain pages sharing a canonical contact: leads to verify, not identity proof."""
    if not record.startswith("orgs/"):
        return {"domains": [], "addresses": [], "candidates": []}
    rows = read_json(state_path(notebook.root, "map.json"), {}).get("orgs", [])
    own = next((row for row in rows if row.get("record") == record), {})
    people = set(own.get("people", []))
    roster = {person["path"]: person for person in notebook.people()} if people else {}
    candidates, addresses = [], set()
    for row in rows:
        shared = people.intersection(row.get("people", []))
        other = row.get("record")
        if not shared or not other or other == record or not notebook.path(other).is_file():
            continue
        domains = row.get("domains") or [row.get("domain", "")]
        contacts = [{"record": person, "addresses": [email for email in roster.get(person, {}).get("emails", [])
                     if on_domains({"from": email}, domains)]} for person in sorted(shared)]
        found = {email for contact in contacts for email in contact["addresses"]}
        if found:
            addresses.update(found)
            candidates.append({"record": other, "domains": domains, "shared_contacts": contacts})
    return {"domains": own.get("domains") or ([own["domain"]] if own.get("domain") else []),
            "addresses": sorted(addresses), "candidates": candidates}


def quick_evidence(items: list[dict]) -> list[dict]:
    """Keep every gathered original for the quick writer's one model turn."""
    return list(items)


def project_paths(page: str) -> list[str]:
    """Recover mapped project directories after a cited investigation page.

    Citation markers belong to Markdown, not to the path used for local reads
    or session matching on the next run.
    """
    section = page.partition("## Paths\n")[2].split("\n## ", 1)[0]
    return [_listed_path(line) for line in section.splitlines() if _listed_path(line)]


def page_handles(notebook: Notebook, record: str, handle=()) -> tuple[str, list[str]]:
    """The subject's known names and channels; projects use their mapped paths."""
    from .files import split_handles

    text = notebook.read(record)
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), record)
    if record.startswith('knowledge/'):
        from .topic_map import topic_aliases
        aliases = topic_aliases(text)
        return aliases[0], list(dict.fromkeys([*handle, *aliases]))
    if record.startswith("projects/"):
        # A project is read from where it lives. Only explicitly named handles
        # select its mail; its title alone matches unrelated notifications.
        return title, list(dict.fromkeys([*handle, *project_paths(text), title]))
    known = []
    if record.startswith("people/"):
        person = next((p for p in notebook.people() if p["path"] == record), {})
        known += person.get("emails", []) + person.get("aliases", [])
    for line in text.splitlines():
        low = line.strip().lstrip("-").strip().casefold()
        if low.startswith(("also known as:", "email:", "handles:")) and ":" in line:
            known += split_handles(line.split(":", 1)[1])
    return title, list(dict.fromkeys([*handle, *known, title.split(" (")[0]]))


def _listed_path(line: str) -> str:
    quoted = re.match(r"^- `(/[^`]+)`(?:\s|$)", line)
    if quoted:
        return quoted[1]
    return re.sub(r"\s+\[\d+\](?:\s*\[\d+\])*\s*$", "", line[2:].strip().split(" — ", 1)[0]) if line.startswith("- /") else ""


def collapse_worktree_paths(page: str) -> str:
    """The page with each worktree under Paths replaced by its main checkout, listed first.

    Pages mapped before #1955 list agent worktrees and read one as the project.
    Only a line `main_checkout` recognises goes; a folder the owner wrote, and
    Sessions / First seen / Last seen, stay as they are.
    """
    from .scan import main_checkout
    section = re.search(r"(?ms)^## Paths\n(.*?)(?=^## |\Z)", page)
    if not section:
        return page
    kept, checkouts = [], []
    for line in section.group(1).splitlines(keepends=True):
        checkout = main_checkout(_listed_path(line)) if _listed_path(line) else ""
        (checkouts if checkout else kept).append(checkout or line)
    listed = {_listed_path(line) for line in kept}
    body = "".join(f"- {path}\n" for path in dict.fromkeys(checkouts) if path not in listed) + "".join(kept)
    return page[:section.start(1)] + body + page[section.end(1):]


def project_file_inventory(page: str, *, max_files: int = 60, opted_in=frozenset()) -> list[str]:
    """Give a project investigation bounded file leads, never file contents.

    Session metadata can name a project with no user messages. A short inventory
    lets the model pick evidence from the recorded path without repeatedly
    searching the user's home directory. File names alone prove no project fact.
    """
    roots = [Path(path).expanduser() for path in project_paths(collapse_worktree_paths(page))]
    leads = {}
    excluded = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", ".state"}
    suffixes = {".md", ".txt", ".toml", ".py", ".js", ".ts", ".tsx", ".html", ".css", ".swift", ".go", ".rs"}
    for root in roots[:4]:
        resolved = root.resolve()
        if (_private_folder(str(root), opted_in) or not root.is_dir() or root.is_symlink() or resolved == Path.home()
                or resolved in Path.home().parents or len(resolved.parts) < 3):
            continue
        seen = 0
        for current, dirs, files in os.walk(root, followlinks=False):
            depth = len(Path(current).relative_to(root).parts)
            dirs[:] = sorted(d for d in dirs if d not in excluded and not d.startswith(".")
                             and not (Path(current) / d).is_symlink()
                             and not _private_folder(str(Path(current) / d), opted_in)) if depth < 4 else []
            for name in sorted(files):
                if name.startswith(".") or (Path(name).suffix.lower() not in suffixes and name != "package.json"):
                    continue
                if any(word in name.lower() for word in ("secret", "password", "credential", "private", "token")):
                    continue
                path = Path(current) / name
                if _private_folder(str(path), opted_in) or path.is_symlink():
                    continue
                leads.setdefault(str(path), path.relative_to(root).as_posix())
                seen += 1
                if seen >= 1000:
                    break
            if seen >= 1000:
                break
    def priority(path):
        name = Path(path).name.lower()
        return (0 if name.startswith("readme") else
                1 if name in ("pyproject.toml", "package.json") else
                2 if "rem" in leads[path].lower() else 3, len(Path(path).parts), path)
    return sorted(leads, key=priority)[:max_files]


def project_file_texts(paths: list[str], *, max_files: int = 12, chars_per_file: int = 2000) -> list[dict]:
    """Bounded file snapshots; capture time is separate from file modification time."""
    items = []
    for name in paths[:max_files]:
        path = Path(name)
        with path.open(encoding="utf-8", errors="replace") as handle:
            raw = handle.read(chars_per_file + 1)
        text = KEY_SHAPES.sub("[secret-shaped text removed by co rem]", raw[:chars_per_file])
        truncated = len(raw) > chars_per_file or len(text) > chars_per_file
        captured = datetime.now(timezone.utc).isoformat()
        items.append({"role": "project-file", "source": "file:" + name, "file": name,
                      "snapshot_kind": "local-file", "captured_at": captured,
                      "timestamp": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                      "timestamp_scope": "File modification time, not project activity or release time.",
                      "input_scope": ("Local file snapshot, " + ("bounded prefix" if truncated else "complete supplied file")
                                      + "; files do not verify tests, publication or deployment."),
                      "text": text[:chars_per_file] + ("\n[truncated]" if truncated else "")})
    return items


# 2026-10-20: walking and reading up to 400 documents per mapped folder cost
# ~8 s per person at one worker; 16 workers repeat that CPU work under one GIL.
_PROJECT_DOCUMENTS = {}
_PROJECT_TEXT = {}
_PROJECT_MEMO_LOCK = threading.Lock()
_PROJECT_TEXT_LOCK = threading.Lock()   # separate: a text lookup must not wait for a walk


# 2026-11-16: macOS holds the listing of a folder under ~/Documents, ~/Desktop or
# ~/Downloads until someone answers its privacy prompt. Two such project folders
# held one person's page for its whole ten minutes; the other 33 folders were
# listed and read in 1.6 s together, the slowest listing in 0.72 s.
DOCUMENT_LIST_SECONDS = 5
_PROJECT_WALKERS = {}   # the thread listing each folder; one still alive is a listing still held


def _list_project_documents(root: Path) -> None:
    _PROJECT_DOCUMENTS[root] = (time.monotonic(), tuple(_walk_project_documents(root)))


def _project_documents(root: Path):
    """The folder's documents, or None when its listing did not arrive within DOCUMENT_LIST_SECONDS.

    The listing runs in a thread of its own, as `scan._read_promptly` reads: a
    held listing cannot be given up from the thread that waits in it. A folder
    whose listing is still held is not waited for or asked again; when it
    arrives, the thread saves it for the pages after."""
    if not root.is_dir() or root.is_symlink():
        return ()
    root = root.resolve()
    # Listed under the lock: sixteen pages starting together each walked every folder.
    with _PROJECT_MEMO_LOCK:
        kept = _PROJECT_DOCUMENTS.get(root)
        if kept and time.monotonic() - kept[0] < SESSION_MEMO_SECONDS:
            return kept[1]
        walker = _PROJECT_WALKERS.get(root)
        if walker and walker.is_alive():
            return None
        began = time.monotonic()
        walker = _PROJECT_WALKERS[root] = threading.Thread(target=_list_project_documents, args=(root,), daemon=True)
        walker.start()
        walker.join(DOCUMENT_LIST_SECONDS)
        kept = _PROJECT_DOCUMENTS.get(root)
        return kept[1] if kept and kept[0] >= began else None


def _project_text(path: Path) -> str:
    stat = path.stat()
    key = (stat.st_size, stat.st_mtime_ns)
    with _PROJECT_TEXT_LOCK:
        kept = _PROJECT_TEXT.get(path)
    if kept and kept[0] == key:
        return kept[1]
    text = path.read_text(encoding="utf-8", errors="replace")
    with _PROJECT_TEXT_LOCK:
        _PROJECT_TEXT[path] = (key, text)
    return text


def _walk_project_documents(root: Path):
    """Bound the client-note search to documents in mapped folders, not code or secrets.

    A client's people appeared in the owner's project notes, while their Feishu
    chat was unreadable to rem (2026-10-16). This follows the inventory's limits,
    with at most 400 documents examined per folder.
    """
    resolved = root.resolve()
    if (not root.is_dir() or root.is_symlink() or resolved == Path.home()
            or resolved in Path.home().parents or len(resolved.parts) < 3):
        return
    excluded = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", ".state"}
    seen = 0
    for current, dirs, files in os.walk(root, followlinks=False):
        depth = len(Path(current).relative_to(root).parts)
        dirs[:] = sorted(d for d in dirs if d not in excluded and not d.startswith(".")
                         and not (Path(current) / d).is_symlink()) if depth < 4 else []
        for name in sorted(files):
            if name.startswith(".") or Path(name).suffix.lower() not in (".md", ".txt"):
                continue
            seen += 1
            if seen > 400:
                return
            if any(word in name.lower() for word in ("secret", "password", "credential", "private", "token")):
                continue
            path = Path(current) / name
            if not path.is_symlink():
                yield path


SCRUBBED = "[secret-shaped text removed by co rem]"


def _mention_excerpt(text: str, pattern: re.Pattern, chars: int) -> tuple[int, str]:
    """Keep the lines around a client's name, rather than sending their whole project file."""
    text = KEY_SHAPES.sub(SCRUBBED, text)
    lines = text.splitlines()
    hits = [(i, len(pattern.findall(line))) for i, line in enumerate(lines) if pattern.search(line)]
    selected = sorted({n for i, _ in hits for n in range(max(0, i - 3), min(len(lines), i + 4))})
    parts, previous = [], -1
    for n in selected:
        if previous >= 0 and n > previous + 1:
            parts.append("...")
        parts.append(lines[n])
        previous = n
    excerpt = "\n".join(parts)
    first = pattern.search(excerpt)
    start = max(0, first.start() - chars // 2) if first and first.end() > chars else 0
    return sum(count for _, count in hits), excerpt[start:start + chars]


def project_mentions(notebook: Notebook, handles: list[str], *, max_files: int = 12,
                     chars: int = 2400) -> tuple[list[dict], str]:
    """Read the owner's record of a subject whose messages rem cannot see.

    A client lead's page found nothing in mail or typed sessions, although the
    owner's delivery notes named them (2026-10-16). Notes are the owner's record,
    never the subject's own messages or proof of their contact details.
    """
    names = [name for handle in handles if (name := handle.strip()) and not is_address(name)
             and len(name) >= (2 if re.search(r"[\u3400-\u9fff]", name) else 4)]
    if not names:
        return [], "project documents: none name the subject (no identifying name supplied)"
    pattern = re.compile("|".join(re.escape(name) for name in dict.fromkeys(names)), re.I)
    opted_in = opted_in_folders(notebook.root)
    roots = {Path(path).expanduser().resolve() for record in notebook.list("projects")
             for path in project_paths(collapse_worktree_paths(notebook.read(record)))
             if Path(path).expanduser().is_dir() and not Path(path).expanduser().is_symlink()
             and not _private_folder(str(Path(path).expanduser().resolve()), opted_in)}
    found, seen, real, skipped = [], set(), {}, []
    for root in sorted(roots):
        documents = _project_documents(root)
        if documents is None:
            skipped.append(str(root))
        for path in documents or ():
            if _private_folder(str(path), opted_in):
                continue
            # Cached names can be deleted or replaced by links while other pages run.
            # A folder resolved once per call: resolving every document was most of
            # this function at 16 workers (2026-10-20).
            if path.parent not in real:
                real[path.parent] = path.parent.resolve() == path.parent
            if path in seen or not real[path.parent] or path.is_symlink() or not path.is_file():
                continue
            seen.add(path)
            text = _project_text(path)
            # One pass of the name pattern over the raw note first: the secret scrub and
            # line split ran on all 17.7M characters of notes for every person, 11.8 s
            # a page; skipping notes that never name them made it 2.0 s (2026-10-20).
            if not pattern.search(text) and not pattern.search(SCRUBBED):
                continue
            count, text = _mention_excerpt(text, pattern, chars)
            if count:
                found.append((count, path, text))
    items = []
    for _, path, text in sorted(found, key=lambda row: (-row[0], str(row[1])))[:max_files]:
        items.append({"role": "project-file", "source": "file:" + str(path), "file": str(path),
                      "snapshot_kind": "local-file", "captured_at": datetime.now(timezone.utc).isoformat(),
                      "timestamp": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                      "timestamp_scope": "File modification time, not the date anything in it happened.",
                      "input_scope": "Excerpts of the owner's own project document around mentions of the subject; "
                                     "written by the owner, not by the subject; a quote here is the owner's record "
                                     "of what someone said, never their own message.",
                      "text": text})
    searched = len(roots) - len(skipped)
    coverage = (f"project documents: {len(found)} file(s) name the subject in {searched} project folder(s) searched; "
                f"excerpts read from {len(items)} file(s)")
    if not found:
        coverage = f"project documents: {searched} project folder(s) searched; none name the subject"
    if skipped:
        # Said by name: a page with no notes from a folder must not read as one the folder never mentions.
        coverage += (f"; skipped {len(skipped)} project folder(s) not listed within "
                     f"{DOCUMENT_LIST_SECONDS:g} seconds: {', '.join(skipped)}")
    return items, coverage


# Where a repository's current line is, in the order it is looked for.
CURRENT_REFS = ("origin/HEAD", "origin/main", "origin/master", "main", "master")
# A checkout whose HEAD is this much older than the newest session is not what is being worked on.
STALE_CHECKOUT_DAYS = 14


def _git(path: str, *args: str) -> str:
    import subprocess
    try:
        done = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _version_at(path: str, ref: str) -> str:
    for name, pattern in (("pyproject.toml", r'(?m)^version\s*=\s*"([^"]+)"'),
                          ("package.json", r'"version"\s*:\s*"([^"]+)"')):
        found = re.search(pattern, _git(path, "show", f"{ref}:{name}"))
        if found:
            return f"{found[1]} ({name})"
    return ""


def checkout_state(path: str, newest_session: str = "") -> str:
    """Which branch a checkout is on, how old its HEAD is, and where the project's current line is (#1982).

    After #1965 a project page read the main checkout, which on the owner's
    machine was on an August branch: the page said 1.8.0a3 the week 1.9.0a3
    shipped. The working tree is one branch's state; the version and state
    come from origin/main (else main, else the most recently committed branch),
    and a HEAD weeks older than the project's newest session is named as stale.
    """
    if not is_repository(path):
        return ""
    head = _git(path, "log", "-1", "--format=%cI", "HEAD")
    if not head:
        return ""
    branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD") or "detached"
    ref = next((r for r in CURRENT_REFS if _git(path, "rev-parse", "--verify", "--quiet", r + "^{commit}")), "") \
        or _git(path, "for-each-ref", "--sort=-committerdate", "--count=1", "--format=%(refname:short)", "refs/heads")
    lines = [f"Checkout {path}: branch {branch}, HEAD committed {head[:10]}."]
    # 2026-10-21 spot check: `Repository: Unknown` beside a repo with a GitHub remote.
    remote = _git(path, "remote", "get-url", "origin")
    if remote:
        lines.append(f"Remote origin: {re.sub(r'://[^/@]+@', '://', remote)}.")
    line_date = _git(path, "log", "-1", "--format=%cI", ref) if ref else ""
    if ref and line_date:
        version = _version_at(path, ref)
        lines.append(f"The project's current line is {ref}, last committed {line_date[:10]}"
                     + (f"; version {version} there." if version else "."))
    newest = newest_session[:10]
    if newest and re.fullmatch(r"\d{4}-\d{2}-\d{2}", newest):
        # Dates only: git writes UTC as `Z`, which Python 3.10's fromisoformat refuses.
        behind = (datetime.fromisoformat(newest).date() - datetime.fromisoformat(head[:10]).date()).days
        if behind > STALE_CHECKOUT_DAYS:
            lines.append(f"This checkout's HEAD is {behind} days older than the newest session ({newest}): its "
                         f"files are not the project's current state. Take the version and state from "
                         f"{ref or 'the newest session'}, not from files read in this checkout.")
    return " ".join(lines)


def _newest_session(root: Path, record: str, page: str) -> str:
    from .project_material import page_state
    seen = re.findall(r"(?m)^- Last seen: (\d{4}-\d{2}-\d{2})", page)
    return max([*seen, str(page_state(root, record).get("last_activity") or "")[:10]])


def _patient(call, *args, attempts: int = 5):
    """One transient timeout must not end a ten-minute gather.

    The owner's first investigation died on the 300th body fetch with a
    ReadTimeout from Graph -- one slow response, and everything gathered
    before it was thrown away. Retried with a short backoff; a provider that
    is really down still fails, after four tries rather than one.
    """
    import time
    for attempt in range(attempts):
        try:
            return call(*args)
        except Exception as error:  # noqa: BLE001 -- the providers raise their own timeout types
            name = type(error).__name__.lower()
            # Graph's HTTP 429 lost UNSW's page on a 16-worker init (2026-10-08): throttling waits, it does not fail.
            throttled = getattr(error, "status", None) == 429 or "HTTP 429" in str(error)
            # A Gmail 500 on 2026-10-20 cost a 41-minute whole-page retry.
            transient = (throttled or error_status(error) in SERVER_ERRORS
                         or any(part in name for part in ("timeout", "connecterror", "connectionerror"))
                         or "timed out" in str(error).lower())
            if not transient or attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt * (5 if throttled else 1))


def _mail_body(client, message_id: str, kind: str = "", root: Path | None = None) -> str:
    if root is not None:
        # Already kept (the first-run archive, or a background backfill): read
        # it from disk instead of asking the provider again.
        from .mail_archive import message_path, observed_message_path
        for path in (message_path(root, kind, message_id), observed_message_path(root, kind, message_id)):
            body = read_json(path, {}).get("body") if path.is_file() else None
            if isinstance(body, str):
                return body
    with _fetch_slot(kind):
        return read_mail(partial(_patient, client.get_email_body), message_id, provider=kind, root=root)


def _ledger_pieces(intervals: list, window) -> list[tuple]:
    """Each interval cut by the header ledger's window: (begin, finish, True) inside it, False outside (#3693)."""
    if not window:
        return [(begin, finish, False) for begin, finish in intervals]
    low, high = window
    pieces = []
    for begin, finish in intervals:
        pieces += [(begin, min(finish, low), False), (max(begin, low), min(finish, high), True),
                   (max(begin, high), finish, False)]
    return [piece for piece in pieces if piece[0] < piece[1]]


def _ledger_match(row: dict, handles: list[str], emails: list[str], domains: list[str], mine: set) -> bool:
    """What the server search would have returned, decided on a listed header. An org keeps every row for
    org_mail to decide; an address matches a participant; a chat contact's name (a page with a wxid) matches a
    sender's or recipient's name as a word, never a word in a subject ("AF" is in "After" and "staff")."""
    if domains:
        return True
    if emails:
        return bool(set(emails) & set(participants(row)))
    if any(handle.startswith("wxid_") for handle in handles):
        people = " ".join(str(row.get(key, "")) for key in ("from", "to", "cc")).lower()
        return any(re.search(rf"(?<!\w){re.escape(handle)}(?!\w)", people) for handle in handles
                   if not handle.startswith("wxid_"))
    return _matches(row, handles, mine)


def _matches(row: dict, handles: list[str], mine: set) -> bool:
    haystack = " ".join([correspondent(row, mine), str(row.get("from", "")), str(row.get("to", "")),
                         str(row.get("subject", ""))]).lower()
    return any(handle in haystack for handle in handles)


def _server_term(kind: str, domain: str) -> str:
    """What each mail server is asked for an organisation's domain.

    Gmail's from:/to:/cc: take a bare domain. Graph's KQL `participants:` does
    not: `participants:unsw.edu.au` answers HTTP 500, which made every org
    investigation in 1.9.0a3 fail (#1981), while `participants:unsw` answers.
    The label is looser; `_matches` keeps only mail on the domain itself.
    """
    from .org_map import organisation
    # 2026-10-20: participants:mail returned 352 rows and gathering took 816 s
    # for four quotes. Search the organisation, not a sending subdomain.
    return organisation(domain).split(".")[0] if kind == "outlook" else domain


def gather(subject: str, handles: list[str], *, days: int, clients: dict, subscriptions: dict,
           progress=None, attachments_dir: Path | None = None,
           sent_only: bool = False, mail_skipped: str = "", stage_progress=None,
           quick: bool = False, archive_root: Path | None = None,
           record: str = "", mail_filter=None, lock_held=False) -> tuple[list[dict], list[str]]:
    """Everything every source holds about the subject, oldest first, plus what was searched.

    `sent_only` is the owner's own page: every message in a mailbox involves
    the owner, so "mail about the owner" is the whole mailbox. What the owner
    wrote is what describes them; what others sent them describes the others.
    """
    from .mail_archive import header_rows, header_window
    handles = [h.strip().lower() for h in handles if h.strip()]
    if days < 1 or not handles:
        raise RemError("Investigation needs a positive day window and at least one subject handle")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    items, coverage = [], []
    mailbox_addresses = {kind: {a.lower() for a in client.my_addresses()} for kind, client in clients.items()}
    own_addresses = set().union(*mailbox_addresses.values())
    # An org is its domain: "unsw.edu.au" or "@unsw.edu.au" on the page. Only
    # for org pages -- a person's "rowan.ashdown" alias is shaped like a domain too.
    domains = sorted({match[1] for h in handles if (match := DOMAIN_HANDLE.match(h))}) \
        if record.startswith("orgs/") else []
    left_out, archived_left_out = set(), {}
    notices = notice_addresses(archive_root) if domains and archive_root is not None else set()
    known = known_addresses(archive_root) if domains and archive_root is not None else set()
    archived = None
    if archive_root is not None and record.startswith("people/"):
        from .mail_archive import person_material
        archived = person_material(archive_root, record, handles=handles)
    elif archive_root is not None and domains:
        from .mail_archive import domain_material
        archived = domain_material(archive_root, domains, contact_addresses=[h for h in handles if is_address(h)],
                                   include_observed=True, left_out=archived_left_out)
    elif archive_root is not None and record.startswith('knowledge/'):
        from .mail_archive import topic_material
        archived = topic_material(archive_root, handles)
    cached_by_provider, cached_start, cached_end = archived if archived else ({}, None, None)
    # Count exclusions through the same date and subscription checks as kept mail.
    for (kind, native), when in archived_left_out.items() if archived else []:
        cached_by_provider.setdefault(kind, []).append({
            'timestamp': when, '_mail_id': native, '_org_excluded': True})
    # A mailbox the user unsubscribed after init stays out, archive or not.
    cached_by_provider = {kind: rows for kind, rows in cached_by_provider.items()
                          if not subscriptions.get(kind, {}).get("unsubscribed")}
    covered_kinds = set()
    # Only a finished archive covers its window. An unfinished one is read for
    # the bodies it holds and the mailbox is still listed, but nothing saved is
    # fetched again: 2,693 of 3,152 were saved and went unread (#2042).
    complete, share = True, ""
    complete_kinds = set(cached_by_provider)
    if archived and archive_root is not None:
        from .files import read_json, state_path
        from .mail_archive import saved_share
        manifest = read_json(state_path(archive_root, "mail/archive.json"), {})
        own_addresses.update(address.casefold() for address in manifest.get("owner_addresses", []))
        complete = manifest.get("phase") == "complete"
        complete_kinds = set(manifest.get("providers", [])) if complete else set()
        if not complete:
            on_disk, target = saved_share(archive_root, manifest)
            share = f" ({on_disk:,} of {target:,} bodies saved so far)"
    for kind in dict.fromkeys([*clients, *cached_by_provider]):
        client = clients.get(kind)
        mine = mailbox_addresses.get(kind, set())
        if sent_only:
            # Each mailbox knows only its own login. The owner's other addresses
            # are the owner too, not correspondents to search the server for: a
            # first `investigate me` searched for them and found 6 of ~150 mails.
            mine |= {h for h in handles if is_address(h)}
        own_addresses.update(mine)
        local, undated, seen = [], 0, set()
        for item in cached_by_provider.get(kind, []):
            # A saved mail with an unreadable date is that mail's gap, not the
            # run's: one naive Gmail Date stopped `investigate me` (#2013).
            try:
                when = timestamp(item["timestamp"])
            except RemError:
                undated += 1
                continue
            if not start <= when < end:
                continue
            if item.get('_org_excluded'):
                left_out.add((kind, item['_mail_id']))
            elif not sent_only or _address(item.get('speaker', '')) in mine or item['role'] == 'user':
                seen.add(item['_mail_id'])
                headers = {**item.get('participants', {'from': item.get('speaker', '')}), 'subject': item.get('subject', '')}
                if mail_filter and not mail_filter(headers, item['text']):
                    continue
                local.append({**item, 'role': 'user'} if sent_only else item)
        if undated:
            coverage.append(f"{kind}: {undated} saved message(s) skipped for an unreadable date")
        items.extend(local)
        attached, gone = 0, []

        # A mail deleted or moved since it was listed is that mail's gap, never the page's: one Graph 404 ended
        # 16 turns in a row on 2026-11-12, and parking the page "until it changes" could last for ever (#3101).
        # A body REM saved is read from the archive first (_mail_body); otherwise the mail is left out and said.
        def attachment_metadata(message_id: str) -> list[dict]:
            try:
                with _fetch_slot(kind):
                    return read_mail(partial(_patient, client.list_attachments), message_id,
                                     provider=kind, root=archive_root, operation='attachments')
            except MissingMail:
                if message_id not in gone:
                    gone.append(message_id)
                return []

        def fetch_body(message_id: str) -> str | None:
            try:
                return _mail_body(client, message_id, kind=kind, root=archive_root)
            except MissingMail:
                if message_id not in gone:
                    gone.append(message_id)
                return None

        def add_attachments(message_id: str, sender: str, stamp: str, subject: str, scope: str = "",
                            metadata=None) -> None:
            nonlocal attached
            if attachments_dir is None or not hasattr(client, "list_attachments"):
                return
            if metadata is None:
                metadata = attachment_metadata(message_id)
            if not metadata:
                return
            attached += len(metadata)
            short = hashlib.sha256(message_id.encode()).hexdigest()[:12]
            items.append({"role": "attachments-index", "speaker": sender, "timestamp": stamp,
                          "subject": subject, "attachments": metadata,
                          "reference": f"{kind}:{message_id}",
                          "source": f"investigation:attachments-index:{kind}:{short}",
                          "text": json.dumps({"mail_id": message_id, "provider": kind,
                                              "attachments": metadata}, ensure_ascii=False),
                          **({"relationship_scope": scope} if scope else {})})

        intervals = [(start, end)]
        if archived and kind in cached_by_provider and kind in complete_kinds:
            intervals = ([(start, min(end, cached_start))] if start < cached_start else [])
            intervals += ([(max(start, cached_end), end)] if cached_end < end else [])
            intervals = [(begin, finish) for begin, finish in intervals if begin < finish]
        if archived and kind in cached_by_provider:
            covered_kinds.add(kind)
        hit, taken = [], set(seen)
        searched = f"{len(local)} loaded from private mail archive{share}"
        if client is None:
            if intervals:
                coverage.append(f"{kind}: {searched}; {len(intervals)} uncovered interval(s), provider unavailable")
            else:
                coverage.append(f"{kind}: {searched}; requested body interval covered by local archive; "
                                "attachment metadata unavailable without provider")
            continue
        if attachments_dir is not None and hasattr(client, "list_attachments") and local:
            if stage_progress:
                stage_progress(f"listing {kind} attachments", 0, len(local))
            with ThreadPoolExecutor(max_workers=10) as pool:
                metadata = pool.map(attachment_metadata, (item["_mail_id"] for item in local))
                for item, listed in zip(local, metadata):
                    add_attachments(item["_mail_id"], item["speaker"], item["timestamp"], item.get("subject", ""),
                                    item.get("relationship_scope", ""), listed)
        # Only a whole address goes to the server: a page line with prose or a
        # citation in it made Gmail match 677 unrelated mails (#1954). A bare
        # domain is not an address; org pages search it through `domains` above.
        emails = sorted({h.strip() for h in handles if is_address(h) and h not in mine})
        unavailable = None
        if stage_progress and intervals:
            stage_progress(f"searching {kind} mail")
        # Inside the header ledger the collect already listed this mailbox: match there, ask the server for the rest.
        ledger = header_window(archive_root, kind) if archive_root is not None and not record.startswith('knowledge/') else None
        listed_locally = matched_locally = 0
        for begin, finish, from_ledger in _ledger_pieces(intervals, ledger):
            if from_ledger:
                listed = header_rows(archive_root, kind, begin, finish)
                rows = [row for row in listed if _ledger_match(row, handles, emails, domains, mine)]
                listed_locally, matched_locally = listed_locally + len(listed), matched_locally + len(rows)
            elif record.startswith('knowledge/') and hasattr(client, 'list_search'):
                terms = ['"' + handle.replace('"', '') + '"' for handle in handles]
                rows = [row for term in terms for row in (_patient(client.list_search, term, TOPIC_RESULTS) or [])
                        if start <= timestamp(str(row['date'])) < end]
                searched += f"; searched mail text for {', '.join(terms)}; bounded to {TOPIC_RESULTS} results per alias"
            elif domains and hasattr(client, "list_with"):
                # One server query per domain rather than every header in the
                # window. The server may match loosely; the handles still decide
                # what is kept. A university's mail runs past list_with's
                # 1,000-row default.
                terms = list(dict.fromkeys([_server_term(kind, domain) for domain in domains] + emails))
                try:
                    rows = [r for term in terms
                            for r in (_patient(partial(client.list_with, max_results=DOMAIN_RESULTS),
                                               term, begin.isoformat(), finish.isoformat()) or [])]
                except ProviderCredentialError as error:
                    # One mailbox failing is that mailbox's gap, not the page's:
                    # a Graph 500 used to end the whole investigation before
                    # Gmail was asked (#1981). Auth failures still stop the run.
                    if error.code != "provider_unavailable":
                        raise
                    unavailable = f"server search failed (HTTP {error.status or '?'})"
                    break
                searched += f"; searched on the server for {', '.join(terms)}"
            elif emails and hasattr(client, "list_with"):
                # A verified address is server-searchable; the local archive
                # supplies the older interval so only gaps need a query.
                rows = [r for address in emails
                        for r in (_patient(client.list_with, address, begin.isoformat(), finish.isoformat()) or [])]
                searched += f"; searched on the server for {', '.join(emails)}"
            elif record.startswith("people/") and any(h.startswith("wxid_") for h in handles):
                # 2026-12-08: a WeChat contact has a wxid and a display name ("AF",
                # "Alicia"), no address. Scanning every header of the mailbox to match
                # that name ran each of them into the 10-minute deadline: one night
                # parked 35 such pages and finished no investigation. A chat contact's
                # name is not an address; their mail is found once an address is known.
                # A person mapped from mail by name alone still scans, as before.
                rows = []
                searched += "; no address on the page, so the mailbox was not scanned"
            else:
                rows, cursor = [], begin
                while cursor < finish:
                    stop = min(cursor + timedelta(days=7), finish)
                    rows += _patient(_list_all, client, cursor, stop)
                    if progress:
                        progress(kind, stop, len(rows))
                    cursor = stop
                if not domains:
                    rows = [r for r in rows if _matches(r, handles, mine)]
                searched += f"; scanned {len(rows)} candidate mails"
            for row in rows:
                if domains and not org_mail(row, domains, own_addresses, notices, known, set(emails)):
                    if on_domains(row, domains):
                        left_out.add((kind, row['id']))
                    continue
                if row["id"] not in taken and (not sent_only or _address(row["from"]) in mine):
                    taken.add(row["id"])
                    hit.append(row)
        if ledger:
            searched += f"; matched {matched_locally} of {listed_locally} listed headers locally"
        if unavailable:
            coverage.append(f"{kind}: {searched}; {unavailable}; not searched")
            continue
        if progress:
            progress(kind, end, len(local) + len(hit))
        if sent_only:
            searched += ", kept the owner's own sent mail"
        mail_to_read = sorted(hit, key=lambda r: str(r["date"]))
        if stage_progress and mail_to_read:
            # Named before the bodies are asked for: the first ten used to be counted as the search.
            stage_progress(f"gathering {kind} mail", 0, len(mail_to_read))
        with ThreadPoolExecutor(max_workers=min(len(mail_to_read) or 1, 20)) as pool:
            bodies = pool.map(fetch_body, (row["id"] for row in mail_to_read))
            for number, (r, body) in enumerate(zip(mail_to_read, bodies), 1):
                if body is None:
                    continue
                provenance = {}
                if archive_root is not None:
                    from .mail_archive import retain_message
                    saved = retain_message(archive_root, kind, r, body, fetched_at=datetime.now(timezone.utc).isoformat(),
                                           **({"lock_held": True} if lock_held else {}))
                    body = saved["body"]
                    provenance = {key: saved[key] for key in ("input_scope", "retained_at", "body_format") if saved.get(key)}
                    if saved.get("fetched_at"):
                        provenance["captured_at"] = saved["fetched_at"]
                    r = {**r, **{key: saved[key] if key in saved else r.get(key)
                                for key in ("date", "from", "to", "cc", "subject")}}
                head, _, rest = body.partition("--- Email Body ---")
                body = head + "--- Email Body ---" + strip_noise(strip_quoted(rest)) if rest else strip_noise(strip_quoted(body))
                if record.startswith('knowledge/') and not any(h in (body + ' ' + r.get('subject', '')).lower() for h in handles):
                    continue
                # Filter before creating evidence or reading attachments: unrelated owner mail stays private.
                if mail_filter and not mail_filter(r, body):
                    continue
                own = _address(r["from"]) in mine or "@" not in _address(r["from"])
                short = hashlib.sha256(r["id"].encode()).hexdigest()[:12]
                scope = RELATED_ORG_SCOPE if domains and not org_member(r, domains, own_addresses) else ""
                thread = r.get("thread_id") or r.get("thread") or ""
                items.append({"role": "user" if own else "other", "speaker": r["from"],
                              "text": body, "timestamp": str(r["date"]),
                              "participants": {key: r.get(key) or ([] if key in ("to", "cc") else "")
                                               for key in ("from", "to", "cc")},
                              "subject": r.get("subject", ""), "source": f"{kind}:{short}",
                              **provenance,
                              **({"thread": f"mail:{kind}:{thread}"} if thread else {}),
                              **({"relationship_scope": scope} if scope else {})})
                add_attachments(r["id"], r["from"], str(r["date"]), r.get("subject", ""), scope)
                if stage_progress and (number % 10 == 0 or number == len(mail_to_read)):
                    stage_progress(f"gathering {kind} mail", number, len(mail_to_read))
        if gone:
            coverage.append(f"{kind}: {len(gone)} message(s) skipped: {fetch_stalls.PHRASES['not_found']}")
            coverage.append(f"{kind}: missing message IDs: {', '.join(sorted(gone))}")
        coverage.append(f"{kind} ({', '.join(sorted(mine))}): {searched} over {days} days, "
                        f"{len(local) + len(hit)} matched, {len(local) + len(mail_to_read) - len(gone)} bodies read"
                        + (f", {len(local)} of them from the private mail archive" if local else "")
                        + f", {attached} attachments indexed")
    for kind in ("outlook", "gmail"):
        if kind not in clients and kind not in covered_kinds:
            # Say it. A mailbox left out used to vanish from coverage, so the model
            # and the reader could not tell "no mail with this person" from "not asked".
            # A mailbox left out on purpose says why; "not connected" sent a user
            # to log in again for a project page that simply does not read mail.
            why = (mail_skipped or ("unsubscribed by the user" if subscriptions.get(kind, {}).get("unsubscribed")
                   else f"not connected (co auth {'google' if kind == 'gmail' else 'microsoft'})"))
            coverage.append(f"{kind}: {why}; not searched")
    if domains:
        coverage.append(f"{len(left_out)} notice or owner-only messages on the domain left out")
    from .chat import CHAT_KINDS, _one_to_one, collect_chat, wechat_window
    for name, sub in subscriptions.items():
        chat = sub.get("kind") in CHAT_KINDS
        if sub.get("kind") not in KINDS and not chat:
            continue
        if chat and not sub.get("chats"):
            # Chats are read only when the user named them (a linked device sees
            # every group the number is in); none named is a choice, said so.
            coverage.append(f"{name}: no chats chosen, not searched")
            continue
        if sub.get("enabled") is False:
            coverage.append(f"{name}: disabled, not searched")
            continue
        if sub.get("kind") == "wechat":
            if not sub.get("consented"):
                coverage.append(f"{name}: not authorized, not searched")
                continue
            owner = sent_only or bool(own_addresses.intersection(handles))
            direct = set(handles) if record.startswith("people/") and not owner else None
            try:
                window = wechat_window(sub, start, handles=direct)
            except (RemError, OSError) as error:
                coverage.append(f"{name}: unreadable ({error})")
                continue
            picked = [item for item in window if (item["role"] == "user" if owner else
                      (direct is not None and _one_to_one(item["correspondent"]))
                      or any(handle in " ".join(item[key] for key in ("text", "speaker", "correspondent")).lower()
                             for handle in handles))]
            items += picked
            coverage.append(f"{name}: {len(window)} messages in authorized window, {len(picked)} read")
            continue
        if not Path(sub.get("root", "")).is_dir():
            coverage.append(f"{name}: source directory unavailable, not searched")
            continue
        session_start = start if chat else max(start, end - timedelta(days=SESSION_WIDEST_DAYS))
        if session_start > start:
            coverage.append(f"{name}: sessions read from {session_start.date()}; "
                            f"REM keeps a {SESSION_WIDEST_DAYS}-day session window")
        scoped = {**sub, "enabled": True, "consented": True, "since": session_start.isoformat()}
        scanned, picked = 0, []
        is_owner = bool(own_addresses.intersection(handles))
        opted_in = opted_in_folders(archive_root)
        read = collect_chat if chat else collect

        def related(item):
            # A diary folder is never read for any page unless the owner opted it in by
            # having its project page written (project_pages.private); its lines reached
            # the owner's page as hotel bookings and a friend's address (2026-10-21).
            if not chat and _private_folder(item.get("project") or item.get("cwd") or "", opted_in):
                return False
            # A chat line says who said it; mail's rule for the owner applies:
            # what the owner wrote describes them, the whole chat does not.
            # sent_only is the owner's page even when no mailbox is connected
            # to tell us their addresses; a chat knows which lines are theirs.
            if is_owner or (chat and sent_only):
                return not chat or item["role"] == "user"
            said = item["text"] + " " + item.get("project", "")
            if chat:
                said += " " + item.get("speaker", "") + " " + item.get("correspondent", "")
            return any(h in said.lower() for h in handles)
        try:
            missing = set()
            window, unfamiliar = _window_items(read, scoped, f"{name} {'chats' if chat else 'sessions'}",
                                               stage_progress, archive_root, missing=missing)
            if missing:
                coverage.append(f"{name}: {len(missing)} vanished session file(s) skipped during read")
            scanned, picked = len(window), [i for i in window if related(i)]
            if unfamiliar:
                coverage.append(f"{name}: {unfamiliar} user-slot message(s) in an unfamiliar format were not read")
        except RemError as error:
            coverage.append(f"{name}: unreadable ({error})")
        related = len(picked)
        if record.startswith("projects/") and not chat:
            picked, withheld = _project_session_inputs(window, picked, subject)
            if withheld:
                coverage.append(f"{name}: {withheld} unnamed follow-up(s) withheld: earlier user input "
                                "in the same session used another project folder")
        legacy = sum(bool(item.get("timestamp_scope")) for item in picked)
        if legacy:
            coverage.append(f"{name}: {legacy} related legacy message(s) have only a session-start date; "
                            "individual message times were not recorded")
        coverage.append(f"{name}: {scanned} messages in window, {related} related to subject, "
                        f"{len(picked)} read"
                        + (" (account owner's own messages)" if is_owner or (chat and sent_only)
                           else " (handle, sender or chat match)" if chat else " (handle or project match)"))
        items += picked
    items.sort(key=lambda i: i["timestamp"])
    if archive_root is not None:
        from .mail_archive import mail_metadata
        threads = {f"{row['source']}:{hashlib.sha256(row['id'].encode()).hexdigest()[:12]}":
                   f"mail:{row['source']}:{row['thread']}" if row.get("thread") else ""
                   for row in mail_metadata(archive_root)}
        for item in items:
            if item.get("source") in threads:
                item.pop("thread", None)
                if threads[item["source"]]:
                    item["thread"] = threads[item["source"]]
    for item in items:
        item.pop("_mail_id", None)
    return items, coverage


def _project_session_inputs(window: list[dict], picked: list[dict], subject: str) -> tuple[list[dict], int]:
    """Withhold unnamed follow-ups after the same session used another project folder."""
    sessions = {}
    for item in window:
        source = str(item.get("source", ""))
        if item.get("role") == "user" and parse_session_source(source):
            sessions.setdefault(source.rpartition(":")[0], []).append(item)
    named = re.compile(rf"(?<!\w){re.escape(subject.strip())}(?!\w)", re.IGNORECASE)
    kept = []
    for item in picked:
        source = str(item.get("source", ""))
        parsed = parse_session_source(source)
        session = source.rpartition(":")[0]
        crossed = parsed is not None and any(
            parse_session_source(row["source"])[2] < parsed[2]
            and row.get("project") and row.get("project") != item.get("project")
            for row in sessions.get(session, []))
        if not crossed or named.search(item.get("text", "")):
            kept.append(item)
    return kept, len(picked) - len(kept)


# Share non-persisted windows within one run. Real notebook investigations use
# the disk-backed session window below and check for changed files on each call.
_WINDOWS: dict = {}
_WINDOWS_LOCK = threading.Lock()
SESSION_REUSE_SECONDS = 600


def _window_items(read, scoped: dict, label: str, stage_progress=None,
                  archive_root: Path | None = None, missing: set | None = None) -> tuple[list[dict], int]:
    """All items `read` returns for `scoped`; one thread reads, the others wait for it."""
    missing = missing if missing is not None else set()
    if read is collect and archive_root is not None:
        with _WINDOWS_LOCK:
            return _session_window(scoped, label, stage_progress, archive_root, missing=missing)
    key = (read, json.dumps({**scoped, "since": scoped["since"][:10]}, sort_keys=True, default=str))
    with _WINDOWS_LOCK:
        kept = _WINDOWS.get(key)
        if kept and time.monotonic() - kept[0] < SESSION_REUSE_SECONDS:
            missing.update(kept[2])
            return kept[1]
        items, cursor, told, unfamiliar = [], {}, 0, 0
        while True:
            # This is a full-window gather, not a model input batch. Tiny batches
            # repeatedly re-hash large rollout prefixes while retaining the same
            # eventual window in memory.
            batch = read(scoped, cursor, 4_000, 20_000_000)
            items.extend(batch.items)
            unfamiliar += getattr(batch, 'unrecognised', 0)
            missing.update(getattr(batch, "missing_files", []))
            if batch.progress == cursor:
                break
            cursor = batch.progress
            # The count goes in the line itself: the CLI prints a count only
            # beside a total, and sessions have none, so a real run printed
            # 24 identical lines. A batch that added nothing is not news.
            if stage_progress and len(items) > told:
                told = len(items)
                stage_progress(f"gathering {label}: {told:,} scanned", told)
        result = items, unfamiliar
        _WINDOWS[key] = (time.monotonic(), result, sorted(missing))
        return result


SESSION_WINDOW_VERSION = 2  # Bump when source.collect changes which messages it accepts.
# A first run is hours long; re-verifying every rollout each ten minutes held all
# its workers behind one three-minute scan. Half an hour stale is fine for it.
SESSION_MEMO_SECONDS = 1800
# How much of the store one batch walks before the window is saved (11-16).
WINDOW_SCAN_BYTES = 512_000_000


def _migrate_session_window(saved: dict, kind: str, *, root: Path) -> dict:
    """v1 -> v2 excludes Codex exec prompts as subagent messages; checkpoints stay valid."""
    from urllib.parse import unquote, urlsplit
    from .source import _read_rollout

    # 2026-10-20: a full session-window rebuild took ~42 s even at one worker.
    # Only each referenced file's metadata changed how its cached items are accepted.
    dropped, missing = set(), set(saved.get("missing_files", []))
    for reference in dict.fromkeys(item["reference"] for item in saved["items"]):
        path = Path(unquote(urlsplit(reference).path))
        with _read_rollout(path, {}, kind) as (handle, meta, _, _digest):
            if handle is None:
                missing.add(path.relative_to(root).as_posix())
            elif meta.get("subagent") or meta.get("skip"):
                dropped.add(reference)
    return {**saved, "version": SESSION_WINDOW_VERSION,
            **({"missing_files": sorted(missing)} if missing else {}),
            "items": [item for item in saved["items"] if item["reference"] not in dropped]}


def warm_session_windows(root: Path, subscriptions: dict) -> None:
    """Scan the session stores once, before page workers start.

    Every worker's first gather waited on _WINDOWS_LOCK behind this scan, and
    each page counted the wait as its own gathering (2026-10-20). A spawned
    warm-up has its own interpreter; later gathers reuse the on-disk window.
    """
    since = (datetime.now(timezone.utc) - timedelta(days=SESSION_WIDEST_DAYS)).isoformat()
    for name, sub in subscriptions.items():
        if sub.get("kind") not in KINDS or sub.get("enabled") is False or not Path(sub.get("root", "")).is_dir():
            continue
        scoped = {**sub, "enabled": True, "consented": True, "since": since}
        read_session_window(_window_items, collect, scoped, f"{name} sessions", None, root)


def read_session_window(read, *args):
    """Keep the warmer's existing source-level parse guard for the shared pass too."""
    try:
        return read(*args)
    except RemError:
        return None  # each page's gather reports an unreadable store in its coverage


def session_window_cache(root: Path, scoped: dict) -> tuple[str, Path]:
    identity = json.dumps({key: value for key, value in scoped.items() if key != "since"},
                          sort_keys=True, default=str)
    path = state_path(root, f"session-windows/{hashlib.sha256(identity.encode()).hexdigest()[:16]}.json")
    return identity, path


def _session_window(scoped: dict, label: str, stage_progress, root: Path, *, missing: set | None = None) -> tuple[list[dict], int]:
    """Reuse typed session messages across CLI runs; collect reads only changed files.

    Within one run the window is kept in memory for SESSION_MEMO_SECONDS: even
    unchanged, collect re-hashes every rollout's prefix to catch a rewrite, about
    three minutes on the owner's Mac, and each of a 16-worker init's people paid
    it in turn under the lock (1.9.1b3: 350 of a 363-second gather).
    """
    missing = missing if missing is not None else set()
    identity, cache_path = session_window_cache(root, scoped)
    memo = ("session-window", str(root), identity)
    kept = _WINDOWS.get(memo)
    if kept and time.monotonic() - kept[0] < SESSION_MEMO_SECONDS and kept[1] <= timestamp(scoped["since"]):
        missing.update(kept[4])
        since = timestamp(scoped["since"])
        return [item for item in kept[2] if timestamp(item["timestamp"]) >= since], kept[3]
    # Built once over the widest window any page asks for: a 180-day person and a
    # 730-day org alternating each threw the other's window away and re-scanned
    # behind the lock (1.9.1b4 first run, people stuck 400+ seconds).
    requested = timestamp(scoped["since"])
    widest = min(requested, datetime.now(timezone.utc) - timedelta(days=SESSION_WIDEST_DAYS))
    scoped = {**scoped, "since": widest.isoformat()}
    saved = read_json(cache_path, {})
    since = timestamp(scoped["since"])
    if (saved.get("version") not in (1, SESSION_WINDOW_VERSION) or saved.get("subscription") != identity
            or timestamp(saved["since"]) > since):
        saved = {"version": SESSION_WINDOW_VERSION, "subscription": identity, "since": scoped["since"],
                 "items": [], "progress": {}, "unfamiliar": 0}
    kept = _without_vanished_rollouts(saved, Path(scoped["root"]))
    pruned, saved = kept is not saved, kept
    if saved["version"] == 1:
        saved = _migrate_session_window(saved, scoped.get("kind", "codex"), root=Path(scoped["root"]))
        write_json(cache_path, saved)
    items, cursor = saved["items"], saved["progress"]
    unfamiliar, told = saved["unfamiliar"], len(items)
    earlier_missing = set(saved.pop("missing_files", []))
    missing.update(name for name in earlier_missing if not (Path(scoped["root"]) / name).is_file())
    written = saved["progress"] if cache_path.is_file() and missing == earlier_missing and not pruned else None
    while True:
        batch = collect({**scoped, "since": saved["since"]}, cursor, 4_000, 20_000_000, scan_bytes=WINDOW_SCAN_BYTES)
        items.extend(batch.items)
        unfamiliar += batch.unrecognised
        missing.update(batch.missing_files)
        if stage_progress and len(items) > told:
            told = len(items)
            stage_progress(f"gathering {label}: {told:,} scanned", told)
        done, cursor = batch.progress == cursor, batch.progress
        if written != cursor:
            # Saved batch by batch: a build ended by next's deadline used to save nothing,
            # so the next call read the same gigabytes and was ended at the same place.
            write_json(cache_path, {**saved, "items": items, "progress": cursor, "unfamiliar": unfamiliar,
                                    **({"missing_files": sorted(missing)} if missing else {})})
            written = cursor
        if done:
            break
    _WINDOWS[memo] = (time.monotonic(), timestamp(saved["since"]), items, unfamiliar, sorted(missing))
    if timestamp(saved["since"]) < requested:
        items = [item for item in items if timestamp(item["timestamp"]) >= requested]
    return items, unfamiliar


def _without_vanished_rollouts(saved: dict, root: Path) -> dict:
    """The window without what a rollout that no longer exists gave it; one Codex compressed is followed.

    Any rollout no longer a plain file used to discard the whole window, and Codex
    compresses old sessions in place: from the first one compressed, every page
    read the whole store again, on every call (11-16: 6.7 GB, past the deadline).
    The messages of a compressed rollout are the same bytes at the same offsets."""
    from .source import COMPRESSED
    moved, gone = {}, set()
    for name in saved["progress"]:
        plain = root / name
        if plain.is_file():
            continue
        packed = plain.with_name(plain.name + COMPRESSED)
        if packed.is_file():
            moved[plain.as_uri()] = packed.as_uri()
        else:
            gone.add(name)
    if not moved and not gone:
        return saved
    lost = {(root / name).as_uri() for name in gone} | {(root / (name + COMPRESSED)).as_uri() for name in gone}
    items = [{**item, "reference": moved.get(item.get("reference"), item.get("reference"))}
             for item in saved["items"] if item.get("reference") not in lost]
    progress = {name: entry for name, entry in saved["progress"].items() if name not in gone}
    return {**saved, "items": items, "progress": progress}


SEARCH_RESULTS = 20


def mail_search(clients: dict, root: Path, known: set | None = None):
    """Read-only mail searches the model may ask for after its first turn (2026-10-01).

    The owner asked that a gap the gathered mail leaves (how two people met, a
    role) can be searched for. The model can research directly with network
    and read-only CLIs; this optional mail bridge runs requested queries with
    `list_search`, reads up to SEARCH_RESULTS bodies, and returns them in
    the gathered mail's shape and source ids, so they cite like the rest.
    """
    from .mail_archive import retain_message
    from .scan import AUTOMATED_HINT

    def search(queries: list[str]) -> list[dict]:
        found, seen = [], set()
        for query in queries:
            if query.startswith("github:"):
                found += github_search(query)
                continue
            for kind, client in clients.items():
                mine = {a.lower() for a in client.my_addresses()}
                try:
                    rows = _patient(client.list_search, query, 10) or []
                except ProviderCredentialError as error:
                    # A query the provider will not parse is that query's answer, not
                    # the page's end: Graph's 400 on one lead lost a whole Corin pass.
                    if error.status != 400 and error.code != "provider_unavailable":
                        raise
                    found.append({"role": "search-failure", "source": "", "query": query,
                                  "text": f"{kind} refused this search (HTTP {error.status or '?'}); rephrase it"})
                    continue
                for row in rows:
                    if row["id"] in seen or len(found) >= SEARCH_RESULTS:
                        continue
                    seen.add(row["id"])
                    sender = _address(row["from"])
                    if AUTOMATED_HINT.search(sender) or (known is not None and sender not in known
                                                         and sender not in mine and "@" in sender):
                        # A lead's answer is a reply from someone the notebook knows.
                        # The same words in digests and newsletters were 19 of 19
                        # results on one round, and a beehiiv letter and a bulk
                        # founders@ mailout passed the no-reply test (2026-10-10).
                        continue
                    try:
                        body = read_mail(partial(_patient, client.get_email_body), row['id'], provider=kind, root=root)
                    except MissingMail:
                        continue
                    # 2026-10-16 trial: Zia Tanaka's searched citation had no archived body.
                    body = retain_message(root, kind, row, body,
                                          fetched_at=datetime.now(timezone.utc).isoformat())["body"]
                    head, _, rest = body.partition("--- Email Body ---")
                    body = head + "--- Email Body ---" + strip_noise(strip_quoted(rest)) if rest else strip_noise(strip_quoted(body))
                    own = _address(row["from"]) in mine or "@" not in _address(row["from"])
                    found.append({"role": "user" if own else "other", "speaker": row["from"], "text": body,
                                  "timestamp": str(row["date"]), "subject": row.get("subject", ""), "query": query,
                                  "source": f"{kind}:{hashlib.sha256(row['id'].encode()).hexdigest()[:12]}"})
        return found
    return search


GITHUB_QUERY = re.compile(r"^github:([\w.-]+/[\w.-]+)(?:#(\d+)|\s+(.+))$")
GITHUB_FIELDS = "number,title,author,createdAt,state,url"
GITHUB_SOURCE = re.compile(r"github:[\w.-]+/[\w.-]+#\d+")


def github_search(query: str) -> list[dict]:
    """Read-only GitHub lookups a turn asks for, as citable items (2026-10-15).

    Emrys Brandt opened #2443-#2446 on 2026-10-12, as he had promised. A turn
    found them with its own `gh` call and cited the issue URLs, and the next
    repair removed them: the audit reads only supplied originals. Run here,
    they are supplied: `github:owner/repo#2443`, or `github:owner/repo <search>`.
    """
    match = GITHUB_QUERY.match(query.strip())
    if not match:
        return [{"role": "search-failure", "source": "", "query": query,
                 "text": "write github:<owner/repo>#<number> or github:<owner/repo> <search words>"}]
    repo, number, words = match.groups()
    argv = (["gh", "issue", "view", number, "-R", repo, "--json", GITHUB_FIELDS + ",body"] if number else
            ["gh", "search", "issues", "-R", repo, *words.split(), "--limit", "30", "--json",
             GITHUB_FIELDS.replace("createdAt", "createdAt,repository")])
    run = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if run.returncode:
        return [{"role": "search-failure", "source": "", "query": query, "text": f"gh: {run.stderr.strip()[:300]}"}]
    rows = json.loads(run.stdout or "[]")
    return [{"role": "github", "source": f"github:{repo}#{row['number']}", "query": query,
             "speaker": (row.get("author") or {}).get("login", ""), "timestamp": row.get("createdAt", ""),
             "subject": row.get("title", ""),
             "text": f"{row.get('url', '')}\nState: {row.get('state', '')}\nAuthor: "
                     f"{(row.get('author') or {}).get('login', '')}\nCreated: {row.get('createdAt', '')}\n"
                     f"Title: {row.get('title', '')}\n\n{row.get('body') or ''}"[:6000]}
            for row in (rows if isinstance(rows, list) else [rows])]


def retain_cited_github(root: Path, items: list[dict], cited: set[str]) -> None:
    """Kenji's first-run issue citations had no retained original to open (2026-10-16)."""
    for item in items:
        source, body = item.get("source"), item.get("text")
        if (source not in cited or item.get("role") != "github"
                or not isinstance(source, str)
                or not GITHUB_SOURCE.fullmatch(source)
                or not isinstance(body, str)):
            continue
        path = state_path(root, "github-sources/" + hashlib.sha256(source.encode()).hexdigest() + ".json")
        write_json(path, {"source": source, "text": body, "timestamp": item.get("timestamp") or ""})


def github_context(root: Path, source: str) -> dict | None:
    """Read the latest retained issue fetched for a cited page."""
    if not GITHUB_SOURCE.fullmatch(source):
        return None
    path = state_path(root, "github-sources/" + hashlib.sha256(source.encode()).hexdigest() + ".json")
    saved = read_json(path, {})
    body = saved.get("text")
    if saved.get("source") != source or not isinstance(body, str):
        return None
    # Enrich retains discussions with comments; the audit must reach past long issue bodies.
    excerpt = body.strip()[:40_000]
    return {"excerpt": excerpt, "truncated": len(body.strip()) > len(excerpt),
            "time": saved.get("timestamp") or "", "sender": "", "thread": "",
            "source": "github", "input_scope": ""}


def _split_item(item: dict, limit_chars: int, measure=None):
    """Split a long document without losing its text, source or date.

    `measure` is how big a list of parts is; by default its JSON length.
    """
    measure = measure or (lambda parts: len(json.dumps(parts, ensure_ascii=False)))
    if measure([item]) <= limit_chars:
        yield item
        return
    if measure([{**item, "text": ""}]) >= limit_chars:
        raise RemError("Extraction character limit is too small for source metadata; "
                        "increase limits.extract_chars_per_batch")
    remaining = item["text"]
    while remaining:
        low, high = 0, min(len(remaining), limit_chars)
        while low < high:
            middle = (low + high + 1) // 2
            if measure([{**item, "text": remaining[:middle]}]) <= limit_chars:
                low = middle
            else:
                high = middle - 1
        if not low:
            raise RemError("Extraction character limit cannot fit source text; "
                            "increase limits.extract_chars_per_batch")
        yield {**item, "text": remaining[:low]}
        remaining = remaining[low:]


def digest_in_chunks(items: list[dict], config: dict, extractor=None, *, root: Path | None = None,
                     max_calls=None, progress=None) -> tuple[list[dict], dict]:
    """Oldest first, each chunk within the extract limits, one digest item per chunk."""
    from .extract import NOTHING, extraction_instructions, extraction_item, run_extract
    from .files import read_json, state_path, write_json
    limits = config["limits"]
    if extractor is None:
        if root is None:
            raise RemError("co rem root is required for model extraction")
        extractor = lambda chunk, settings, kind: run_extract(chunk, settings, kind, root=root)
    from .runner import INLINE_LIMIT, readable_material
    # Each piece travels in the prompt, beside the extraction Skill. 150k
    # characters never did, so every piece was read from files instead: about
    # 1M input tokens a piece on the owner's notebook, 15 pieces for one person.
    kinds = {str(item.get("source", "")).split(":")[0] for item in items}
    widest = max(len(extraction_instructions(kind).encode("utf-8")) for kind in kinds | {""})
    room = min(limits["extract_chars_per_batch"], INLINE_LIMIT - widest - 2000)
    measure = lambda parts: len(readable_material(parts).encode("utf-8"))
    chunks, current = [], []
    for item in items:
        for part in _split_item(item, room, measure):
            if current and (len(current) >= limits["extract_items_per_batch"]
                            or measure(current + [part]) > room):
                chunks.append(current)
                current = []
            current.append(part)
    if current:
        chunks.append(current)
    if max_calls is not None and len(chunks) > max_calls:
        raise RemError("Extraction exceeds remaining call budget; page preserved")
    digests, usage = [], {}
    for number, chunk in enumerate(chunks, 1):
        kinds = {i["source"].split(":")[0] for i in chunk}
        kind = kinds.pop() if len(kinds) == 1 else ""
        checkpoint = None
        if root is not None:
            # A cancelled page investigation must not pay for every completed
            # digest again. Hash the material, model settings and Skill text so
            # a changed source or prompt cannot reuse stale conclusions.
            fingerprint = hashlib.sha256(json.dumps(
                [chunk, config.get("runner"), config.get("model"), extraction_instructions(kind)],
                ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            checkpoint = state_path(root, f"extracts/investigate/{fingerprint}.json")
        saved = read_json(checkpoint, {}) if checkpoint else {}
        if isinstance(saved, dict) and isinstance(saved.get("notes"), str) and saved["notes"].strip():
            out = {"notes": saved["notes"], "usage": None}
        else:
            out = extractor(chunk, config, kind)
            if checkpoint and isinstance(out.get("notes"), str) and out["notes"].strip():
                write_json(checkpoint, {"notes": out["notes"]})
        for key, value in (out.get("usage") or {}).items():
            usage[key] = usage.get(key, 0) + value
        if (out.get("notes") or "").strip() != NOTHING:
            digests.append(extraction_item(out["notes"].strip(), chunk))
        if progress:
            progress("extracting long evidence", number, len(chunks), dict(usage))
    return digests, usage


ATTACHMENT_EXCERPT = 8000


def _excerpt(item: dict) -> dict:
    """A long attachment travels as its head and the file that holds the rest.

    Corin's first round (2026-10-15) was one 14k-character generated report and
    one message: agent-written PDFs and CSVs filled whole rounds while the
    mail that set the relationship's terms stayed in files nobody opened.
    """
    text = item.get("text")
    if item.get("role") != "attachment" or not isinstance(text, str) or len(text) <= ATTACHMENT_EXCERPT:
        return item
    rest = f"{len(text) - ATTACHMENT_EXCERPT:,} more characters"
    where = f" in {item['file']}" if item.get("file") else ""
    return {**item, "text": f"{text[:ATTACHMENT_EXCERPT]}\n[Excerpt: {rest}{where}.]"}


def _thread_of(item: dict, threads: dict) -> str:
    """The provider thread a message or its attachment belongs to; else the item alone."""
    source = str(item.get("source") or "")
    parent = ":".join(source.split(":")[:2])
    return item.get("thread") or threads.get(parent) or source or str(id(item))


def by_thread(items: list[dict]) -> list[dict]:
    """Each thread whole and in order, threads ordered by their latest message.

    Cut by date, a request sat in one round and its reply in the next, and
    the page said "no reply is established" (Greta, Emrys 2026-10-15). A
    thread read whole shows how it ended; the last round holds what is live.
    """
    threads = {i["source"]: i["thread"] for i in items if i.get("source") and i.get("thread")}
    groups = {}
    for item in items:
        groups.setdefault(_thread_of(item, threads), []).append(item)
    stamp = lambda i: str(i.get("timestamp") or "")
    ordered = sorted((sorted(group, key=stamp) for group in groups.values()), key=lambda g: stamp(g[-1]))
    return [item for group in ordered for item in group]


def evidence_rounds(items: list[dict], room_bytes: int) -> list[list[dict]]:
    """Thread by thread, the most recently active last, each round small enough for the prompt.

    Laid out in files, the model read 3.6-8.7% of a large page's evidence
    (2026-10-08 traces): Corin 4 of 143 files. A part in the prompt is read.
    """
    from .runner import readable_material
    measure = lambda parts: len(readable_material(parts).encode("utf-8"))
    rounds, current, size = [], [], 0
    for item in by_thread([_excerpt(item) for item in items]):
        for part in _split_item(item, room_bytes, measure):
            weight = measure([part])
            if current and size + weight > room_bytes:
                rounds.append(current)
                current, size = [], 0
            current.append(part)
            size += weight
    if current:
        rounds.append(current)
    return rounds


def rounds_to_read(parts: list[list[dict]], cap: int, read_before: str = "") -> tuple[list, list]:
    """The newest `cap` parts (of those dated before `read_before`, when given), and the rest, both oldest first."""
    eligible = [n for n, part in enumerate(parts)
                if not read_before or min(str(i.get("timestamp") or "") for i in part) < read_before]
    keep = set(eligible[-cap:])
    return ([part for n, part in enumerate(parts) if n in keep],
            [part for n, part in enumerate(parts) if n not in keep])


def known_addresses(root: Path) -> set:
    """Every address the map holds for a mapped person."""
    state = read_json(state_path(root, "map.json"), {})
    return {address.casefold() for row in state.get("people", []) for address in row.get("addresses", [])}


ROUND_NOTE = ("Round {number} of {total}: part {number} of the material, dated {first} to {last}, every item "
              "in full, each thread together, the most recently active last. Read all of it. Improve the page "
              "with new facts, outcomes and decisions; correct what changed. Every quote already on the page "
              "stays word for word, with its date and citation. If this part supersedes or settles it, keep the "
              "quote and add the outcome; move the line to History where appropriate. Never replace an earlier "
              "quote with a newer one: add new quotes beside the old ones; delete only unquoted repetition. "
              "Keep earlier findings whose sources this part does not hold. Quote each new ask, offer, term, "
              "refusal or decision in the speaker's exact words with its date. Then follow the leads it raises.")
REPAIR_NOTE = ("Repair round: put each dropped quote below back word for word, with its date and citation, "
               "in the section it belongs to. The prior lines give its context. Keep every other change; "
               "add nothing else.\n\n{quotes}")
# A person page's editor shapes the lead and who owes whom; a project's keeps its own shape.
PERSON_SYNTHESIS_NOTE = ("Final round: all {total} parts of the material have been read in earlier rounds; nothing new "
                  "is supplied. Edit the page whole into one account, as an editor would, starting from what the "
                  "user sees first. The lead's three sentences say who they are to the user, what is live (who "
                  "owes whom, the ask quoted, its date and any due date) and the user's next step. Open threads "
                  "keeps only what is still owed, each line starting with who owes whom, the user's debts first; "
                  "a thread moves to History only on evidence of an answer, delivery, cancellation or withdrawal "
                  "for the matching ask. Age alone does not resolve an unanswered ask or promise; a passed meeting "
                  "date alone does not settle preparation, follow-up or related promises. Keep old unresolved asks "
                  "dated, with their outcome unknown, without inventing an agreed debt; a promise past its due date stays, "
                  "overdue. An ask closes only on a reply about that "
                  "ask: a later message on another topic closes nothing, and an ask nobody agreed to is '<Name> "
                  "asked the user' or 'The user asked <Name>', never '<Name> owes'. History has one "
                  "line per thread, newest first -- date, what it was about, how it ended. Insight says what no "
                  "other section does, from two or more messages. Uncertainties are questions ending '?'. Keep "
                  "every quote: compress by quoting, not retelling. Every 'he' or 'his' that means the user becomes "
                  "'the user'. Then delete: repetition across sections, superseded "
                  "statements, and every 'not established', 'unconfirmed' or 'in the supplied mail' clause -- "
                  "state the dated fact instead, or move a doubt that changes the next step to Uncertainties "
                  "(at most five). For a thread whose outcome you have not seen, request a mail search for the "
                  "reply before writing so. Keep each cited fact you keep with its citation; add no claim without "
                  "a citation on the page or from a search. This round supplies no evidence on purpose: its work "
                  "is editing, so NO CHANGE is only right when the page already reads this way.")
SYNTHESIS_NOTE = ("Final round: all {total} parts of the material have been read in earlier rounds; nothing new "
                  "is supplied. Edit the page whole into one account, as an editor would: delete repetition, "
                  "superseded statements and doubts that do not change what the user does next; merge what "
                  "is said twice. Insight says what matters now; History, on a page that has it, has one line per thread -- date, what "
                  "it was about, how it ended (add no heading the page's shape lacks); Open threads keeps only what is still open; Uncertainties keeps at "
                  "most five, each one that would change the next step. For a thread whose outcome is not "
                  "established, request a mail search for the reply before writing so. Keep each cited fact you "
                  "keep with its citation; add no claim without a citation on the page or from a search. "
                  "This round supplies no evidence on purpose: its work is editing, so NO CHANGE is only right "
                  "when the page already reads as one account with every doubt under Uncertainties.")
EDITING_NOTE = ("Editing round: an edit of the page, not an investigation. There is no material in this turn; "
                "do not open evidence files, do not request searches, do not follow the investigation steps. "
                "The page still says what is not known in {count} line(s) outside Uncertainties, listed below by "
                "section. Make exactly one edit per listed line: replace the clause about what is not known with "
                "the dated fact that is known (\"no reply since 2026-10-12\") and keep the rest of the sentence, "
                "its facts, quotes and every citation (the ask, the date, who owes what); a doubt that changes "
                "the user's next step becomes an Open threads line or a question under Uncertainties (five "
                "there at most). Never delete a line, the lead, a paragraph, a quote or a cited fact. Add no claim, no source and no new "
                "line about what is not evidenced. Then end. NO CHANGE is not an answer to this round.\n\n{lines}")
QUOTE_NOTE = ("Quote round: an edit, not an investigation. The page has {quotes} quotes from {messages} cited "
              "messages and {insight} Insight bullets. For each cited message that holds an ask, offer, term, "
              "decision, refusal or how someone asks to be reached, put the speaker's exact words on the line "
              "that uses it as “…” (YYYY-MM-DD) [n], replacing the paraphrase. Copy character for character "
              "from the originals below, in the original language. Bring Insight to {insight_target}–4 bullets, "
              "each a finding "
              "resting on two or more cited messages. Add no new claim, no new source. Delete nothing cited. Then end.")


# #3105: the task for a page investigated before. The rewrite cost grew with the page, not
# with what was new, and lost lines: "the rewrite dropped 4 quotes the page had".
APPEND_NOTE = ("Update, not a rewrite: this page was last investigated {last}. The material in this turn is only "
               "what arrived since then (and, where a new mail answers an older one, that older original for "
               "comparison). Your task is additions and corrections, nothing else.\n"
               "- Add what the new material establishes: new facts, asks, offers, decisions and outcomes, each "
               "with its date and citation, quoting the speaker's exact words for an ask, offer, term, refusal "
               "or decision. Put each where it belongs: a new History line, a new Open threads line, a new "
               "bullet in its section, or a Facts value.\n"
               "- Correct a line the new material contradicts in place, and keep the old value with when it "
               "stopped being true: \"Role: Head of Design [9] (was Senior Designer until 2026-10-01 [3])\". "
               "A thread that the new material settles keeps its line, with the outcome and its date added; "
               "move it to History only with that outcome.\n"
               "- Never remove a line, a quote, a citation or a source. Never reword, merge or reorder a line "
               "the new material does not touch. Do not edit the page whole, tidy it or shorten it: the "
               "program compares your draft with this page and puts back every cited line you drop.\n"
               "- The lead may change only to say what is live now; keep its quotes.\n"
               "- Older threads and attachments the new material continues are in the notebook's own archive: "
               "mail under {archive}/mail/messages (search with rg -il for the subject line, the thread or the "
               "sender) and attachments under {archive}/attachments. Read what the new mail points to there "
               "before writing that a thread has no earlier ask or no reply.\n"
               "- If nothing in the new material changes the page, answer NO CHANGE.")


def append_note(root: Path, last) -> str:
    return APPEND_NOTE.format(last=last.isoformat() if last else "before", archive=root / ".state")


def _quote_counts(page: str) -> tuple[int, int]:
    """Prose quotes and Insight bullets, excluding sources and fenced examples."""
    from .page_review import QUOTE, prose
    body = prose(page).partition('\n## Sources\n')[0]
    insight = body.partition('\n## Insight\n')[2].split('\n## ', 1)[0]
    return len(QUOTE.findall(body)), len(re.findall(r'(?m)^[-*] +\S', insight))


def falls_short(page: str, *, min_insight: int = 2) -> tuple[int, int, int] | None:
    """Quote, source and Insight counts; the owner's three-bullet target includes sessions."""
    from .page_review import prose
    from .reader_model import SOURCE
    sources = prose(page).partition('\n## Sources\n')[2].split('\n## ', 1)[0]
    messages, dates = set(), set()
    for match in SOURCE.finditer(sources):
        if min_insight == 3 or match[2].startswith(('gmail:', 'outlook:')):
            messages.add(match[2])
            metadata = sources[match.end():].split('\n', 1)[0]
            date = re.search(r'\b\d{4}-\d{2}-\d{2}\b', metadata)
            if date:
                dates.add(date[0])
    quotes, insight = _quote_counts(page)
    floor = 10 if len(messages) > 5 else 6
    if len(messages) > 3 and (quotes < floor or insight < min_insight and (min_insight == 3 or len(dates) >= 2)):
        return quotes, len(messages), insight
    return None


def prepare_quotes(notebook, record, rounds, counts, context=(), *, insight_target=2, page=None):
    from .page_review import prose
    from .reader_model import SOURCE
    from .runner import RunFailed
    page = notebook.read(record) if page is None else page
    cited = {source for _, source in SOURCE.findall(
        prose(page).partition('\n## Sources\n')[2].split('\n## ', 1)[0])}
    quotes, messages, insight = counts
    items = [{"role": "page", "record": record, "source": "investigation:page",
              "timestamp": datetime.now(timezone.utc).isoformat(),
              "text": f"The page as it stands, at {record}. This turn edits only the lines listed in the round "
                      f"note:\n\n{page}"},
             {"role": "round", "source": "investigation:round",
              "text": QUOTE_NOTE.format(quotes=quotes, messages=messages, insight=insight,
                                        insight_target=insight_target)},
             # The facts item too: without it the audit refuted the computed First
             # contact and promotion could not put it back (2026-10-20, 3 of 5 pages).
             *[item for item in context if item.get("role") == "facts"],
             *[item for part in rounds for item in part if item.get('source') in cited]]
    return items


def quote_turn(runner, notebook: Notebook, record: str, rounds: list[list[dict]], counts: tuple[int, int, int],
               config: dict, stage_progress=None, context=(), *, insight_target=2):
    """One edit with only the page's cited originals, so exact words can replace paraphrases."""
    from .runner import RunFailed
    items = prepare_quotes(notebook, record, rounds, counts, context, insight_target=insight_target)
    if stage_progress:
        stage_progress("quote round")
    try:
        return runner(notebook, items, config, stage="investigate")
    except RunFailed as error:
        return {"usage": error.usage, "refused": str(error), "changed": []}


def quote_pass(runner, notebook: Notebook, record: str, parts: list[list[dict]], config: dict,
               stage_progress=None, context=()) -> dict | None:
    """The quote turn when a person page falls short, kept only if it lost nothing; None when not due.

    Both a one-turn investigation and a run of rounds end here: the 2026-10-20
    reruns' thinnest page (3 quotes) was a one-turn page.
    """
    owner = (read_json(state_path(notebook.root, 'map.json'), {}).get('owner') or {}).get('record')
    insight_target = 3 if record == owner else 2
    counts = falls_short(notebook.read(record), min_insight=insight_target) if record.startswith('people/') else None
    if counts is None:
        return None
    page = notebook.read(record)
    out = quote_turn(runner, notebook, record, parts, counts, config, stage_progress, context,
                     insight_target=insight_target)
    reason, _ = _keep_unless_lost(notebook, record, page, out.get("refuted_claims", []))
    refused = [out["refused"]] if out.get("refused") else []
    if reason:
        _restore_page(notebook, record, page, out.get("refuted_claims", []))
        refused.append(f"Quote round rejected: {reason}")
    quotes_after, insight_after = _quote_counts(notebook.read(record))
    return {**out, "refused": refused, "changed": [] if reason else out.get("changed", []),
            "report": "" if reason else out.get("report", ""),
            "counts": {"quotes": [counts[0], quotes_after], "insight": [counts[2], insight_after]}}


def prepare_editing(notebook, record, context=(), *, page=None):
    from .page_review import hedged_lines
    page = notebook.read(record) if page is None else page
    before = hedged_lines(page)
    if not before:
        return None
    note = EDITING_NOTE.format(count=len(before), lines="\n".join(f"- {section}: {line}" for section, line in before))
    items = [{"role": "page", "record": record, "source": "investigation:page",
              "timestamp": datetime.now(timezone.utc).isoformat(),
              "text": f"The page as it stands, at {record}. This turn edits only the lines listed in the round "
                      f"note:\n\n{page}"},
             {"role": "round", "source": "investigation:round", "text": note},
             # The facts the audit judges contact dates against (see quote_turn).
             *[item for item in context if item.get("role") == "facts"]]
    return items


def editing_turn(runner, notebook: Notebook, record: str, config: dict, stage_progress=None, context=()):
    """One turn that edits the hedged lines the final round left, if any (#2343).

    The final round answered NO CHANGE on 6 of 17 pages in the 2026-10-10 trial
    while the hedges stayed. A first version of this turn carried the round's
    context items too, and the model treated it as one more evidence round:
    it read the evidence files, added two sources and a new hedge, 10 -> 10.
    So this turn carries the page and the list, nothing else.
    Returns (hedges before, hedges after, the turn's outcome or None).
    """
    from .page_review import hedged_lines
    from .runner import RunFailed
    before = hedged_lines(notebook.read(record))
    if not before:
        return [], [], None
    items = prepare_editing(notebook, record, context)
    if stage_progress:
        stage_progress("editing round")
    page = notebook.read(record)
    try:
        out = runner(notebook, items, config, stage="investigate")
    except RunFailed as error:
        out = {"usage": error.usage, "refused": str(error), "changed": []}
    if _cut_too_much(page, notebook.read(record)):
        # Corin Marsh, 2026-10-15: told it could delete a hedged line, the turn took
        # the lead, the term-sheet paragraph and its Signing entity: 6.6k -> 3.9k.
        notebook.write(record, page)
        out = {**out, "refused": "Editing round cut the lead or a third of the page; kept the page before it",
               "changed": []}
    else:
        # A hedge is rewritten, never deleted with what it cited: three trial runs of
        # this turn lost 0-4 quotes and 3-11 sources across eight pages (2026-10-20).
        kept = keep_editing(page, notebook.read(record))
        if kept != notebook.read(record):
            notebook.write(record, kept)
    return before, hedged_lines(notebook.read(record)), out


def keep_editing(page, edited):
    from .page_review import fold_history, hedged_lines, restore_dropped, strip_hedge
    kept = restore_dropped(page, edited)
    hedged = {line for _, line in hedged_lines(kept)}
    return fold_history("\n".join(strip_hedge(line) if line.strip() in hedged else line
                                 for line in kept.split("\n")))


def _cut_too_much(before: str, after: str) -> bool:
    """An edit of hedges that emptied the lead or removed over a third of the page."""
    from .runner import _lead
    return bool(_lead(before)) and not _lead(after) or len(after) < len(before) * 2 // 3


def _round_room(record: str, owner: bool, fixed: list[dict]) -> int:
    """Bytes left for one part once the page, its context and the round note are in the prompt."""
    from .runner import INLINE_LIMIT, instructions, page_kind_of, readable_material
    used = (len(instructions("investigate", page_kind=page_kind_of(record), owner=owner).encode("utf-8"))
            + len(readable_material(fixed).encode("utf-8")) + 8000)
    return max(INLINE_LIMIT - used, 20_000)


def _keep_unless_lost(notebook: Notebook, record: str, before: str, refuted=()) -> tuple[str, list[str]]:
    """Keep carried evidence: connectonion's sixth round paraphrased all fifteen
    owner quotes away; oo-api's synthesis gutted eight rounds' work (2026-10-15)."""
    from .page_review import KEEP_SHARE, QUOTE, drop_claims, enumeration_only, prose, shrinkage
    # 2026-10-16 trial: orgs/unsw-edu-au's people links put its mapped stub
    # over the floor; all four rounds lost to replacing enumeration metadata.
    if enumeration_only(before):
        return '', []
    if refuted:
        before, _ = drop_claims(record, before, refuted)
    after = notebook.read(record)

    def normalise(text):
        return ' '.join(re.sub(r'''\\+(["'“”‘’])''', r'\1', text).split()).casefold()

    # 2026-10-20: 2 of 4 parts were refused in each of 3 owner runs; one
    # carried quote only differed by JSON-escaped quotation marks.
    old = {normalise(quote): quote for quote in QUOTE.findall(prose(before))}
    kept = set(old) & {normalise(quote) for quote in QUOTE.findall(prose(after))}
    reason = (f'Turn kept {len(kept)} of the page\'s {len(old)} quotes; restored the prior page'
              if len(old) >= 3 and len(kept) < len(old) * KEEP_SHARE else shrinkage(before, after))
    return reason, [old[key] for key in old if key not in kept] if reason.startswith('Turn kept') else []


def _restore_page(notebook: Notebook, record: str, before: str, refuted=()) -> None:
    from .page_review import drop_claims
    if refuted:
        before, _ = drop_claims(record, before, refuted)
    notebook.write(record, before)


def _repair_quotes(runner, notebook, record, page_item, context, before, lost, out, config, stage_progress):
    """One repair on the candidate: the refused owner turns cost 7–15 min each (2026-10-20)."""
    from .runner import RunFailed, _add_usage
    quotes = '\n'.join(f'- “{quote}”\n  Prior line: '
                       + next((line for line in before.splitlines() if quote in line), '') for quote in lost)
    items = [page_item(notebook.read(record)), *context,
             {"role": "round", "source": "investigation:round", "text": REPAIR_NOTE.format(quotes=quotes)}]
    if stage_progress:
        stage_progress("repair round")
    try:
        repair = runner(notebook, items, config, stage="investigate")
    except RunFailed as error:
        repair = {"usage": error.usage}
    return {**out, "usage": _add_usage(out.get("usage"), repair.get("usage")),
            "threads": out.get("threads", []) + repair.get("threads", []),
            "changed": sorted({*out.get("changed", []), *repair.get("changed", [])}),
            "refuted_claims": [*out.get("refuted_claims", []), *repair.get("refuted_claims", [])]}


def prepare_round(notebook, state, page=None):
    """The next bounded turn, including leads carried by earlier processes."""
    record, number, parts = state["record"], state["number"], state["parts"]
    total = len(parts)
    # An append has no synthesis round: that round edits the page whole (#3105).
    if number > total + 1 or number > total and (not state["multi"] or not state["edited"] or state.get("append")):
        return None
    part = parts[number - 1] if number <= total else []
    dates = [(i.get("local_time") or str(i.get("timestamp") or ""))[:10]
             for i in part if i.get("local_time") or i.get("timestamp")]
    note = (ROUND_NOTE.format(number=number, total=total, first=min(dates, default="?"), last=max(dates, default="?"))
            if part else (PERSON_SYNTHESIS_NOTE if record.startswith("people/") else SYNTHESIS_NOTE).format(total=total))
    leads = "\n\nLeads from earlier rounds:\n" + "\n\n".join(state["ledgers"])[-6000:] if state["ledgers"] else ""
    from .page_review import normalize
    page = page or {**state["page"], "text": normalize(record, notebook.read(record),
                                                     owner=state["page"].get("owner", False))}
    return [page, *state["context"], *([{"role": "round", "source": "investigation:round", "text": note + leads}]
                                    if state["multi"] else []), *part]


def check_round(state, result):
    """Advance only an accepted turn; refused evidence and ledgers remain serializable."""
    state["changed"] = sorted({*state["changed"], *result.get("changed", [])})
    state["edited"] = state["edited"] or bool(result.get("changed"))
    if result.get("report"):
        state["ledgers"].append(f"Round {state['number']}: {result['report']}")
        state["leads"] = state["ledgers"][-1:]
    state["number"] += 1


def run_rounds(runner, notebook: Notebook, record: str, page_item, context: list[dict], rounds: list[list[dict]],
               config: dict, stage_progress=None, *, append=False) -> dict:
    """One turn per part, each on the page the last one left, then a synthesis turn.

    A refused round loses that round, not the page: the next part builds on
    the last accepted page. Leads a round names in its reply go to the next.
    The refused round's material is returned (`refused_sources`) for the
    ledger: swallowed here, it reached no run record and no retry (Corin Marsh
    2026-10-10, Briar 2026-10-12).
    """
    from .refusals import material_sources
    from .runner import RunFailed
    usage, changed, ledgers, refused, threads, unread = {}, [], [], [], [], []
    total, edited, repaired = len(rounds), False, 0
    state = {"record": record, "parts": rounds, "context": context, "page": {}, "number": 1,
             "multi": True, "edited": False, "ledgers": ledgers, "changed": [], "leads": [], "append": append}
    for number, part in enumerate([*rounds, []], 1):
        state.update(number=number, edited=edited)
        items = prepare_round(notebook, state, page_item(notebook.read(record)))
        if items is None:
            ledgers.append(f"Round {number}: skipped; no earlier round changed the page.")
            break
        if stage_progress:
            stage_progress(f"investigation round {number} of {total + 1}")
        before = notebook.read(record)
        try:
            out = runner(notebook, items, config, stage="investigate")
        except RunFailed as error:
            refused.append(str(error))
            unread += material_sources(part)
            for key, value in (error.usage or {}).items():
                usage[key] = usage.get(key, 0) + value
            continue
        reason, lost = _keep_unless_lost(notebook, record, before, out.get("refuted_claims", []))
        if lost:
            # First put the dropped quoted lines back beside the rewrite, as project
            # quote turns and upkeep do; only what that cannot place costs a turn.
            from .page_review import restore_dropped
            notebook.write(record, restore_dropped(before, notebook.read(record), claims=append))
            reason, lost = _keep_unless_lost(notebook, record, before, out.get("refuted_claims", []))
        if lost:
            repaired += 1
            out = _repair_quotes(runner, notebook, record, page_item, context, before, lost, out, config, stage_progress)
            reason, _ = _keep_unless_lost(notebook, record, before, out.get("refuted_claims", []))
        for key, value in (out.get("usage") or {}).items():
            usage[key] = usage.get(key, 0) + value
        threads += out.get("threads", [])
        if reason:
            _restore_page(notebook, record, before, out.get("refuted_claims", []))
            refused.append(f"Round {number} rejected: {reason}")
            unread += material_sources(part)
            continue
        changed = sorted({*changed, *out.get("changed", [])})
        edited = edited or notebook.read(record) != before
        if out.get("report"):
            ledgers.append(f"Round {number}: {str(out['report']).strip()}")
    if refused and not changed:
        raise RunFailed(refused[-1], usage)
    page = notebook.read(record)
    # An append ends with its parts: the editing and quote turns rewrite lines it did not touch (#3105).
    before, after, edit = ([], [], None) if append else editing_turn(runner, notebook, record, config,
                                                                      stage_progress, context)
    if edit is not None:
        reason, _ = _keep_unless_lost(notebook, record, page, edit.get("refuted_claims", []))
        for key, value in (edit.get("usage") or {}).items():
            usage[key] = usage.get(key, 0) + value
        if edit.get("refused"):
            refused.append(edit["refused"])
        threads += edit.get("threads", [])
        if reason:
            _restore_page(notebook, record, page, edit.get("refuted_claims", []))
            from .page_review import hedged_lines
            refused.append(f"Editing round rejected: {reason}")
            after = hedged_lines(notebook.read(record))
        else:
            changed = sorted({*changed, *edit.get("changed", [])})
            if edit.get("report"):
                ledgers.append(f"Editing round: {str(edit['report']).strip()}")
    quote = None if append else quote_pass(runner, notebook, record, rounds, config, stage_progress, context)
    if quote:
        for key, value in (quote.get("usage") or {}).items():
            usage[key] = usage.get(key, 0) + value
        refused += quote["refused"]
        threads += quote.get("threads", [])
        changed = sorted({*changed, *quote["changed"]})
        if quote.get("report"):
            ledgers.append(f"Quote round: {str(quote['report']).strip()}")
    return {"usage": usage, "changed": changed, "report": "\n\n".join(ledgers), "threads": threads,
            "rounds": total + 1, "repaired_rounds": repaired,
            "refused_rounds": refused, "refused_sources": sorted(set(unread)),
            "hedged_lines": [len(before), len(after)], "quote_turn": quote and quote["counts"]}


def searched_sources(coverage: list[str]) -> list[str]:
    """The sources this code searched, for the page's status line.

    Not every coverage line is a source: `evidence:` says how the material was
    laid out, and the 1.9.0a1 run stamped `(…, evidence)` on real pages (#1962).
    A source searched with nothing found stays: the daily round reads the line
    to know which sources a page has already been checked against.
    """
    notes = ("budget", "digest", "evidence:")
    labels = (line.split(" (")[0].split(":")[0] for line in coverage
              if not line.startswith(notes) and "not searched" not in line and ": unreadable" not in line)
    # A source is one word (outlook, gmail, claude-code); every note is a
    # phrase. Corin Marsh's line read "(outlook, gmail, codex, claude-code,
    # Requested investigation window)" (#2045).
    return list(dict.fromkeys(label for label in labels if re.fullmatch(r"[a-z][a-z0-9-]*", label)))


def drop_map_count(page: str) -> str:
    """The map's "Observed mail count" History bullet, once the mail itself was read.

    The map writes it from a window-limited count; after an investigation read
    32 of Kenji Hale's mails the page still said "Observed mail count: 2"
    (#2045). Kept while it is History's only entry."""
    head, marker, rest = page.partition("\n## History\n")
    if not marker:
        return page
    section, sep, tail = rest.partition("\n## ")
    bullets = [line for line in section.splitlines() if line.startswith("- ")]
    kept = [line for line in section.splitlines() if not line.startswith("- Observed mail count:")]
    if len(bullets) < 2 or len(kept) == len(section.splitlines()):
        return page
    return head + marker + "\n".join(kept) + ("\n" if section.endswith("\n") else "") + sep + tail


def last_investigated(page: str):
    """The last pass that read this page's sources: `investigated` or `written`.

    `co rem projects write` stamps `written <date>`; counted only as
    "investigated", the next investigation of that project re-read 150 days,
    397 items and 1.58M tokens after a write the same day (#1983)."""
    from datetime import date
    line = next((l for l in page.splitlines() if l.startswith("Investigation:")), "")
    days = re.findall(r"(?<!not )(?:investigated|written) (\d{4}-\d{2}-\d{2})", line)
    return max(date.fromisoformat(d) for d in days) if days else None


def window_since(page: str, default: int = 730, *, root: Path) -> int:
    """Days to gather for a page: since its last investigation, else `default`.

    The script already read everything before that date into the page; asking
    again re-read months of mail to add a week (owner, 2026-09-30)."""
    last = last_investigated(page)
    if not last:
        return default
    from .service import notebook_today
    today = notebook_today(root)
    return max(1, (today - last).days + 1)


RECENT_PROJECT_DAYS = 28
RECENT_PROJECT_LIMIT = 8


def _private_folder(path: str, opted_in=frozenset()) -> bool:
    """`project_pages.private_path`, unless the folder is under one the owner opted in."""
    from .project_pages import private_path
    if not path or any(path == folder or path.startswith(folder.rstrip("/") + "/") for folder in opted_in):
        return False
    return private_path(path)


def opted_in_folders(root: Path | None) -> frozenset:
    """Folders of private projects the owner had written on purpose (`co rem investigate <page>`)."""
    from .project_pages import private
    if root is None:
        return frozenset()
    notebook = Notebook(root)
    folders = set()
    for record in notebook.list("projects"):
        page = notebook.read(record)
        if private(record, page) and last_investigated(page):
            folders.update(project_paths(page))
    return frozenset(folders)


def owner_work_evidence(items: list[dict]) -> str:
    """Put a few dated, citable coding messages beside the owner's full source index.

    A large first run lays out the rest in files. Without these anchors the
    investigation can follow the quick page into recent mail and never compare
    earlier work with later choices. These are excerpts, not conclusions.
    """
    from collections import Counter

    sessions = [item for item in items if item.get("role") == "user"
                and str(item.get("source", "")).split(":", 1)[0] in ("codex", "claude-code")
                and len(str(item.get("text", "")).strip()) >= 8]
    if not sessions:
        return ""
    # A cwd can hold several unrelated jobs. A named task in the latest typed
    # messages is a safer first filter than the directory alone. Keep short
    # Chinese messages: one explicit reversal was only 184 characters.
    recent = sorted(sessions, key=lambda item: item.get("timestamp", ""))[-24:]
    focus = ""
    for term, pattern in (("init", r"(?<![A-Za-z0-9])init(?![A-Za-z0-9])|初始化"),
                          ("reader", r"(?<![A-Za-z0-9])reader(?![A-Za-z0-9])"),
                          ("sync", r"(?<![A-Za-z0-9])sync(?![A-Za-z0-9])")):
        if any(re.search(pattern, item["text"], re.I) for item in recent[-5:]):
            matched = [item for item in sessions if re.search(pattern, item["text"], re.I)]
            if len(matched) >= 2:
                focus, sessions = term, matched
                break
    noise = {"AI", "UI", "PR", "CI", "API", "CLI", "JSON", "URL", "PDF", "AHA"}
    names = Counter(name for item in recent
                    for name in set(re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,7}(?![A-Za-z0-9])",
                                               item["text"]))
                    if name not in noise)
    if not focus:
        focus = next((name for name, count in names.most_common() if count >= 2), "")
    if focus and focus not in ("init", "reader", "sync"):
        matched = [item for item in sessions if re.search(r"(?<![A-Za-z0-9])" + re.escape(focus) + r"(?![A-Za-z0-9])",
                                                       item["text"], re.I)]
        if len(matched) >= 2:
            sessions = matched
    counts = Counter(str(item.get("project") or "") for item in sessions)
    projects = [name for name, _ in counts.most_common(2)]
    selected = []
    choice = re.compile(r"\b(?:choose|chose|decid(?:e|ed)|instead|switch(?:ed)?|revert(?:ed)?|stop|remove)\b|决定|选择|改成|改为|不要|撤回", re.I)
    for project in projects:
        rows = sorted((item for item in sessions if str(item.get("project") or "") == project),
                      key=lambda item: item.get("timestamp", ""))
        candidates = [rows[0], rows[len(rows) // 2],
                      *[item for item in rows if choice.search(item["text"])][-2:], rows[-1]]
        for item in candidates:
            if item not in selected and len(selected) < 6:
                selected.append(item)
    selected.sort(key=lambda item: item.get("timestamp", ""))
    lines = ["Exact excerpts from the owner's dated coding messages, selected for temporal contrast"
             + (f" on the repeated recent topic {focus}" if focus else "") + ". "
             "They are candidate leads, not a digest or evidence of completion; verify against the "
             "original sources before claiming a change. Compare earlier and later choices before "
             "writing the lead. Cite the original source IDs:"]
    for item in selected:
        body = str(item["text"]).strip()
        excerpt = body[:1200] + (" [excerpt truncated]" if len(body) > 1200 else "")
        lines.append(f"### {item['source']} — {str(item.get('timestamp', ''))[:10]} — {item.get('project', '')}\n{excerpt}")
    return "\n\n".join(lines)


def recent_projects(root: Path) -> str:
    """The owner's projects of the last four weeks, from the map, for the owner's turn (#2027).

    The owner page named no project of the last weeks although its Skill asks
    for them: the turn had 1,477 session messages and cited 3. The map already
    holds each project's sessions and dates; the window ends at the map's own
    date, so the list does not move with the clock. Newest first.
    """
    from datetime import date
    from .files import read_json, state_path
    state = read_json(state_path(root, "map.json"), {})
    rows = [row for row in state.get("projects") or [] if row.get("last") and row.get("record")]
    if not rows:
        return ""
    end = str(state.get("started") or max(row["last"] for row in rows))[:10]
    since = (date.fromisoformat(end) - timedelta(days=RECENT_PROJECT_DAYS)).isoformat()
    rows = sorted((row for row in rows if row["last"][:10] >= since),
                  key=lambda row: (row["last"], row.get("sessions") or 0), reverse=True)[:RECENT_PROJECT_LIMIT]
    lines = [f"- {row.get('name') or row['record']} ({row['record']}): {row.get('sessions') or 0} sessions, "
             f"{str(row.get('first') or '?')[:10]} to {row['last'][:10]}" for row in rows]
    return ("The owner's coding projects from " + since + " to " + end + ", from the map's sessions, newest "
            "first. The lead's \"working on now\" and `Who they are` name the busiest of these, dated, with what "
            "the user did there from the session messages; cite those messages. Context, not evidence:\n"
            + ("\n".join(lines) if lines else "- none in these four weeks"))


def _keep_facts(notebook: Notebook, root: Path, record: str, rows: list[dict], *, lock_held=False) -> None:
    """Nothing new to read, but a fact the material holds is missing from the page:
    put it in its field with its source, no model needed (#2068)."""
    from . import facts
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        page = notebook.read(record)
        kept, restored = facts.keep_extracted(record, facts.upgrade(record, page), rows)
        if restored:
            notebook.write(record, kept)


def _mail_comparison(root, record, handles, items, fresh, cited, subscriptions, *, sent_only=False):
    """Previously cited originals for a newly supplied exact mail thread, including older asks."""
    threads = {item["thread"] for item in fresh if item.get("thread")
               and item.get("source", "").split(":")[0] in MAIL_KINDS and item.get("role") != "attachment"}
    if not record.startswith(("people/", "orgs/")) or not threads:
        return []
    from .mail_archive import domain_material, person_material
    if record.startswith("people/"):
        archived = person_material(root, record, handles=handles)
    else:
        domains = [match[1] for handle in handles if (match := DOMAIN_HANDLE.fullmatch(handle))]
        archived = domain_material(root, domains, contact_addresses=[h for h in handles if is_address(h)],
                                   include_observed=True)
    available = {item["source"]: item for item in items if item.get("source")}
    for provider, saved in archived[0].items() if archived else []:
        if not (subscriptions.get(provider) or {}).get("unsubscribed"):
            for item in saved:
                item.pop("_mail_id", None)
                available.setdefault(item["source"], item)
    return [{**item, "comparison_scope": "Previously cited original retained to compare a newly supplied "
             "message in this exact provider thread. It may predate the requested window; it is old "
             "evidence, not new correspondence or additional initial-window coverage."}
            for source, item in available.items() if source in cited and item.get("thread") in threads
            and item.get("source", "").split(":")[0] in MAIL_KINDS and item.get("role") != "attachment"
            and (not sent_only or item.get("role") == "user")]


def prefill_project_dates(page: str, line_items: list[dict]) -> str:
    """STR left dates Unknown despite its supplied first/newest commits (2026-10-15)."""
    history = next((item for item in line_items if item.get('role') == 'recent-commits'), None)
    section = re.search(r'(?ms)^## Facts\n(.*?)(?=^## |\Z)', page)
    if not history or not section:
        return page
    number = max((int(n) for n in re.findall(r'\[(\d+)\]', page)), default=0) + 1
    body = section[1]
    commit = r'([0-9a-f]+) (\d{4}-\d{2}-\d{2}) (.+)'
    for field, prefix in (('Started', 'First commit: '), ('Last activity', '')):
        match = re.search(r'(?m)^' + prefix + commit, history['text'])
        if match:
            detail = f'first commit {match[1]}' if field == 'Started' else f'{match[3]} (commit {match[1]})'
            body = re.sub(rf'(?m)^- {field}: Unknown[ \t]*$',
                          lambda _: f'- {field}: {match[2]} — {detail} [{number}]', body)
    if body == section[1]:
        return page
    page = page[:section.start(1)] + body + page[section.end(1):]
    head, marker, sources = page.partition('\n## Sources\n')
    sources = re.sub(r'(?m)^- \(none yet\)\n?', '', sources)
    return head + marker + f'- [{number}] {history["source"]} — {history["timestamp"][:10]}\n' + sources


def _feedback_without_new_raw(root: Path, record: str, config: dict, coverage: list[str], *,
                              runner=None, max_calls=None, read_before="", retry_refused=False,
                              stage_progress=None) -> dict | None:
    """One explicit target's pending assertions, without claiming new research.

    Select/checkpoint under lock, but leave native model reasoning outside it;
    run_stage compares its page snapshot while holding the promotion lock.
    """
    if read_before:
        return None  # A historical deepen keeps its requested date boundary.
    from . import feedback
    from . import facts
    from .refusals import mark_retried, refused_for
    from .runner import RunFailed, maintenance_instructions, run_stage

    notebook = Notebook(root)
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        progress = read_json(state_path(root, "progress.json"), {})
        candidates, deferred = feedback.plan(root, progress, retry_pages=[record] if retry_refused else ())
        candidates = [{**item, "feedback_pending_targets": [record]} for item in candidates
                      if record in item["feedback_pending_targets"]]
        deferred = [row for row in deferred if row["record"] == record]
        if not candidates:
            if deferred:
                raise RemError("Feedback remains pending for " + record + ": " + deferred[0]["reason"] +
                               ". No new raw material was found and no model was called.")
            return None
        if max_calls is not None and max_calls < 1:
            raise RemError("Insufficient call budget for pending feedback; page and feedback preserved")
        original = notebook.read(record)
        facts_before = facts.coverage(original, record)
        page = {"role": "page", "record": record, "source": "investigation:page", "one_page": True,
                "expected_page_sha256": hashlib.sha256(original.encode()).hexdigest(),
                "text": "The page as it stands. Assess the attributed assertions; preserve supported facts.\n\n" +
                        original}
        room = config["limits"]["input_chars_per_batch"] - len(maintenance_instructions("")) - 1000
        used = len(json.dumps(page, ensure_ascii=False))
        selected = []
        for item in candidates:
            size = len(json.dumps(item, ensure_ascii=False)) + 2
            if used + size > room or len(selected) >= config["limits"]["extract_items_per_batch"]:
                deferred.append({"record": record, "source": item["source"],
                                 "reason": "Feedback exceeds this turn's input budget"})
                continue
            selected.append(item)
            used += size
        if not selected:
            raise RemError("Pending feedback exceeds the maintenance input budget; page and feedback preserved")
        execute = runner or run_stage
        getattr(execute, "preflight", lambda: None)()
        held = refused_for(root, record)
        if all(feedback.same_revision(held, item) for item in selected):
            mark_retried(root, record)
    try:
        if stage_progress:
            stage_progress("processing attributed feedback")
        # Default native promotion obtains its own lock and checks the snapshot.
        # Custom investigation callbacks keep the existing stage keyword contract.
        result = execute(notebook, [page, *selected], config, stage="maintain")
    except RunFailed as error:
        with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
            progress = read_json(state_path(root, "progress.json"), {})
            feedback.finish(root, progress, selected, record, {"refused": str(error)})
        raise
    with maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        progress = read_json(state_path(root, "progress.json"), {})
        feedback.finish(root, progress, selected, record, result)
    if result.get("refused"):
        raise RunFailed(str(result["refused"]), result.get("usage"))
    current = facts.coverage(notebook.read(record), record)
    return {"record": record, "mode": "feedback_only", "items": 0, "items_available": 0,
            "feedback_items": len(selected), "feedback_deferred": deferred,
            "quick": False, "chars_gathered": 0, "tokens_estimated_in": 0,
            "coverage": [*coverage, "Attributed feedback processed; no new original-source investigation"],
            "changed": result.get("changed", []), "usage": result.get("usage"),
            "usage_by_stage": {"maintain": result.get("usage")},
            "report": "Feedback only; no new originals investigated. " + str(result.get("report") or ""),
            "threads": result.get("threads", []),
            "evidence": [{key: item[key] for key in ("source", "timestamp") if key in item}
                         for item in selected],
            "facts": {"before": facts_before, "after": current, "extracted": 0},
            "instructions_chars": {"maintain": result.get("instructions_chars")}}


def investigate(root: Path, record: str, subject: str, handles: list[str], *, days: int,
                clients: dict, subscriptions: dict, runner=None, extractor=None, progress=None, max_calls=None,
                sent_only: bool = False, mail_skipped: str = "", stage_progress=None,
                quick: bool = False, retry_refused: bool = False, website=None,
                fetch_attachments: bool = True, rounds: int | None = None, read_before: str = "",
                prepare_only=False, lock_held=False, directory=None, mode: str = "") -> dict:
    """Fill the page's gaps from everything gathered; the page itself is the first input.

    `rounds` caps the parts read in full (the first run's time budget), and
    `read_before` reads the parts dated before it -- a deepen pass, whose newer
    parts the first pass already read. The parts not read stay searchable in files.
    A people, orgs or projects page investigated before is appended to (#3105);
    `mode="rewrite"` writes it whole, as every investigation did before.
    """
    if mode not in ("", "rewrite"):
        raise RemError(f"Unknown investigation mode {mode!r}; expected rewrite or none")
    notebook = Notebook(root)
    if not notebook.path(record).is_file():
        raise RemError(f"{record} does not exist; create it with `co rem stub` first")
    if runner is None and not prepare_only:
        # Seconds now, not after the gather: the model's co ai once could not
        # find this Skill, and said so only after minutes of fetching mail.
        from . import runner as runner_module
        runner_module.check_skill(root, "investigate")
    if stage_progress:
        stage_progress("gathering sources")
    related = org_contact_context(notebook, record)
    own_domains = (related["domains"] or org_domains(notebook.read(record))) if record.startswith("orgs/") else []
    company = company_owner(notebook, own_domains) if own_domains else {}
    company_note = ''
    search_handles = list(dict.fromkeys([*handles, *own_domains, *related["addresses"]]))
    gather_options = dict(progress=progress, attachments_dir=root / ".state" / "attachments" if fetch_attachments else None,
                          mail_skipped=mail_skipped, stage_progress=stage_progress, quick=quick, archive_root=root,
                          **({"lock_held": True} if lock_held else {}))
    mail_subs = {k: v for k, v in subscriptions.items() if k in MAIL_KINDS} if company else subscriptions
    # Alternate contact addresses could reintroduce private mail rejected by company_material below.
    mail_handles = own_domains if company else search_handles
    items, coverage = gather(subject, mail_handles, days=days, clients=clients, subscriptions=mail_subs,
                             sent_only=sent_only, record=record, **gather_options)
    if record.startswith('knowledge/'):
        from .topic_map import topic_material
        items.extend(topic_material(notebook, record))
        coverage.append('Topic aliases searched across authorized sources; candidate notes and pages are context, not primary proof')
    if company:
        projects = company_projects(notebook, record, subject, own_domains)
        own_items, own_coverage = company_material(notebook, company, projects, record=record, days=days, clients=clients,
                                                  subscriptions=subscriptions, **gather_options)
        items = list({item['source']: item for item in [*items, *own_items]}.values())
        for item in items:
            if item.get('role') == 'other' and _address(item.get('speaker', '')) in company['addresses']:
                item['role'] = 'user'
        coverage.extend(own_coverage)
        company_note = (OWN_COMPANY_NOTE + f"\nOwner: {company['name']}; own addresses and agents: "
                        + ', '.join(company['addresses']) + '\n\n' + company_context(notebook, record, company))
    if not sent_only and record.startswith(("people/", "orgs/")):
        if stage_progress:
            stage_progress("searching project documents")
        mentions, documents_coverage = project_mentions(notebook, [subject, *search_handles])
        items.extend(mentions)
        coverage.append(documents_coverage)
    if own_domains and not quick:
        if stage_progress:
            stage_progress("reading the organisation's website")
        web, web_coverage = website_items(own_domains, fetch=website)
        items, coverage = [*items, *web], [*coverage, *web_coverage]
    # Build the bounded comparison before a full pass drops items already cited
    # by its quick page. That citation only says the first pass saw them; the
    # final writer still needs the earlier and later words side by side.
    owner_packet = owner_work_evidence(items) if sent_only and not quick else ""
    from .service import notebook_today
    coverage.append(f"Requested investigation window: {days} days ending {notebook_today(root).isoformat()}")
    last = last_investigated(notebook.read(record))
    # Your own page keeps its whole-page pass from your recent work; skills and topics have no append yet.
    append = (bool(last) and mode != "rewrite" and not sent_only
              and record.startswith(("people/", "orgs/", "projects/")))
    # Read from everything gathered, before anything is filtered, laid out in
    # files or sampled: the turn searches files for what it thinks to look for,
    # and Corin's phone sat in a signature it never opened (#2068). A mail the
    # page already cites still has its signature. On a page investigated
    # before, the window is not the whole history: its earliest mail is not
    # the relationship's first contact.
    from . import facts
    from .fact_extract import extract, facts_item, mail_merge_subjects
    from .mail_archive import mail_metadata
    config = read_config(root)
    manifest = read_json(state_path(root, "mail/archive.json"), {})
    own_addresses = set(manifest.get("owner_addresses", [])) | {
        _address(item.get("speaker") or "") for item in items if item.get("role") == "user"}
    merged_subjects = mail_merge_subjects(mail_metadata(root), own_addresses)
    # An org's own domains may appear only in its Domains section, not its handles.
    fact_rows = [] if record.startswith("projects/") else [
        row for row in extract([item for item in items if not item.get("relationship_scope")], [*handles, *own_domains],
                               owner=sent_only, timezone=config["schedule"]["timezone"], merged_subjects=merged_subjects)
        if not (last and row["field"] == "First contact")
        and not (related["candidates"] and row["field"] == "Last contact")]
    facts_before = facts.coverage(notebook.read(record), record)
    if last:
        # The window is whole days, so an investigation straight after another
        # re-gathers the mail the page already cites: 102k tokens to be told
        # it was "already represented as source [21]" (#2015). Retain cited
        # originals only when new exact-thread mail needs comparison.
        from .reader_model import _source_ids
        cited = _source_ids([{"text": notebook.read(record).partition("\n## Sources\n")[2]}])
        fresh = [item for item in items if not item.get("source") or item["source"] not in cited]
        if related["candidates"] and any(item.get("relationship_scope") for item in fresh):
            coverage.append("Related-domain comparison: previously cited primary correspondence retained "
                            "to check offer dates and terms against the newly gathered contact context")
        else:
            comparison = _mail_comparison(root, record, search_handles, items, fresh, cited, subscriptions,
                                          sent_only=sent_only)
            compared = {item["source"] for item in comparison}
            skipped = sum(item.get("source") in cited and item.get("source") not in compared for item in items)
            if skipped:
                coverage.append(f"{skipped} gathered item(s) already cited on the page, not re-read")
            if comparison:
                coverage.append(f"Update material: {len(fresh)} newly supplied source(s), "
                                f"{len(comparison)} previously cited mail source(s) retained for exact "
                                "provider-thread comparison; comparison is old evidence, not new contact")
            items = [*fresh, *comparison]
    if last and not items and not record.startswith("projects/"):
        feedback_result = None if prepare_only else _feedback_without_new_raw(root, record, config, coverage, runner=runner,
                                                    max_calls=max_calls, read_before=read_before,
                                                    retry_refused=retry_refused, stage_progress=stage_progress)
        if feedback_result is not None:
            return feedback_result
        _keep_facts(notebook, root, record, fact_rows, lock_held=lock_held)
        raise _nothing_new(record, subject, coverage, last)
    gathered_sources = {item["source"] for item in items if item.get("source")}
    refusal = refused_for(root, record)
    if last:
        coverage.append(f"Page last investigated {last.isoformat()}: the existing page is prior context, "
                        "not primary evidence. Newly supplied originals may predate that run. Compare "
                        "exact requests and replies, correct contradicted claims and preserve supported history; "
                        "comparison originals are old evidence, not new contact. Unavailable originals or "
                        "unknown provider threads remain unreviewed; the page is not a substitute original.")
    available_items = len(items)
    project_inputs = (sum(item.get("role") == "user" and str(item.get("source", "")).split(":", 1)[0]
                          in ("codex", "claude-code") for item in items)
                      if record.startswith("projects/") else 0)
    if quick:
        items = quick_evidence(items)
        coverage.append(f"Quick first pass: reviewed {len(items)} of {available_items} gathered items; "
                        "check the local archives for anything not fetched in this pass; "
                        "do not claim comprehensive coverage or resolve unsupported conflicts.")
    gathered_items = len(items)
    leads = []
    project_roots = []
    line = None
    if record.startswith("projects/"):
        # The model reads the page's Paths too; a worktree left there is the
        # stale copy it would otherwise quote as current (#1955).
        corrected = collapse_worktree_paths(notebook.read(record))
        if corrected != notebook.read(record):
            notebook.write(record, corrected)
        project_roots = [path for path in project_paths(corrected)[:4] if Path(path).is_dir()]
        from .project_pages import current_line, private
        # A Git project is read at its current line, handed to every round; only
        # a plain folder is read file by file. Sixty whole files of oo-api's
        # working tree took five rounds before one of the owner's messages (2026-10-15).
        line = current_line(corrected)
        leads = [] if line else project_file_inventory(
            corrected, opted_in=opted_in_folders(root) | (frozenset(project_paths(corrected))
                                                        if private(record, corrected) else frozenset()))
        if leads:
            items.append({"role": "project-inventory", "source": "investigation:project-inventory",
                          "text": "Candidate local evidence files, not proof of their contents:\n" +
                                  "\n".join(leads),
                          "timestamp": datetime.now(timezone.utc).isoformat()})
        newest = _newest_session(root, record, corrected)
        for path in ([] if line else project_roots):
            state = checkout_state(path, newest)
            if state:
                items.append({"role": "checkout-state", "source": f"git:{path}:checkout-state", "text": state,
                              "timestamp": datetime.now(timezone.utc).isoformat()})
    if not gathered_items and not leads and not project_roots:
        feedback_result = None if prepare_only else _feedback_without_new_raw(root, record, config, coverage, runner=runner,
                                                    max_calls=max_calls, read_before=read_before,
                                                    retry_refused=retry_refused, stage_progress=stage_progress)
        if feedback_result is not None:
            return feedback_result
        # Nothing about the subject, so nothing to write from: the page and the
        # coverage note are not material (#1974).
        raise _nothing_found(record, subject, coverage, me=sent_only)
    if stage_progress:
        stage_progress("preparing evidence", len(items))
    from .inquiry import inquiry_routed
    original_material = None
    if inquiry_routed(root):
        import uuid

        original_material = directory / "originals.json" if directory else state_path(root, f"evidence/{uuid.uuid4().hex}.json")
    # Room for the material after the page, the coverage and the Skill itself.
    from .runner import instructions, page_kind_of, run_stage
    # The instructions this page's turn is actually given (task_prompt), not
    # the no-page-kind worst case, which carries every page shape and the CLI
    # reference and left ~33k characters less room for material.
    overhead = (len(instructions("investigate", page_kind=page_kind_of(record), owner=sent_only))
                + len(notebook.read(record)) + len(company_note) + 4000)
    room = config["limits"]["input_chars_per_batch"] - overhead - len(owner_packet)
    from .tier import current
    summary = not prepare_only and current(root, config) == "summary"
    if summary:
        # A plain model reads nothing it is not handed: the page's whole
        # material travels in the one prompt, so it must fit there (#1847).
        from .runner import INLINE_LIMIT
        room = min(room, INLINE_LIMIT - overhead - len(owner_packet))
    repository_items, line_items = [], []
    if record.startswith("projects/"):
        from .project_pages import FILE_SNAPSHOT_CHARS, current_line_packet, repository_snapshots, retain_repository_context
        if line:
            line_items = repository_snapshots(current_line_packet(
                *line, datetime.now(timezone.utc).isoformat(), newest))
            corrected = prefill_project_dates(notebook.read(record), line_items)
            if corrected != notebook.read(record):
                # NO CHANGE or a failed turn still leaves these cited dates on the page (2026-10-15).
                with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
                    retain_repository_context(root, line_items,
                                              {i['source'] for i in line_items if i['role'] == 'recent-commits'})
                    notebook.write(record, corrected)
        states = [item for item in items if item.get("role") == "checkout-state"]
        items = [item for item in items if item.get("role") != "checkout-state"]
        files = project_file_texts(leads) if summary else project_file_texts(
            leads, max_files=len(leads), chars_per_file=FILE_SNAPSHOT_CHARS)
        repository_items = line_items + repository_snapshots(states + files)
        if last and not gathered_items:
            supplied = read_json(state_path(root, f"projects/{Path(record).stem}/file-inventory.json"), {})
            previous = supplied.get("provided_sources")
            same = (set(previous) == {item["source"] for item in repository_items}) if previous is not None else all(
                item["source"] in cited for item in repository_items)
            if same:
                feedback_result = None if prepare_only else _feedback_without_new_raw(root, record, config, coverage, runner=runner,
                                                            max_calls=max_calls, read_before=read_before,
                                                            retry_refused=retry_refused, stage_progress=stage_progress)
                if feedback_result is not None:
                    return feedback_result
                raise _nothing_new(record, subject, coverage, last)
        items += repository_items[len(line_items):]
    gathered_sources.update(item["source"] for item in repository_items)
    if not retry_refused and refusal and gathered_sources and gathered_sources <= set(refusal["sources"]):
        raise _refused_again(record, subject, refusal)
    if room <= 0:
        raise RemError("Configured input limit cannot fit the current page and investigation Skill")
    from .service import notebook_zone
    items = with_local_times(items, notebook_zone(read_config(root, validated=False)))
    gathered_chars = sum(len(json.dumps(i, ensure_ascii=False)) for i in items)
    usage_by_stage = {}
    synthesis_calls = 3 if inquiry_routed(root) else 1
    if max_calls is not None and max_calls < synthesis_calls:
        raise RemError("Insufficient call budget for investigation; page preserved")
    now = datetime.now(timezone.utc).isoformat()
    original_items = items
    evidence_items = items
    evidence_dir = None
    in_rounds = False
    if gathered_chars > room and summary:
        # A summary-tier model cannot search files (#1847), so it is handed
        # digests of the material in order, the shape investigation had before #1850.
        from .inquiry import stage_config
        items, usage_by_stage["extract"] = digest_in_chunks(
            items, stage_config(root, config, "extract"), extractor, root=root,
            max_calls=None if max_calls is None else max_calls - synthesis_calls, progress=stage_progress)
        coverage.append(f"digest: {gathered_chars:,} chars gathered (~{gathered_chars // 4:,} tokens), over the "
                        f"{room:,}-char room for one summary-tier turn; summarised in {len(items)} chunk(s) first")
        if not items:
            # Every digest said there was nothing worth keeping: the page turn
            # would have only the page and this note to write from.
            raise _nothing_found(record, subject, coverage, me=sent_only, digested=True,
                                 usage=usage_by_stage["extract"] or None)
    elif gathered_chars > room and not quick and (rounds or config["limits"]["investigation_rounds"]) > 1:
        # Read in rounds once the turn's context is known, below (#2314).
        in_rounds = True
        coverage.append(f"evidence: {gathered_chars:,} chars gathered (~{gathered_chars // 4:,} tokens), over the "
                        f"{room:,}-char room for one turn; read in rounds, every item in full")
    elif gathered_chars > room:
        if stage_progress:
            stage_progress("writing evidence files")
        # Too much for one turn. Not "keep the newest and drop the rest": the
        # oldest mail is where a relationship's terms were set. And not
        # "summarise it all first" either: that was 39 digest calls and 75
        # minutes for the owner's page (#1850). The material goes into files
        # and the one investigate turn searches them for what the page needs.
        import shutil
        import uuid

        from .evidence import write_evidence
        evidence_dir = directory / "evidence" if directory else state_path(root, f"evidence/{uuid.uuid4().hex}")
        shutil.rmtree(evidence_dir, ignore_errors=True)
        laid_out = write_evidence(evidence_dir, items)
        index_text = laid_out["index"].read_text(encoding="utf-8")
        shown = index_text if len(index_text) <= room // 2 else (
            index_text[:room // 2] + f"\n[Index continues in {laid_out['index']}; read the rest there.]\n")
        items = [{"role": "evidence-index", "source": "investigation:evidence", "timestamp": now,
                  "file": str(laid_out["index"]), "sources": laid_out["sources"],
                  "originals": str(laid_out["originals"]),
                  "text": (f"The gathered evidence ({len(laid_out['sources'])} items, {laid_out['chars']:,} "
                           f"characters) did not fit one turn and has NOT been summarised. It is in files under "
                           f"{evidence_dir}. Each file is a month of one mailbox, an attachment, a session or "
                           "a chat, normally grouped near 40k characters (one large source may be longer): read the files that matter whole, newest first, rather "
                           "than many small pieces (every tool call re-sends this whole turn); use rg to find "
                           "which files. Cite the source id from the `###` heading of each entry you rely on. "
                           "In your final reply, list the files you read and the questions left open.\n\n"
                           + shown)}]
        coverage.append(f"evidence: {gathered_chars:,} chars gathered (~{gathered_chars // 4:,} tokens), over the "
                        f"{room:,}-char room for one turn; written to {laid_out['files']} files and searched, "
                        "not summarised first")
    elif not record.startswith("projects/"):
        # One turn reads it all; thread by thread, each reply sits under its ask.
        items = by_thread(items)
    from .page_review import normalize
    if original_material:
        write_json(original_material, original_items)
    # `sent_only` is `investigate me`: the owner's own page, with its own spec (#2008).
    def page_item(text):
        ask = (f"The page as it stands, at {record}. Append to it as the update note says; keep every line:"
               if append else f"The page as it stands, at {record}. Fill its Unknowns, update what "
                              "has moved, keep what is right:")
        return {"role": "page", "record": record, **({"owner": True} if sent_only else {}),
                **({"append": True} if append else {}),
                "text": f"{ask}\n\n{normalize(record, text, owner=sent_only)}",
                "timestamp": now, "source": "investigation:page"}

    # What the owner did in the day and what he closed on this page (#3174): settled input, not material to cite.
    from .owner_today import note as owner_note
    from .threads import closed_note
    owner_text = "\n\n".join(part for part in (owner_note(root, record), closed_note(root, record)) if part)
    prompt_items = [page_item(notebook.read(record))] + (
        [{"role": "round", "source": "investigation:append", "timestamp": now, "text": append_note(root, last)}]
        if append else []) + (
        [{"role": "owner-today", "source": "investigation:owner-today", "timestamp": now, "text": owner_text}]
        if owner_text else []) + (
        [{"role": "own-company", "source": "investigation:own-company", "timestamp": now, "text": company_note}]
        if company_note else []) + ([{"role": "project-repositories", "source": "investigation:project-repositories",
           "paths": project_roots, "timestamp": now, "text": _repositories_note(project_roots, line)}]
         if project_roots else []) + line_items + (
        [{"role": "project-input-scope", "source": "investigation:project-scope", "inputs_read": 0,
           "timestamp": now, "text": "No coding-session input was assigned to this project in this run. "
           "Repository snapshots show dated file content, not current user work. Leave Insight and Open "
           "threads as bare Unknown; describe historical file notes with their dates in Where it stands. "
           "This is run scope, not an original source; do not cite it."}]
         if record.startswith("projects/") and project_inputs == 0 else []) + ([] if record.startswith("projects/") else [
        {"role": "coverage", "text": "Sources searched for handles " + ", ".join(search_handles) + ":\n"
                             + "\n".join(coverage), "timestamp": now, "source": "investigation:coverage"},
    ]) + ([{"role": "org-contact-context", "source": "investigation:org-contact-context", "timestamp": now,
           "candidates": related["candidates"], "text": "These domain pages share a canonical contact candidate. "
           "The map may have grouped addresses by display name; this is not proof of common person, company "
           "or legal identity. Compare the dated primary messages before using cross-domain terms or closing "
           "threads. Notebook links are context, not evidence; keep distinct offers and unresolved identity explicit."}]
         if related["candidates"] else []) + ([{"role": "org-pages", "source": "investigation:org-pages", "timestamp": now,
           "text": "Organisation pages this notebook already has"
                   + (" for the subject's mail domains" if record.startswith("people/") else "")
                   + ". Where the material shows the subject belongs to one, write its field (Company, or "
                     "Organisation on a project page) as a link, [Name](../orgs/<file>.md). Context, not "
                     "evidence:\n" + "\n".join(f"- {line}" for line in linkable)}]
         if (linkable := org_pages(notebook, record, handles)) else []) + (
        [{"role": "recent-projects", "source": "investigation:recent-projects", "timestamp": now, "text": recent}]
         if sent_only and (recent := recent_projects(root)) else []) + (
        [{"role": "owner-work-evidence", "source": "investigation:owner-work-evidence",
          "timestamp": now, "text": owner_packet,
          "sources": re.findall(r"(?m)^### (\S+) —", owner_packet)}] if owner_packet else []) + (
        [{"role": "quick-first-pass", "source": "investigation:quick-scope",
           "timestamp": now, "text": "This is a partial first pass. Inspect relevant local sources "
                                     "and state remaining coverage limits in your final reply, not on the page."}]
         if quick else []) + ([facts_item(fact_rows, config["schedule"]["timezone"])] if fact_rows else []) + items
    if original_material:
        prompt_items.append({"role": "original_evidence", "source": "investigation:original-evidence",
                             "text": f"Original uncompressed evidence is retained at {original_material}. Read it to check summaries and counterevidence.",
                             "file": str(original_material), "timestamp": now})
    # Both runners are `co ai`: it is the orchestrator, and the runner setting
    # only picks which harness answers the Skill -- our own loop, or Codex
    # delegated through `co ai --harness codex`. Either one can reach the web.
    if runner is None:
        runner = partial(run_stage, search=mail_search(clients, root, known_addresses(root))) if clients else run_stage
    if stage_progress:
        stage_progress("writing investigation")
    parts, context = [items], prompt_items[1:len(prompt_items) - len(items)]
    if in_rounds:
        context = prompt_items[1:len(prompt_items) - len(items)]
        parts = evidence_rounds(items, _round_room(record, sent_only, [prompt_items[0], *context]))
        parts, older = rounds_to_read(parts, rounds or config["limits"]["investigation_rounds"], read_before)
        if not parts:
            raise NothingNew(f"Nothing dated before {read_before} for {subject}. No model was called; "
                             f"{record} is unchanged.")
        if older:
            # Past the round cap, the rest of the material is still searchable from the first round.
            import uuid
            from .evidence import write_evidence
            evidence_dir = directory / "evidence" if directory else state_path(root, f"evidence/{uuid.uuid4().hex}")
            laid_out = write_evidence(evidence_dir, [i for part in older for i in part])
            parts[0].insert(0, {"role": "evidence-index", "source": "investigation:evidence", "timestamp": now,
                                "file": str(laid_out["index"]), "sources": laid_out["sources"],
                                "originals": str(laid_out["originals"]),
                                "text": f"The rest of the material, not in these rounds, is in files under {evidence_dir}; "
                                        f"search it with rg when a lead goes back further. Index: {laid_out['index']}"})
        coverage.append(f"rounds: {len(parts)} parts read in full" + (
            f", {sum(map(len, older))} other items searchable in files" if older else ""))
    if prepare_only:
        return {"record": record, "parts": parts, "context": context, "page": prompt_items[0],
                "number": 1, "ledgers": [], "leads": [], "refused_sources": [], "refused_rounds": [],
                "changed": [], "edited": False, "multi": in_rounds, "append": append,
                "searched": searched_sources(coverage), "repository_items": repository_items,
                "session_items": original_items, "project_inputs": project_inputs, "days": days}
    try:
        if in_rounds:
            result = run_rounds(runner, notebook, record, page_item, context, parts, config, stage_progress,
                                append=append)
        else:
            result = runner(notebook, prompt_items, config, stage="investigate")
            quote = None if append else quote_pass(runner, notebook, record, [items], config, stage_progress,
                                                   prompt_items)
            if quote:
                from .runner import _add_usage
                result = {**result, "usage": _add_usage(result.get("usage"), quote.get("usage")),
                          "changed": sorted({*result.get("changed", []), *quote["changed"]}),
                          "quote_turn": quote["counts"]}
    except RemError as error:
        if "rejected" in str(error):
            remember_refusal(root, record, list(gathered_sources), str(error), stage="investigate")
        raise
    else:
        forget_refusal(root, record)
        if result.get("refused_sources"):
            # The page was accepted, but a refused round's material was read by no
            # later round: Corin Marsh's [27],[28] and Briar's citation 22 went nowhere
            # (2026-10-10, 10-12). It stays in the ledger for the daily retry.
            remember_refusal(root, record, result["refused_sources"], result["refused_rounds"][0],
                             stage="investigation round")
    finally:
        # Copies of private mail do not accumulate under .state, run after run;
        # the report keeps which files were read. The routed run's uncompressed
        # copy is one too, and was left behind every time.
        if evidence_dir is not None:
            import shutil
            shutil.rmtree(evidence_dir, ignore_errors=True)
        if original_material is not None:
            original_material.unlink(missing_ok=True)
    if stage_progress:
        stage_progress("recording result")
    usage_by_stage["investigate"] = result.get("usage")
    total = {}
    for stage_usage in usage_by_stage.values():
        for key, value in (stage_usage or {}).items():
            total[key] = total.get(key, 0) + value
    # The status line names the sources this code searched. Whether the web
    # was reached is the Skill's to report, on the page: a real run (2026-09-14)
    # had `co browser` fail inside the thread while this line still said "web".
    from .project_material import page_state
    record_result(root, notebook, record, result.get("review_candidates", []),
                  searched_sources(coverage), changed=record in result.get("changed", []),
                  repository_items=repository_items,
                  session_items=original_items,
                  hierarchy_evidence=fact_rows,
                  project_coverage={"inputs_read": project_inputs,
                                    "inputs_available": page_state(root, record).get("messages", 0),
                                    "days": days, "scope": "archived"}
                  if record.startswith("projects/") else None)
    from .reader_model import _source_ids
    from .project_pages import repository_context
    cited_live = []
    for source in _source_ids([{"text": notebook.read(record)}]):
        if source.startswith(("file:", "git:")) and (context := repository_context(root, source)):
            cited_live.append({"source": source,
                               "file": source[5:].rsplit("@", 1)[0] if source.startswith("file:") else source,
                               "timestamp": context["time"], "captured_at": context["captured_at"]})
    return {"record": record, "items": len(items), "items_available": available_items,
            "mode": "append" if append else "write",
            "quick": quick, "chars_gathered": gathered_chars,
            "tokens_estimated_in": gathered_chars // 4, "coverage": coverage,
            "changed": result.get("changed", []), "usage": total or None,
            "usage_by_stage": usage_by_stage, "report": result.get("report", ""), "threads": result.get("threads", []),
            "hedged_lines": result.get("hedged_lines"), "quote_turn": result.get("quote_turn"),
            "rounds": result.get("rounds"),
            "repaired_rounds": result.get("repaired_rounds", 0),
            "refused_rounds": result.get("refused_rounds"),
            "evidence": cited_live + [{key: item[key] for key in ("source", "file", "timestamp", "captured_at", "origin", "paths")
                          if key in item} for item in [*prompt_items, *evidence_items]
                         if item.get("source") and item.get("role") not in ("evidence-index", "original_evidence")],
            "facts": {"before": facts_before, "after": facts.coverage(notebook.read(record), record),
                      "extracted": sum(1 for row in fact_rows if row["field"] in facts.fields(record))},
            "instructions_chars": {"investigate": result.get("instructions_chars")}}


def _repositories_note(roots: list[str], line) -> str:
    note = "Live local repository paths for direct inspection: " + ", ".join(roots) + ". "
    if not line:
        return note + ("Use git log, git show, README.md, pyproject.toml and package.json where present; "
                       "cite verifiable source IDs and revisions.")
    folder, ref, revision = line
    return note + (f"The project's current line is {ref} at {revision}; the working tree may be an older branch. "
                   f"Read files there with `git -C {folder} show {revision}:<file>` and cite "
                   f"`git:{folder}:{revision}:<file>`. Find how a request ended with `git -C {folder} log "
                   f"--all --grep` and the branch names in the supplied history.")


def record_result(root, notebook, record: str, review_candidates: list, searched: list[str],
                  *, changed: bool = False, repository_items=(), session_items=(), skill_records=(),
                  project_coverage=None, hierarchy_evidence=(), lock_held=False) -> None:
    """Keep what a finished investigation proposed and mark its page investigated.

    It waits for the lock: the model turn is already paid for, and with several
    pages in flight (the first run writes four at once) two finish together.
    """
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        from .reviews import ingest
        ingest(root, review_candidates)
        if changed:
            from .project_pages import retain_repository_context
            from .reader_model import _source_ids
            cited = _source_ids([{"text": notebook.read(record)}])
            retain_repository_context(root, repository_items, cited)
            from .project_material import retain_cited_sessions
            retain_cited_sessions(root, session_items, cited)
            from .skill_runs import retain_skill_records
            retain_skill_records(root, skill_records, cited)
            page = notebook.read(record)
            if drop_map_count(page) != page:
                notebook.write(record, drop_map_count(page))
        if changed and record.startswith(('people/', 'orgs/')):
            from .org_inference import infer, apply
            apply(notebook, infer(notebook, record, hierarchy_evidence), lock_held=True)
        notebook.note_investigation(record, ", ".join(searched))
        if project_coverage:
            from .project_material import page_state
            path = state_path(root, f"projects/{Path(record).stem}/state.json")
            state = page_state(root, record)
            state["last_page_coverage"] = project_coverage
            write_json(path, state)
        if repository_items and record.startswith("projects/"):
            write_json(state_path(root, f"projects/{Path(record).stem}/file-inventory.json"), {
                "provided_sources": sorted({item["source"] for item in repository_items}),
                "scope": "Material supplied in the completed investigation; not proof every file was read."})
        from .store import refresh_safely
        refresh_safely(root)

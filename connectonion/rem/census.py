"""What is in the notebook, counted once for every screen (#2008).

The reader said "174 with findings" when three pages had been written -- a
mapped skill page shows its description, a mapped project page its paths, and
the page's own JavaScript took both for findings. People were 76 on one screen
and 82 on another, skills 159 and 152, because each screen chose for itself
which pages to leave out. `co rem status` and the reader now both ask here:

- counted: people, projects, organisations and skill catalog pages; not the
  pages held for review, not services still on a people page, not the skills
  index, and one page per skill title;
- written: the page's status line no longer says "not investigated yet" (a
  merge keeps the investigated page's status, so a merged page is written
  exactly when what it kept was);
- last activity: the page's own dates (last contact, last session, last
  investigation), never the file's mtime, which is when the last map rewrote it.

The reader still said 1323, 1352 and 1359 people, and 51 and 73 organisations, on four pages (#3538): People summed
its source chips, the graph counted every node it drew (services, held pages and the owner among them), and Orgs
counted its top-level rows. Each total is now one named definition here, and the reader carries them (`totals`):

- people_pages: the people known, every listed people page but the owner's own;
- people_with_edges: of those, the ones the knowledge graph links to anything;
- orgs_with_page: the organisations known, every listed organisation page, a unit inside another included.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from posixpath import normpath

from .files import Notebook, read_json, state_path

CATEGORIES = ("people", "projects", "orgs", "skills", "sessions", "knowledge")
DAY = r"(\d{4}-\d{2}-\d{2})"
# Dates that say when something happened, as each kind of page writes them.
ACTIVITY = re.compile(
    rf"\bLast contact:\s*{DAY}"                       # an investigated person's lead
    rf"|\blast:\s*{DAY}"                              # a mapped person's History
    rf"|^- Last seen:\s*{DAY}"                        # a project's last session
    rf"|\blast on\s*{DAY}", re.I | re.M)               # a skill's last invocation
# When the notebook last worked on the page: the date to show only when the page names no activity.
WORKED = re.compile(rf"^Investigation:.*?\b(?:investigated|written|updated)\s+{DAY}", re.M)
PROJECT_ACTIVITY = re.compile(rf"^- Last activity:\s*{DAY}", re.I | re.M)


def written(page: str) -> bool:
    """Someone or a model wrote it: not map output alone."""
    from .merge import mapped_only
    return not mapped_only(page)


def last_activity(page: str) -> str:
    """The latest date the page itself gives for activity, else its last investigation, or ''."""
    explicit = PROJECT_ACTIVITY.findall(page)
    if explicit:
        return max(explicit)
    days = [day for match in ACTIVITY.finditer(page) for day in match.groups() if day]
    return max(days, default="") or max(WORKED.findall(page), default="")


def _counted(record: str) -> bool:
    category = record.split("/")[0]
    if category == "skills":
        return record.startswith("skills/catalog/") and record != "skills/catalog/index.md"
    return category in CATEGORIES


# A vendor's ticket desk answers, so its thread is two-way and the map's direction
# rule kept it a person; it led People titled with its own domain (#3004).
# #3157 adds the desks and bots that read as people on the owner's notebook: a shop's ordering inbox, a
# notifications sender, a booking desk, and an agent's own mailbox (software writing, not a person).
# A desk word may follow one prefix ("acme.orders@", "team-notifications@": rc35 hunt, an order-intake mailbox was 未知姓名).
DESK = re.compile(r"^(?:[a-z0-9]+[._-])?(?:support|help|helpdesk|service|customer-?service|customer-?care|care|billing|"
                  r"tickets?|no-?reply|do-?not-?reply|orders?|sales|accounts?|bookings?|enquir(?:y|ies)|inquir(?:y|ies)|"
                  r"reservations?|notifications?|notify|alerts?|updates?|0x[0-9a-f]{6,})(?:\+[^@]*)?@", re.I)
BARE_DOMAIN = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}$", re.I)
# The page says it is not a person in its own Role line: an inbox, an agent's mailbox, or an AI assistant that
# writes on someone's behalf (rc34 check). A human "executive assistant" or someone who works on agents stays a person.
NOT_PERSON_ROLE = re.compile(r"^- Role:\s*(?:not a person\b|(?:an? |the )?(?:agent mailbox|ai (?:assistant|agent)|"
                             r"virtual assistant|chat ?bot|bot)\b)", re.I | re.M)
# A Role line that says the subject *is* a mailbox: the words open the value or a parenthesis, as in "Automated
# order-intake and result mailbox for …" or "Building management (shared mailbox used by successive managers)"
# (rc35 check: both still led People as 未知姓名 rows). Mailbox words later in the line describe what a person does
# ("Team lead managing a shared mailbox": "team" opens it, but a verb sits between), so they keep the page a person.
MAILBOX_ROLE = re.compile(r"^- Role:\s*(?:[^\n(]*\()?(?:(?:automated|shared|team|agent|account|order[- ]intake)\b"
                          r"(?:(?!\w+ing\b)[^\n;()]){0,40}?\b(?:mail ?box|inbox)|(?:mail ?box|inbox) (?:for|used for))\b", re.I | re.M)
# A company's or fund's name: it ends in a legal or fund word (rc34 check: "… Ventures" listed as a person).
COMPANY_NAME = re.compile(r"(?:^|\s)(?:Ventures|Capital|Holdings|Pty\.? Ltd\.?|Pty|Ltd\.?|Limited|Inc\.?|LLC|GmbH|Corp\.?)\s*$")


# An organisation whose page says it provides an assistant, agent, bot or automated service (rc35 check: a company's
# assistant mailed from the company's domain and led People). Only the names its page gives that assistant are
# machines; a human at the same company stays a person unless the page names them as the assistant.
ASSISTANT_ORG = re.compile(r"\b(?:AI (?:assistant|agent)s?|virtual assistants?|chat ?bots?|bots?|automated (?:service|assistant|agent)s?|"
                           r"assistant service)\b", re.I)
_NAME = r"[“\"']?([A-Z][\w-]{1,30})[”\"']?"
ASSISTANT_NAMED = (re.compile(r"\b(?:automated|AI|bot)\s+" + _NAME + r"\s+(?:assistant|agent|bot)\b"),
                   re.compile(r"[“\"']([A-Z][\w-]{1,30})[”\"'],?\s+(?:an?|the|its|their)\s+(?:AI\s+|automated\s+)?(?:assistant|agent|bot)\b"),
                   re.compile(r"\b(?:assistant|agent|bot)\s+(?:service\s+)?(?:called|named)\s+(?:an?\s+)?" + _NAME))


def assistant_orgs(records: list[dict]) -> list[tuple[set, set]]:
    """[(the org's domains, the casefolded names its page gives its assistant)] for orgs that describe one."""
    found = []
    for page in records:
        text = page.get('text') or ''
        if not page['path'].startswith('orgs/'):
            continue
        does = re.search(r'^- What they do:\s*(.+)$', text, re.M)
        intro = re.search(r'^## Who they are\s*\n(.+)', text, re.M)
        if not ASSISTANT_ORG.search(' '.join(part[1] for part in (does, intro) if part)):
            continue
        domains = re.search(r'^## Domains\s*\n((?:- .*\n?)+)', text, re.M)
        hosts = {match.casefold() for match in re.findall(r'^- ((?:[\w-]+\.)+[a-z]{2,})', domains[1] if domains else '', re.M | re.I)}
        names = {name.casefold() for pattern in ASSISTANT_NAMED for name in pattern.findall(text)}
        if hosts and names:
            found.append((hosts, names))
    return found


def assistant_contact(name: str, address: str, orgs: list[tuple[set, set]]) -> bool:
    """An address from such an org's domain whose name (or mailbox) is the assistant its page names."""
    local, _, host = address.casefold().partition('@')
    return any((host in hosts or any(host.endswith('.' + h) for h in hosts)) and (name.strip().casefold() in names or local in names)
               for hosts, names in orgs)


def non_person(title: str, text: str, emails: list[str], row: dict | None, automated: set) -> bool:
    """Explicit entity/desk identity or the existing service rules, even after writing."""
    from .map import service_page
    from .scan import institutional_name
    return bool(re.search(r'^## Domains\s*$', text, re.M)
                or re.search(r'\bshared mailbox\b', title, re.I)
                or BARE_DOMAIN.match(title) or (emails and all(DESK.match(address) for address in emails))
                or institutional_name(title) or service_page(title, emails, row, automated)
                or NOT_PERSON_ROLE.search(text) or MAILBOX_ROLE.search(text) or COMPANY_NAME.search(title))


def _chat_handles(text) -> list[str]:
    """The chat handles a person page lists on its Handles line (a WeChat id), casefolded; no addresses. Not Also
    known as: names sit there too, and a name is never marked, so it would keep a marked page a person."""
    from .files import CHAT_HANDLE, CITATION
    found = []
    for line in text.splitlines()[:40]:
        label, _, value = line.strip().lstrip('-').strip().partition(':')
        if label.strip().casefold() == 'handles':
            # An investigated page cites its line ("wxid_x [1]"); the citation is not part of the handle.
            items = [item.strip() for item in CITATION.sub('', value).split(',')]
            found += [item.casefold() for item in items if CHAT_HANDLE.fullmatch(item)]
    return found


def is_machine(title, text, emails, row, automated, marks, orgs, handles=()) -> bool:
    """The owner's 是人 / 不是人 first (any address or chat handle marked a person keeps the page a person); then
    the rules, which read mail addresses only. A page with no address (WeChat only) is marked by its chat handles
    (#3339); a page with an address keeps reading its addresses alone, so an extra handle never blocks a mark."""
    ids = list(emails) or list(handles)
    said = {marks.get(address) for address in ids} - {None}
    if 'person' in said:
        return False
    if ids and said == {'not-person'} and all(address in marks for address in ids):
        return True
    return non_person(title, text, emails, row, automated) or any(assistant_contact(title, address, orgs) for address in emails)


def pages(root: Path, *, records: list[dict] | None = None) -> dict:
    """{record: {category, written, last, held, service, duplicate}} for every counted page.

    Read once per page build or status (tags.held): `co rem status` called it eight times, each reading every
    page, at 1,352 people. Every caller gets its own copy of the rows, so one caller's edits never reach another.
    """
    if records is not None:
        return _pages(root, records=records)
    from .tags import once
    found = once(root, "census_pages", lambda: _pages(root, records=None))
    return {record: dict(row) for record, row in found.items()}


def _pages(root: Path, *, records: list[dict] | None = None) -> dict:
    from .map import needs_review
    notebook = Notebook(root)
    state = read_json(state_path(root, "map.json"), {})
    # Rows with an address: the owner's row names only the record.
    rows = {row.get("record"): row for row in state.get("people", []) if row.get("record") and row.get("address")}
    automated = {row["address"].casefold() for row in state.get("automated_correspondents", [])
                 if row.get("address")}
    owner = (state.get("owner") or {}).get("record")
    from .files import EMAIL, EMAIL_LABELS
    if records is None:
        records = [{"path": path, "text": notebook.read(path)} for path in notebook.list()]
    from .threads import person_marks
    held, titles, found = needs_review(root), set(), {}
    marks, orgs = person_marks(root), assistant_orgs(records)
    for page in records:
        record, text = page['path'], page['text']
        if not _counted(record):
            continue
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), record)
        category = record.split("/")[0]
        emails = [address.casefold() for line in text.splitlines()[:40]
                  if line.strip().lstrip('-').strip().casefold().startswith(EMAIL_LABELS)
                  for address in EMAIL.findall(line)] if category == 'people' else []
        handles = _chat_handles(text) if category == 'people' else []
        duplicate = category == "skills" and title.casefold() in titles
        if category == "skills":
            titles.add(title.casefold())
        session_day = re.search(rf"^- Date:\s*{DAY}$", text, re.M) if category == "sessions" else None
        found[record] = {
            "category": category, "written": category == "sessions" or written(text),
            "last": (session_day[1] if session_day else "") if category == "sessions" else last_activity(text),
            "held": record in held, "duplicate": duplicate, "owner": record == owner,
            "service": category == 'people' and record != owner and is_machine(title, text, emails, rows.get(record), automated, marks, orgs, handles)}
        # An assistant or one the owner called 不是人: the reader lists it under agents and services, with 是人.
        found[record]["agent"] = found[record]["service"] and (
            any(marks.get(address) == 'not-person' for address in (emails or handles)) or any(assistant_contact(title, address, orgs) for address in emails))
    return found


def listed(entry: dict) -> bool:
    return not (entry["held"] or entry["service"] or entry["duplicate"])


def people_pages(found: dict) -> set[str]:
    """The people known: listed people pages, without the owner's own (he is not one of the people he knows)."""
    return {record for record, entry in found.items()
            if entry["category"] == "people" and listed(entry) and not entry.get("owner")}


def orgs_with_page(found: dict) -> set[str]:
    """The organisations known: every listed organisation page, a unit inside another organisation included."""
    return {record for record, entry in found.items() if entry["category"] == "orgs" and listed(entry)}


def with_edges(records: set[str], graph: dict) -> set[str]:
    """Of these pages, the ones the knowledge graph links to anything; a tag's edge counts, since the map draws it."""
    edges = [*graph.get("edges", []), *(graph.get("tags") or {}).get("edges", [])]
    return records & {end for edge in edges for end in (edge["source"], edge["target"])}


def people_with_edges(found: dict, graph: dict) -> set[str]:
    """The people known whom the graph links to anything: the people its sentence counts."""
    return with_edges(people_pages(found), graph)


def totals(found: dict, graph: dict) -> dict:
    """The numbers every reader surface shows for people and organisations, each under its one definition."""
    people, orgs = people_pages(found), orgs_with_page(found)
    return {"people": {"pages": len(people), "with_edges": len(people_with_edges(found, graph))},
            "orgs": {"pages": len(orgs), "with_edges": len(with_edges(orgs, graph))}}


def counts(root: Path, found: dict | None = None) -> dict:
    """Pages per category: mapped (every listed page) and written."""
    found = pages(root) if found is None else found
    result = {category: {"mapped": 0, "written": 0} for category in CATEGORIES}
    for entry in found.values():
        if listed(entry):
            result[entry["category"]]["mapped"] += 1
            result[entry["category"]]["written"] += entry["written"]
    return result


def people_coverage(root: Path) -> dict:
    """Qualifying correspondents across the archive, grouped by existing person page.

    Count From/To/Cc the same way scan_people does, rather than freezing coverage
    at init. Several addresses on one person page count as one person.
    """
    from .mail import _address, _addresses
    from .mail_archive import mail_metadata
    from .map import worth_a_page
    from .store_messages import owner_addresses
    mine, book, found = owner_addresses(root), Notebook(root), pages(root)
    owner = (read_json(state_path(root, "map.json"), {}).get("owner") or {}).get("record")
    paged = {address: person["path"] for person in book.people() if person["path"] != owner
             and listed(found[person["path"]]) for address in person["emails"]}
    totals = {}
    for row in mail_metadata(root):
        sender = _address(row.get("from", ""))
        recipients = set(_addresses(row.get("to")) + _addresses(row.get("cc")))
        outgoing = sender in mine or "@" not in sender
        contacts = recipients if outgoing else {sender}
        for address in contacts - mine:
            if "@" not in address:
                continue
            key = paged.get(address, address)
            sent, received = totals.get(key, (0, 0))
            totals[key] = sent + outgoing, received + (not outgoing)
    qualifying = {key for key, (sent, received) in totals.items() if worth_a_page(sent, received)}
    covered = len(qualifying & set(paged.values()))
    return {"total": len(qualifying), "covered": covered, "missing": len(qualifying) - covered}


# Open threads, read the way the reader reads them (reader.html owing(),
# isCalm() and threads()), so `co rem status` says the number the reader's
# home shows as "waiting on you". The earliest phrase that says who must act
# decides a thread's direction; a page names the owner as "the user", "you"
# or by first name.
CALM = re.compile(r"^(?:nothing (?:open|owed|outstanding|pending)|none(?:\s+(?:identified|open|outstanding|known|as of))?"
                  r"\b(?![-\w])|no (?:explicit |known |confirmed |current )?(?:open|outstanding|pending)\b"
                  r"|no work is (?:confirmed )?pending\b)", re.I)
NOT_A_THREAD = re.compile(r"^(?:unknown\b|no (?:confirmed|known) pending work\b)", re.I)
# What known() drops from a section before anything reads it: unknown answers and mapping's placeholders.
UNKNOWN_LINE = re.compile(r"^\s*(?:[-*]\s*)?(?:[^:\n]{1,40}:\s*)?(?:unknown|not known)(?:\s*(?:[—(:.;-]|\[\d+\]).*)?\s*$", re.I)
EXPLAINED = re.compile(r"^\s*(?:[-*]\s*)?Unknown\s*[—:.()]\s*\S", re.I)
UNFILLED_LINE = re.compile(r"^Unknown\s*—\s*(?:not investigated yet|not verified)[.;]?\s*(?:\[W?\d+\]\s*)*$", re.I)
PLACEHOLDER = re.compile(r"identity unverified|classification unassessed|^\s*[-*]\s*\(none yet\)\s*$", re.I)
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
THREAD_KINDS = ("people", "orgs", "projects")


def _directions(first_name: str) -> tuple:
    me = "(?:the user|user|you" + (f"|{re.escape(first_name)}" if first_name else "") + ")"
    chasing = (rf"\b{me}\s+(?:asked|asks|requested|requests|reminded|chased|is awaiting|awaits|awaited|"
               rf"is waiting (?:on|for)|was waiting (?:on|for))\s+(?!{me}\b)")
    mine = re.compile(
        rf"\b{me}(?:['’]s)?\s+(?:has |have |had |still )?(?:owes?|owed|promised|offered to|agreed|needs? to|must|"
        rf"should|said (?:he|she|they) would|to (?:send|reply|sign|confirm|pay|review|decide)|has not|have not|"
        rf"hasn't|haven't)\b|^\s*{me}\s*:|\b(?:asks?|asked|requests?|requested|wants|invited)\s+{me}\s+to\b|"
        rf"\b(?:requested|asked for|awaits?|awaiting|waiting (?:on|for))\s+(?:{me}(?:['’]s)?|your)\b|"
        rf"\brequested (?:confirmation|approval|a reply|an answer)\b|\byou owe\b", re.I)
    theirs = re.compile(
        chasing + r"|\b(?:owes?|owed) (?:the user|you)\b|\bwaiting (?:on|for) (?:them|him|her|their)\b|\bunanswered\b"
        r"|\b(?:he|she|they) (?:has|have) not (?:replied|answered|sent|confirmed)\b|\bno reply\b"
        r"|\b[A-Z][\w-]+(?:['’]s)? (?:promised|is expected to|agreed to|owes|said (?:he|she|they) would)\b|\bpromised\b")
    return mine, theirs


def direction(text: str, first_name: str = "") -> str:
    """Who must act: the owner, their counterpart, a third party, or unspecified."""
    # Keep structured prefixes in step with reader.html direction() (UI audit #4).
    me = r"(?:the user|user|you" + (f"|{re.escape(first_name)}" if first_name else "") + ")"
    prefix = re.sub(r"^\s*(?:[-*+]\s+)?", "", text).replace("**", "")
    owner = re.match(rf"^{me}\s+(owes?|asked)\b", prefix, re.I)
    if owner:
        return "theirs" if owner[1].lower() == "asked" else "mine"
    debt = re.match(r"^([^:;!?]+?)\s+(owes?|asked)\s+(.+)", prefix, re.I)
    if debt and re.match(r"^[A-Z]", debt[1]) and 1 <= len(debt[1].split()) <= 6 \
            and not re.search(r",|\b(?:said|would|that|what)\b", debt[1], re.I):
        if re.match(rf"^{me}\b", debt[3], re.I):
            return "mine" if debt[2].lower() == "asked" else "theirs"
        return "third"
    mine, theirs = (pattern.search(text) for pattern in _directions(first_name))
    if not (mine or theirs):
        return "plain"
    if mine and theirs:
        return "mine" if mine.start() <= theirs.start() else "theirs"
    return "mine" if mine else "theirs"


def _kept(line: str) -> bool:
    explained = EXPLAINED.match(line) and not UNFILLED_LINE.match(re.sub(r"^\s*[-*]\s*", "", line))
    return (not UNKNOWN_LINE.match(line) or bool(explained)) and not PLACEHOLDER.search(line)


def threads(page: str) -> list[str]:
    """A page's open threads, one item per list entry, without calm lines."""
    section = re.split(r"^## ", page.partition("\n## Open threads\n")[2], flags=re.M)[0]
    lines = [line for line in re.sub(r"<!--.*?-->", "", section, flags=re.S).splitlines()
             if not line.startswith("Investigation:") and _kept(line)]
    items = []
    for line in lines:
        if LIST_ITEM.match(line) and not re.match(r"^\s{2,}", line):
            items.append(LIST_ITEM.sub("", line, count=1))
        elif line.strip() and items:
            items[-1] += " " + line.strip()
        elif line.strip():
            items.append(line.strip())
    return [item for item in items if not CALM.match(item.replace("*", "").strip())
            and not NOT_A_THREAD.match(item)]


def _thread_dates(text: str, today: date) -> tuple[str, str]:
    # Dates and the 60-day boundary mirror reader.html threads().
    days = re.findall(DAY, text)
    due = re.search(rf"\b(?:due(?:\s+(?:on|is))?|deadline(?:\s+is)?|by)\s*:?\s*{DAY}", text, re.I)
    due = due[1] if due else ""
    since = re.search(rf"\b(?:since|requested(?:\s+on)?|asked(?:\s+on)?)\s*:?\s*{DAY}", text, re.I)
    moved = re.search(rf"\blast moved(?:\s+on)?\s*:?\s*{DAY}", text, re.I)
    since = moved[1] if moved else since[1] if since else next((day for day in days if day != due and day <= today.isoformat()), "")
    return since, due


def _quiet(text: str, today: date) -> bool:
    since, due = _thread_dates(text, today)
    return bool(since and not due and (today - date.fromisoformat(since)).days > 60)


# Source numbers belong to their page; copied promises share the resolved id.
QUOTED_WORDS = re.compile(r'“([^”\n]{6,})”|"([^"\n]{6,})"')
CITATION = re.compile(r"\[(W?\d+)\]")


def _obligation_words(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def _obligation_evidence(item: tuple) -> tuple:
    record, text, sources = item
    from .reader_model import notebook_links
    metadata = re.findall(r'(?:^|\s)- Unit:[ \t]*(.*?)(?=\s- Unit:|$)', text)
    scope = {path for value in metadata for path in notebook_links(record['path'], value)}
    text = re.sub(r'(?:^|\s)- Unit:[ \t]*.*?(?=\s- Unit:|$)', '', text)
    ids = {sources[n] for n in CITATION.findall(text) if n in sources}
    quotes = [_obligation_words(a or b) for a, b in QUOTED_WORDS.findall(text)]
    words = _obligation_words(CITATION.sub("", QUOTED_WORDS.sub("", text)))
    return ids, [q for q in quotes if q], words, scope


def _same_obligation(a: tuple, b: tuple) -> bool:
    if a[3] and b[3] and a[3].isdisjoint(b[3]):
        return False
    return bool(a[0] & b[0]) and (a[2] == b[2] or
                                 any(x in y or y in x for x in a[1] for y in b[1]))


def _thread_groups(items: list) -> list:
    """Connected obligations, preserving the reader's existing sort order."""
    groups, evidence = [], [_obligation_evidence(item) for item in items]
    for i in range(len(items)):
        matches = [group for group in groups
                   if any(_same_obligation(evidence[i], evidence[j]) for j in group)
                   and all(not evidence[i][3] or not evidence[j][3]
                           or not evidence[i][3].isdisjoint(evidence[j][3]) for j in group)]
        scopes = [evidence[j][3] for group in matches for j in group if evidence[j][3]]
        if any(a.isdisjoint(b) for a in scopes for b in scopes):
            matches = []  # An unplaced copy must not bridge two explicitly different units.
        if not matches:
            groups.append([i])
            continue
        matches[0].extend([i] + [j for group in matches[1:] for j in group])
        for group in matches[1:]:
            groups.remove(group)
    return [[items[i] for i in sorted(group)] for group in groups]


def _thread_counterpart(item: tuple, person: dict, owner: str, first: str) -> bool:
    if person["path"] == owner:
        return False
    record, text, _ = item
    me = "(?:the user|user|you" + (f"|{re.escape(first)}" if first else "") + ")"
    text = text.replace("**", "")
    named = re.match(rf"^{me}\s+(?:owes?|asked)\s+(.+)", text, re.I) or re.match(
        rf"^(.+?)\s+(?:owes?|asked)\s+{me}\b", text, re.I)
    named = named[1] if named else ""
    link = re.match(r"\s*\[[^\]]+\]\(([^)]+\.md)\)", named)
    if link and normpath(str(Path(record["path"]).parent / link[1])) == person["path"]:
        return True
    words = _obligation_words(re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", named))
    title = _obligation_words(person["title"])
    return bool(title) and (words == title or words.startswith(title + " "))


def _thread_sources(page: str) -> dict:
    page = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    section = re.search(r"^## Sources[^\n]*\n([\s\S]*?)(?=^## |^Investigation:|\Z)", page, re.I | re.M)
    return dict(re.findall(r"^\s*- \[(W?\d+)\]\s+(\S+)", section[1], re.M)) if section else {}


def _thread_items(notebook: Notebook, found: dict, first: str) -> list:
    items = []
    for path, entry in found.items():
        if not listed(entry) or entry["category"] not in THREAD_KINDS:
            continue
        page = notebook.read(path)
        title = next((line[2:].strip() for line in page.splitlines() if line.startswith("# ")), path)
        record = {"path": path, "title": title}
        sources = _thread_sources(page)
        items.extend((record, item, sources) for item in threads(page) if direction(item, first) != "third")
    return items


def open_threads(root: Path, found: dict | None = None, *, as_of: date | None = None) -> dict:
    """Active directions and quiet threads on listed people, orgs and projects."""
    found = pages(root) if found is None else found
    notebook = Notebook(root)
    owner = (read_json(state_path(root, "map.json"), {}).get("owner") or {}).get("record")
    title = next((line[2:] for line in notebook.read(owner).splitlines() if line.startswith("# ")), "") \
        if owner and notebook.path(owner).is_file() else ""
    first = (title.split() or [""])[0]
    from . import threads as thread_state
    states = thread_state.listing(root)
    items = [item for item in _thread_items(notebook, found, first)
             if not thread_state.blocked(root, thread_state.done_key(item[0]["path"], item[1]), states=states)]
    from .config import read_config
    from .service import notebook_zone
    today = as_of or datetime.now(notebook_zone(read_config(root))).date()
    # Keep the census identical to reader.html threadCounts(), including quiet context.
    items.sort(key=lambda item: _thread_dates(item[1], today)[0], reverse=True)
    items.sort(key=lambda item: _thread_dates(item[1], today)[1] or "9999")
    result = dict.fromkeys(("mine", "theirs", "other", "quiet", "open"), 0)
    for group in _thread_groups(items):
        representative = next((item for item in group if any(
            _thread_counterpart(other, item[0], owner, first) for other in group)), group[0])
        item = representative[1]
        who = direction(item, first)
        if _quiet(item, today):
            result["quiet"] += 1
        else:
            result["other" if who == "plain" else who] += 1
            result["open"] += 1
    return result

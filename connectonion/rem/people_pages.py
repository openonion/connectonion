"""Which people to investigate next, and over which window: recent correspondents first (#1943 stage 3, #1723).

Investigating one person is `investigate.investigate`: its script gathers the
person's mail (the saved archive first, then the server for what is missing,
bodies and attachments) before any model starts, and since #1942 the one
investigate turn searches that material as files instead of digesting it
(#1850). What was missing is the order and the size of the work:

- **Order.** The busiest person first never fit a day's calls (#1723), and
  the last mail alone put vendors and one-mail strangers first (#1974). People
  the owner wrote to come first, then people who wrote more than once, then
  one-mail contacts; within each, the last `recent_days` first, then volume
  decayed by age (`rank`). This is the one people queue: the overview, `people
  --list` and the run read it.
- **Only what is new.** A page investigated before is not read again from the
  start: when mail with the person arrived after the page was last
  investigated, the window is the days since then, so the gather and the turn
  carry only the new mail. A page with nothing new waits.
- **What is new since the last run** is one metadata listing per mailbox
  (`correspondents_since`), not one server search per person.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import nullcontext

from .config import read_config
from .files import WRITE_WAIT_SECONDS, Notebook, RemError, maintenance_lock, read_json, state_path, write_json
from .source import timestamp

# Correspondents of the last two weeks are investigated before anyone older (owner, 2026-09-30).
RECENT_DAYS = 14
# The window a page is read over when it has not been investigated from new mail.
FIRST_WINDOW_DAYS = 730  # two years: a real contact went back to July 2025, 38 mails; 150 days read 13 (2026-10-01)
# Measured on the owner's machine, 2026-09-30 (docs/cli/rem-people-pages.md):
# one full investigation of a 157-mail person, the #1850 baseline subject.
MEASURED = {"mails": 157, "input_tokens": 1_931_414, "minutes": 15}
# A mail still arriving at the last listing carries a time before it.
OVERLAP = timedelta(hours=1)


def _map(root: Path) -> dict:
    return read_json(state_path(root, "map.json"), {})


def rank(row: dict, now: datetime) -> tuple:
    """Where a person stands in the queue; smaller first.

    Tier: the owner wrote to them (a correspondent), else they wrote more than
    once, else one mail. Within a tier the last `recent_days` first, then the
    map's mail count decayed by the weeks since the last mail, so 600 mails
    last week outrank one mail yesterday.
    """
    tier = 0 if row.get("sent") else 1 if row.get("mails", 0) > 1 else 2
    last = _stamp(row.get("last_activity"))
    weeks = max(0.0, (now - last).total_seconds() / 604_800) if last else 52.0
    return tier, not row["recent"], -(row.get("mails", 0) / (1 + weeks)), row["record"]


def _stamp(value) -> datetime | None:
    value = str(value or "")
    if not value:
        return None
    try:
        return timestamp(value if "T" in value else value + "T00:00:00+00:00")
    except RemError:
        return None


def _activity(root: Path) -> dict:
    return read_json(state_path(root, "people/activity.json"), {})


def last_activity(root: Path, record: str, *, state: dict | None = None, activity: dict | None = None,
                  chat_at: str = "") -> str:
    """The newest mapped or newly listed correspondence with this person."""
    state = _map(root) if state is None else state
    activity = _activity(root) if activity is None else activity
    from .merge import records_for
    records = records_for(root, record)
    values = [row.get("last") for row in state.get("people", []) if row.get("record") in records]
    values += [chat_at, *(activity.get(key) for key in records)]
    stamps = [stamp for value in values if (stamp := _stamp(value))]
    return max(stamps).isoformat() if stamps else ""


def queue(root: Path, *, recent_days: int = RECENT_DAYS, now: datetime | None = None, since: str = "",
          collected_wechat: dict[str, str] | None = None) -> list[dict]:
    """People to investigate: the last `recent_days` first, then older, newest first in each.

    `mode` is "update" when mail arrived after the page was last investigated
    (its window is the days since then) and "full" for an unfinished page not
    investigated in the last week. `since` keeps only people whose last mail
    is after it: what the daily round's later runs follow.
    """
    from .queue import excluded_people, last_investigated, order
    from .service import notebook_zone, now as current_time
    zone = notebook_zone(read_config(root))
    now = now or current_time()
    today = now.astimezone(zone).date()
    recent_cutoff = now - timedelta(days=recent_days)
    cutoff = recent_cutoff.isoformat()
    state, activity = _map(root), _activity(root)
    done = read_json(state_path(root, "people/investigated.json"), {})
    excluded = excluded_people(state)
    unfinished = {row["path"]: row for row in order(root, "people", today=today)}
    from .merge import resolve
    mapped = {resolve(root, row.get("record") or ""): row for row in state.get("people", [])}
    excluded = {resolve(root, record) for record in excluded if record}
    notebook = Notebook(root)
    from .onboard import activity as chat_activity, idle
    # An address-book friend with nothing to read yet stays 待了解 and costs no investigation (#3347).
    resting = set(idle(root))
    chats = chat_activity(root)
    collected_wechat = collected_wechat or {}
    rows = []
    for record in notebook.list("people"):
        if record in excluded or record.endswith("/index.md"):
            continue
        chat = chats.get(record, {})
        chat_last = max(chat.get("last", ""), collected_wechat.get(record, ""))
        row = mapped.get(record, {})
        last = last_activity(root, record, state=state, activity=activity, chat_at=chat_last)
        if record in resting and not (last or row.get("mails")):
            continue
        status = next((line for line in notebook.read(record).splitlines() if line.startswith("Investigation:")), "")
        investigated = last_investigated(status)
        # The exact time this code last investigated the page, when it did: the
        # status line keeps only a date, and mail later that day is still new.
        at = _stamp(done.get(record)) or (datetime.combine(investigated, datetime.max.time(), zone)
                                          if investigated else None)
        hollow = unfinished.get(record, {}).get("hollow")
        if hollow:
            # Stamped by a run that read nothing (#1974): read again in full.
            mode, window, investigated = "full", FIRST_WINDOW_DAYS, None
        elif at and last and _stamp(last) > at:
            mode, window = "update", max(1, (today - at.astimezone(zone).date()).days + 1)
        elif record in unfinished and not unfinished[record]["recent"]:
            mode, window = "full", FIRST_WINDOW_DAYS
        else:
            continue
        if since and not last > since:
            continue
        chat_at = _stamp(chat_last)
        rows.append({"record": record, "mode": mode, "days": window, "last_activity": last,
                     "recent": last >= cutoff, "mails": (row.get("mails") or 0) + chat.get("total", 0),
                     "sent": (row.get("sent") or 0) + chat.get("sent", int(chat.get("mine") is True)),
                     "received": (row.get("received") or 0) + chat.get("received", 0),
                     **({"wechat_update": True} if chat_at and at and chat_at > at else {}),
                     **({"wechat_first_at": chat_at.isoformat()}
                        if chat_at and chat_at >= recent_cutoff and not at else {}),
                     "last_investigated": investigated.isoformat() if investigated else None})
    _onboarded_first(root, rows, done, excluded | resting, notebook)
    # Onboarded first, and among them chats, then friends the owner named, then the rest (#3347).
    return sorted(rows, key=lambda r: (not r.get("onboarded"), r.get("onboard_rank", 0), rank(r, now)))


def _onboarded_first(root, rows, done, excluded, notebook):
    """Pages a newly added source just made or reached go first, in full, until investigated after that (#3331).

    A page new from a chat has no mail activity and would sit at the end; a page that only gained a handle has
    nothing "new" by mail and would never be queued. Full reads the new source's whole window; a page
    investigated before is still appended to, never rewritten (#3105).
    """
    from .onboard import ASKED
    queued = {row["record"]: row for row in rows}
    for record, asked in read_json(state_path(root, ASKED), {}).items():
        stamped = _stamp(done.get(record))
        if record in excluded or not notebook.exists(record) or (stamped and stamped > _stamp(asked.get("at"))):
            continue
        row = queued.get(record)
        if row is None:
            row = {"record": record, "last_activity": "", "recent": True, "mails": 0, "sent": 0, "received": 0,
                   "last_investigated": None}
            rows.append(row)
        row.update(mode="full", days=FIRST_WINDOW_DAYS, onboarded=asked.get("source", ""),
                   onboard_rank=asked.get("rank", 0))


def estimate(rows: list[dict]) -> dict:
    """What investigating these people will cost, stated before anything is read or spent.

    One model call a person; the mail the map counted is what a full
    investigation reads (an update reads only its window). The measured figure
    is what one full investigation cost on the owner's machine.
    """
    return {"people": len(rows), "model_calls": len(rows), "recent": sum(1 for r in rows if r["recent"]),
            "updates": sum(1 for r in rows if r["mode"] == "update"),
            "mails_mapped": sum(r["mails"] for r in rows if r["mode"] == "full"), "measured": MEASURED,
            "window_days": FIRST_WINDOW_DAYS}


def handles(root: Path, record: str) -> tuple[str, list[str]]:
    """The subject's title and every name and address the notebook has for them."""
    notebook = Notebook(root)
    text = notebook.read(record)
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), record)
    person = next((p for p in notebook.people() if p["path"] == record), {})
    row = next((r for r in _map(root).get("people", []) if r.get("record") == record), {})
    known = [*person.get("emails", []), *row.get("addresses", []), *person.get("aliases", [])]
    return title, list(dict.fromkeys([*known, title.split(" (")[0]]))


def fill_companies(root: Path) -> list[str]:
    """People whose `Company: Unknown` has an organisation page for their own mail domain (#2349).

    The first run writes people and organisations in one queue, so a person
    often promotes before their employer's page exists: 28 of 53 unknown
    companies on a real notebook. No model; the saved mail is the citation.
    """
    from .fact_extract import extract
    from .investigate import org_domains
    from .mail_archive import person_material
    from .page_review import company_from_domain
    notebook = Notebook(root)
    domains = {domain for org in notebook.list("orgs") for domain in org_domains(notebook.read(org))}
    filled = []
    for record in notebook.list("people"):
        text = notebook.read(record)
        if not re.search(r"^- Company: Unknown", text, re.M):
            continue
        name, found = handles(root, record)
        mine = {handle.rpartition("@")[2].casefold() for handle in found if "@" in handle}
        if not any(own == domain or own.endswith("." + domain) for own in mine for domain in domains):
            continue
        material = person_material(root, record, handles=found)
        items = [item for group in (material[0].values() if material else []) for item in group]
        rows = extract(items, [name, *found], timezone=read_config(root)["schedule"]["timezone"])
        if notebook.write(record, company_from_domain(notebook, record, text, rows)[0]):
            filled.append(record)
    return filled


def investigate_person(root: Path, row: dict, *, clients: dict, subscriptions: dict, max_calls=None,
                       progress=None, stage_progress=None) -> dict:
    """One person through the investigation #1942 made: gathered by our code, searched by one turn."""
    from . import investigate as investigation
    title, names = handles(root, row["record"])
    started = datetime.now(timezone.utc)
    try:
        result = investigation.investigate(root, row["record"], title, names, days=row["days"], clients=clients,
                                           subscriptions=subscriptions, max_calls=max_calls, progress=progress,
                                           stage_progress=stage_progress,
                                           fetch_attachments=row.get("attachments", True),
                                           rounds=row.get("rounds"), read_before=row.get("read_before", ""),
                                           retry_refused=row.get("retry_refused", False))
    except investigation.NothingNew:
        # The window was read and held nothing: mail before `started` is not
        # new next run, or the same person is gathered again every run (#1984).
        mark_investigated(root, row["record"], started)
        raise
    mark_investigated(root, row["record"], started)
    return result


def backfill_person(root: Path, row: dict, *, clients: dict, subscriptions: dict) -> int:
    """Fetch a person's older mail into the local archive, without a model turn.

    The first run reads only the mapped window, already on disk, so no page
    waits on the provider; this fetches the rest of FIRST_WINDOW_DAYS alongside
    it (owner, 2026-10-08), and the attachments the first pass leaves to it.
    Returns how many items the first pass did not read: older mail and attachments.
    """
    from . import investigate as investigation
    from .files import MAP_DAYS
    title, names = handles(root, row["record"])
    # Mail only: the first pass already read coding sessions, and scanning them
    # again for two years held every page behind the session lock (1.9.1b4).
    mail = {name: sub for name, sub in subscriptions.items() if sub.get("kind", name) in investigation.MAIL_KINDS}
    items, _ = investigation.gather(title, names, days=FIRST_WINDOW_DAYS, clients=clients, subscriptions=mail,
                                    attachments_dir=root / ".state" / "attachments", archive_root=root,
                                    record=row["record"])
    cutoff, older = datetime.now(timezone.utc) - timedelta(days=MAP_DAYS), 0
    for item in items:
        if item.get("role") == "attachments-index":
            older += len(item["attachments"])
            continue
        if item.get("role") == "attachment":
            older += 1
            continue
        try:
            older += timestamp(item["timestamp"]) < cutoff
        except (RemError, KeyError):  # an unreadable date is that mail's gap (#2013)
            continue
    return older


def mark_investigated(root: Path, record: str, when: datetime, *, lock_held=False) -> None:
    """When the gather for this page started: mail after it is new for the next run."""
    folder = state_path(root, "people")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        done = read_json(folder / "investigated.json", {})
        done[record] = when.isoformat()
        write_json(folder / "investigated.json", done)


def _count_correspondents(state: dict, listings: dict, own: set) -> dict:
    """Retain counts for unmapped correspondents, including old role-address classifications."""
    from .mail import _address, _addresses, correspondent, is_own
    from .scan import _display_name
    known = {address.casefold() for row in state.get("people", []) for address in row.get("addresses", [])}
    waiting = {row["address"]: row for row in state.get("without_page", [])}
    notices = {row["address"]: row for row in state.get("automated_correspondents", [])}
    for kind, rows in listings.items():
        for mail in rows:
            sent = is_own(_address(mail.get("from", "")), own)
            addresses = _addresses(mail.get("to")) + _addresses(mail.get("cc")) if sent else [correspondent(mail, own)]
            for address in dict.fromkeys(addresses):
                if "@" not in address or address in own or address in known:
                    continue
                row = waiting.setdefault(address, dict(notices.get(address) or {
                    "address": address, "mails": 0, "sent": 0, "received": 0}))
                row["name"] = row.get("name") or _display_name(mail, address)
                row["mails"] += 1
                row["sent" if sent else "received"] += 1
                row["one_way"] = not (row["sent"] and row["received"])
                stamp = str(mail.get("date") or "")[:10]
                row["first"] = min(row.get("first") or stamp, stamp)
                row["last"] = max(row.get("last") or stamp, stamp)
                row["boxes"] = sorted({*row.get("boxes", []), kind})
    return waiting


def _new_pages(root: Path, state: dict, listings: dict, own: set) -> None:
    """Apply the map's person rule and stub qualifying pages before building the queue."""
    from . import page_edit
    from .map import _notice, _record, _service, looks_own, owner_tokens, spells_owner, worth_a_page
    from .scan import AUTOMATED_HINT
    waiting, notebook = _count_correspondents(state, listings, own), Notebook(root)
    owner = (state.get("owner") or {}).get("record")
    owner_name = notebook.read(owner).splitlines()[0].lstrip("# ") if owner and notebook.exists(owner) else ""
    tokens = owner_tokens(own, owner_name)
    possible = {row["address"] for row in state.get("possible_own_addresses", [])}
    kept_out = page_edit.kept_out(root, "people")
    for address, row in list(waiting.items()):
        if (address.casefold() in kept_out or not worth_a_page(row["sent"], row["received"]) or AUTOMATED_HINT.search(address)
                or _notice(row) or _service([row])):
            continue
        suspect = (looks_own([row], tokens) if tokens else []) or spells_owner(address, owner_name)
        if suspect or (address in possible and not row["received"]):
            if address not in possible:
                state.setdefault("possible_own_addresses", []).append({"address": address, "sent": row["sent"],
                    "record": row.get("record"), "confirm": "co rem init --mine " + address})
            continue
        name = row.get("name") or address
        existing = next((person["path"] for person in notebook.people() if address in person["emails"]), None)
        record = existing or _record("people", name, address)
        notebook.stub_person(record, name, [address], email=address)
        state.setdefault("people", []).append({**row, "record": record, "addresses": [address],
                                                "classification": "unassessed"})
        del waiting[address]
        state["automated_correspondents"] = [notice for notice in state.get("automated_correspondents", [])
                                             if notice["address"] != address]
    state["without_page"] = list(waiting.values())
    write_json(state_path(root, "map.json"), state)


def _note_activity(root: Path, state: dict, rows: list[dict], own: set) -> set:
    """Move each mapped person's last activity up to these mails; the records they name."""
    from .mail import _address, _addresses
    from .merge import resolve
    by_address = {address.casefold(): resolve(root, row["record"]) for row in state.get("people", [])
                  for address in row.get("addresses", []) if row.get("record") and address.casefold() not in own}
    activity, found = _activity(root), set()
    for row in rows:
        when = _stamp(row.get("date"))
        involved = {_address(row.get("from", ""))} | set(_addresses(row.get("to"))) | set(_addresses(row.get("cc")))
        for address in involved:
            record = by_address.get(address)
            if record and when:
                found.add(record)
                old = _stamp(activity.get(record))
                activity[record] = max(when, old).isoformat() if old else when.isoformat()
    write_json(state_path(root, "people/activity.json"), activity)
    return found


# What a round may spend on years an all-history first run could not read (#2298). Preparing a round has ten
# minutes in all (native.NEXT_DEADLINE_SECONDS), and each month read is kept, so the next round goes on.
OLDER_MAIL_SECONDS = 120


def _read_older_mail(root: Path, state: dict, kind: str, client, own: set) -> None:
    """Go on with the part of this mailbox's history a first run left unread; most notebooks have none.

    A failure here never stops the round: the part stays unread and is asked for again next time, behind
    any that was tried less often."""
    from time import monotonic

    from .mail import _list_all
    from .mail_history import MailHistory
    history, stop_at, days = MailHistory(root), monotonic() + OLDER_MAIL_SECONDS, 31
    for oldest, until, _ in history.unread(kind):
        while oldest < until:
            if monotonic() >= stop_at:
                return
            since, failed = max(oldest, until - timedelta(days=days)), []
            history.tried(kind, since, until)
            try:
                rows = _list_all(client, since, until,
                                 on_error=lambda first, last, error: failed.append((first, last)))
            except Exception:  # noqa: BLE001 -- the mailbox answered for new mail a moment ago; its past waits
                return
            if rows:
                _new_pages(root, state, {kind: rows}, own)
                _note_activity(root, state, rows, own)
            history.read(kind, since, until, rows, failed)
            # A month at a time where there is mail; years without any go by quickly.
            days = min(366, days * 2) if len(rows) < 100 else 31
            until = since


def correspondents_since(root: Path, clients: dict, *, since: datetime, now: datetime | None = None,
                         lock_held=False, stopped=()) -> dict:
    """Admit qualifying correspondents and record activity from one listing per mailbox.

    `stopped` names the mailboxes this turn no longer asks."""
    from .mail import _list_all
    now = now or datetime.now(timezone.utc)
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        state = _map(root)
        own = {a.casefold() for a in (state.get("owner") or {}).get("addresses", [])}
        folder = state_path(root, "people")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        folder.chmod(0o700)
        cursor = read_json(folder / "refresh.json", {})
        seen = cursor.setdefault("seen", {})
        # `since` is the last round's start, so a mailbox never listed yet keeps the first one it was due from,
        # saved before anything can fail: the next round's would pass over the mail this one did not list (#3912).
        first = cursor.setdefault("first_since", {})
        for kind in {*clients, *stopped} - cursor.keys():
            first.setdefault(kind, since.isoformat())
        write_json(folder / "refresh.json", cursor)
        listings, found = {}, set()
        # One mailbox at a time, each saved before the next is listed (#3524): the listing used to save
        # every mailbox's cursor only at the end, so a round start the deadline interrupted listed the
        # same, ever longer, window again; from 11-24 to 11-29 no round could start and nothing was read.
        for kind, client in clients.items():
            start = timestamp(cursor[kind]) - OVERLAP if cursor.get(kind) else timestamp(first[kind])
            rows = _list_all(client, start, now) if start < now else []
            listings[kind] = rows
            # Init already counted mail before its start; subsequent checks retain
            # ids in the overlap so an unanswered sender reaches three exactly once.
            baseline = _stamp(state.get("started")) if not cursor.get(kind) else None
            fresh = [row for row in rows if row["id"] not in seen.get(kind, [])
                     and (baseline is None or timestamp(row["date"]) >= baseline)]
            seen[kind] = [row["id"] for row in rows if timestamp(row["date"]) >= now - OVERLAP]
            cursor[kind] = now.isoformat()
            first.pop(kind, None)
            _new_pages(root, state, {kind: fresh}, own)
            found |= _note_activity(root, state, rows, own)
            write_json(folder / "refresh.json", cursor)
        for kind, client in clients.items():
            _read_older_mail(root, state, kind, client, own)
    return {"records": sorted(found), "listed": {kind: len(rows) for kind, rows in listings.items()}}


def write_pages(rows: list[dict], *, write, gate=None, on_page=None, workers: int = 1) -> dict:
    """Investigate `rows` with bounded concurrency; gate before each submission.

    A refused or failed page does not stop the others; it stays in the queue.
    """
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    def one(row):
        try:
            write(row)
            return {"page": row["record"], "mode": row["mode"], "outcome": "accepted"}
        except RemError as error:
            return {"page": row["record"], "mode": row["mode"],
                    "outcome": "refused" if "rejected" in str(error) else "failed", "why": str(error)[:300]}

    done, stopped, pending, running = [], "", iter(rows), {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            while len(running) < workers and not stopped:
                row = next(pending, None)
                if row is None:
                    break
                stopped = gate() if gate else ""
                if not stopped:
                    running[pool.submit(one, row)] = row
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                row = running.pop(future)
                outcome = future.result()
                done.append(outcome)
                if on_page:
                    on_page(len(done), len(rows), row, outcome)
    return {"pages": done, **({"stopped": stopped} if stopped else {})}

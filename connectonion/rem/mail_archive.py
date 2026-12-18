"""Private, resumable body snapshots and material indexes for the first co rem pass."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .files import WRITE_WAIT_SECONDS, RemError, atomic_write, is_address, maintenance_lock, read_json, state_path, write_json
from .mail import MissingMail, _address, _addresses, on_domains, org_mail, org_member, notice_addresses, participants, RELATED_ORG_SCOPE


def _key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def message_path(root: Path, provider: str, message_id: str) -> Path:
    if provider not in ("gmail", "outlook") or not message_id:
        raise RemError("Mail archive needs a provider and message ID")
    return state_path(root, f"mail/messages/{provider}/{_key(message_id)}.json")


def observed_message_path(root: Path, provider: str, message_id: str) -> Path:
    original = message_path(root, provider, message_id)
    return state_path(root, f"mail/observed/{provider}/{original.name}")


def retain_message(root: Path, provider: str, row: dict, body: str, *, fetched_at: str,
                   input_scope: str = "Provider read during investigation; not initial-window coverage.",
                   lock_held: bool = False) -> dict:
    """Keep the first full provider rendering and its metadata outside the init inventory.

    A recovered body uses an empty fetched_at when its original retrieval time
    was not recorded. retained_at always names this archive operation.
    """
    original = message_path(root, provider, row["id"])
    if not isinstance(body, str):
        raise RemError("Mail provider returned no text body")
    metadata = state_path(root, f"mail/observed-metadata/{provider}/{_key(row['id'])}.json")
    with nullcontext() if lock_held else maintenance_lock(root, wait=WRITE_WAIT_SECONDS):
        path = original if original.is_file() else observed_message_path(root, provider, row["id"])
        for folder in ("mail", "mail/observed", f"mail/observed/{provider}",
                       "mail/observed-metadata", f"mail/observed-metadata/{provider}"):
            state_path(root, folder).mkdir(parents=True, exist_ok=True, mode=0o700)
        saved = read_json(path, {}) if path.is_file() else {
            "provider": provider, "id": row["id"], "body": body,
            **{key: row.get(key) or ([] if key in ("to", "cc") else "")
               for key in ("date", "from", "to", "cc", "subject", "reply_to")},
            "body_format": "provider-rendered text, not original MIME",
            "fetched_at": fetched_at, "retained_at": _utcnow().isoformat(), "input_scope": input_scope}
        if saved.get("provider") != provider or saved.get("id") != row["id"]:
            raise RemError("Existing mail snapshot does not match its source ID")
        if not isinstance(saved.get("body"), str):
            raise RemError("Existing mail snapshot has no text body")
        if not path.is_file():
            write_json(path, saved)
        if not metadata.is_file():
            write_json(metadata, {"type": "mail", "source": provider, "id": row["id"],
                **{key: saved.get(key) for key in ("date", "from", "to", "cc", "subject", "reply_to")},
                "thread": row.get("thread_id") or row.get("thread") or ""})
    return saved


# The header ledger (#3693; owner, 2026-12-09: «直接搜原始的不就行了»). The collect lists every mail of each window
# to queue bodies; the ledger keeps those headers, a month per file, and headers.json the one window they cover
# without a hole. Inside it an investigation matches people against these rows and reads only the matched mails by
# id, instead of listing the mailbox again. Headers only: a body is still read when it is needed.
HEADER_KEYS = ("id", "date", "from", "to", "cc", "subject", "reply_to")


def _ledger_month(root: Path, provider: str, month: str) -> Path:
    return state_path(root, f"mail/headers/{provider}/{month}.jsonl")


def record_headers(root: Path, provider: str, rows: list[dict], start: datetime, end: datetime) -> None:
    """Keep the listed `rows` of [start, end) and extend the covered window; a scan after a hole restarts it."""
    by_month = {}
    for row in rows:
        kept = {key: row.get(key) or ([] if key in ("to", "cc") else "") for key in HEADER_KEYS}
        kept.update(source=provider, thread=row.get("thread_id") or row.get("thread") or "")
        by_month.setdefault(str(row["date"])[:7], []).append(kept)
    for folder in ("mail", "mail/headers", f"mail/headers/{provider}"):
        state_path(root, folder).mkdir(parents=True, exist_ok=True, mode=0o700)
    for month, fresh in by_month.items():
        path = _ledger_month(root, provider, month)
        known = {row["id"]: row for row in _read_ledger(path)}
        known.update({row["id"]: row for row in fresh})
        _jsonl(path, sorted(known.values(), key=lambda row: (str(row["date"]), row["id"])))
    windows = read_json(state_path(root, "mail/headers.json"), {})
    window = windows.get(provider)
    joined = window and datetime.fromisoformat(window["from"]) <= start <= datetime.fromisoformat(window["through"])
    begin = datetime.fromisoformat(window["from"]) if joined else start
    through = max(end, datetime.fromisoformat(window["through"])) if joined else end
    write_json(state_path(root, "mail/headers.json"),
               {**windows, provider: {"from": begin.isoformat(), "through": through.isoformat()}})


def _read_ledger(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if path.is_file() else []


def header_window(root: Path, provider: str) -> tuple[datetime, datetime] | None:
    """The window the ledger covers for `provider` without a hole; None before its first collect."""
    window = read_json(state_path(root, "mail/headers.json"), {}).get(provider)
    return (datetime.fromisoformat(window["from"]), datetime.fromisoformat(window["through"])) if window else None


def header_rows(root: Path, provider: str, start: datetime, end: datetime) -> list[dict]:
    """The ledger's headers dated in [start, end), oldest first."""
    folder = state_path(root, f"mail/headers/{provider}")
    months = sorted(path for path in folder.glob("*.jsonl") if start.strftime("%Y-%m") <= path.stem <= end.strftime("%Y-%m")) \
        if folder.is_dir() else []
    return [row for path in months for row in _read_ledger(path)
            if start <= datetime.fromisoformat(str(row["date"]).replace("Z", "+00:00")) < end]


def person_index_path(root: Path, record: str) -> Path:
    return state_path(root, f"mail/people/{_key(record)}.jsonl")


def project_index_path(root: Path, record: str) -> Path:
    return state_path(root, f"mail/projects/{_key(record)}.jsonl")


def _jsonl(path: Path, rows: list[dict]) -> None:
    atomic_write(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def _person_indexes(root: Path, report: dict, messages: list[dict]) -> int:
    address_to_record = {}
    for person in report.get("people", []):
        for address in person.get("addresses", []):
            address_to_record[address.casefold()] = person["record"]
    owner = report.get("owner") or {}
    for address in owner.get("addresses", []):
        address_to_record[address.casefold()] = owner["record"]
    pages = {row["record"] for row in report.get("people", [])}
    pages.update([owner["record"]] if owner.get("record") else [])
    indexes = {record: [] for record in pages}
    for row in messages:
        found = {}
        for role, addresses in (("from", [_address(row.get("from", ""))]),
                                ("to", _addresses(row.get("to"))),
                                ("cc", _addresses(row.get("cc")))):
            for address in addresses:
                record = address_to_record.get(address)
                if record:
                    found.setdefault(record, set()).add(role)
        for record, roles in found.items():
            indexes[record].append({"provider": row["source"], "id": row["id"],
                                    "date": row.get("date", ""), "roles": sorted(roles),
                                    "message": message_path(root, row["source"], row["id"]).relative_to(root).as_posix()})
    for record, rows in indexes.items():
        _jsonl(person_index_path(root, record), sorted(rows, key=lambda item: (item["date"], item["id"])))
    return len(indexes)


def _project_indexes(root: Path, report: dict, sessions: list[dict]) -> int:
    indexes = {}
    for project in report.get("projects", []):
        paths = set(project.get("paths", []))
        rows = [{"source": row["source"], "path": row["path"], "modified": row["modified"]}
                for row in sessions if row.get("cwd") in paths]
        _jsonl(project_index_path(root, project["record"]), rows)
        indexes[project["record"]] = len(rows)
    return len(indexes)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _archive_message(root: Path, row: dict, clients: dict) -> str:
    """Reuse one saved body or fetch and save it; each message has its own path."""
    provider, message_id = row["source"], row["id"]
    path = message_path(root, provider, message_id)
    if path.is_file():
        stored = read_json(path, {})
        if stored.get("provider") != provider or stored.get("id") != message_id:
            raise RemError("Existing mail snapshot does not match its source ID")
        return "reused"
    client = clients.get(provider)
    if client is None:
        raise RemError("Mail provider unavailable during body archive")
    from .mail import read_mail
    body = read_mail(client.get_email_body, message_id, provider=provider, root=root)
    if not isinstance(body, str):
        raise RemError("Mail provider returned no text body")
    snapshot = {"provider": provider, "id": message_id, "date": row.get("date", ""),
                "from": row.get("from", ""), "to": row.get("to", []), "cc": row.get("cc", []),
                "subject": row.get("subject", ""), "body": body,
                "body_format": "provider-rendered text, not original MIME",
                "fetched_at": datetime.now(timezone.utc).isoformat()}
    write_json(path, snapshot)
    return "saved"


def archive_init(root: Path, report: dict, clients: dict, progress=None, *, seconds: float | None = None,
                 clock=time.monotonic, now=_utcnow, on_saved=None,
                 archive_days: int | None = None) -> dict:
    """Fetch the mapped window's provider body snapshots once; keep files if interrupted.

    The inventory is the bounded enumeration. This pass uses its IDs, never a
    second mailbox-wide query, and an existing valid snapshot is reused on a
    retry. Attachments stay outside this first-pass archive.

    `seconds` bounds the fetching (a resume from sync, #2035): when it is
    spent the archive stops at `phase: paused`, and the next resume reuses
    every body saved so far. `updated` is stamped at every checkpoint, so a
    pass whose process died is told apart from one still running.

    The indexes are written at a pause too, so an investigation can read the
    part that is saved (#2042). `on_saved(on_disk, target)` hears the count.
    """
    inventory = state_path(root, "source-inventory.jsonl")
    rows = [json.loads(line) for line in inventory.read_text(encoding="utf-8").splitlines() if line]
    started = report["started"]
    end = datetime.fromisoformat(started)
    window_days = archive_days if archive_days is not None else report["days"]
    start = end - timedelta(days=window_days)
    if archive_days is not None:
        # All-history discovery indexes headers, while the first body archive
        # stays recent. Older people fetch their own material on demand.
        rows = [row for row in rows if row.get("type") != "mail"
                or str(row.get("date") or "")[:10] >= start.date().isoformat()]
    missing_ids = sum(row.get("type") == "mail" and not row.get("id") for row in rows)
    messages = list({(row["source"], row["id"]): row for row in rows
                     if row.get("type") == "mail" and row.get("id")}.values())
    sessions = [row for row in rows if row.get("type") == "session"]
    # Owner-only all the way down: .state is 0700 already, but a directory made
    # by parents=True takes the umask, and these hold other people's mail.
    for folder in ("mail", "mail/messages", "mail/messages/gmail", "mail/messages/outlook",
                   "mail/people", "mail/projects"):
        state_path(root, folder).mkdir(parents=True, exist_ok=True, mode=0o700)
    state = state_path(root, "mail/archive.json")
    result = {"phase": "running", "started": started, "range_start": start.isoformat(),
              "range_end": end.isoformat(), "target": len(messages), "saved": 0,
              "reused": 0, "failed": missing_ids,
              "dropped_missing": [],
              "failed_keys": [{"key": "missing-id", "error": "MissingId"}] if missing_ids else [],
              "people_indexes": 0,
              "project_indexes": 0, "providers": sorted(clients),
              "owner_addresses": (report.get("owner") or {}).get("addresses", []),
              "attachments": "not downloaded", "updated": now().isoformat()}
    write_json(state, result)
    deadline = None if seconds is None else clock() + seconds
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_archive_message, root, row, clients) for row in messages] if deadline is None else []
        for index, row in enumerate(messages, 1):
            provider, message_id = row["source"], row["id"]
            key = _key(provider + ":" + message_id)
            if deadline is not None and not message_path(root, provider, message_id).is_file() and clock() >= deadline:
                result["people_indexes"] = _person_indexes(root, report, messages)
                result["project_indexes"] = _project_indexes(root, report, sessions)
                result.update(phase="paused", updated=now().isoformat())
                write_json(state, result)
                return {key: value for key, value in result.items() if key not in ("failed_keys", "owner_addresses")}
            try:
                saved = futures[index - 1].result() if futures else _archive_message(root, row, clients)
                result[saved] += 1
            except MissingMail as error:
                result['dropped_missing'].append({'provider': provider, 'id': message_id, 'reason': str(error)})
            except Exception as error:  # A single unavailable message must not discard the map.
                result["failed"] += 1
                result["failed_keys"].append({"key": key, "id": message_id, "error": type(error).__name__, 'reason': str(error)})
            if progress and (index == 1 or index % 25 == 0 or index == len(messages)):
                progress(f"saving mail bodies ({result['saved']} saved, {result['reused']} reused, "
                         f"{result['failed']} failed)", f"{index}/{len(messages)}")
            if on_saved and (index % 25 == 0 or index == len(messages)):
                on_saved(result["saved"] + result["reused"], len(messages))
            if index % 25 == 0:
                result["updated"] = now().isoformat()
                write_json(state, result)
    gone = {(row['provider'], row['id']) for row in result['dropped_missing']}
    result["people_indexes"] = _person_indexes(root, report, [row for row in messages if (row['source'], row['id']) not in gone])
    result["project_indexes"] = _project_indexes(root, report, sessions)
    mail_scan_errors = [error for error in report.get("errors", [])
                        if error.get("source") in ("gmail", "outlook")]
    result["phase"] = ("partial" if result["failed"] or mail_scan_errors else
                       "unavailable" if not clients else "complete")
    result["listed_all"] = bool(clients) and not mail_scan_errors
    result["finished"] = result["updated"] = now().isoformat()
    write_json(state, result)
    summary = state_path(root, "mail/summary.md")
    atomic_write(summary, "\n".join(["# Initial mail materials", "",
                                      f"Range: {start.date()} to {end.date()} ({window_days} days)",
                                      f"Status: {result['phase']}",
                                      f"Messages observed: {result['target']}",
                                      f"Bodies saved: {result['saved']}; reused: {result['reused']}; failed: {result['failed']}",
                                      f"People indexes: {result['people_indexes']}; project indexes: {result['project_indexes']}",
                                      "Bodies are private provider-rendered snapshots; attachments are not downloaded.",
                                      "No mail body is placed in a shareable notebook page.", ""]) + "\n")
    return {key: value for key, value in result.items() if key not in ("failed_keys", "owner_addresses")}


def _material_item(snapshot: dict, own: set) -> dict:
    from .mail import strip_noise, strip_quoted
    provider, message_id = snapshot["provider"], snapshot["id"]
    sender = str(snapshot.get("from") or "")
    body = str(snapshot.get("body") or "")
    head, _, rest = body.partition("--- Email Body ---")
    text = head + "--- Email Body ---" + strip_noise(strip_quoted(rest)) if rest else strip_noise(strip_quoted(body))
    sender_address = _address(sender)
    return {"role": "user" if sender_address in own or "@" not in sender_address else "other",
            "speaker": sender, "text": text, "timestamp": snapshot.get("date", ""),
            "participants": {"from": sender, "to": snapshot.get("to") or [], "cc": snapshot.get("cc") or []},
            "subject": snapshot.get("subject", ""), "source": f"{provider}:{_key(message_id)[:12]}",
            "_mail_id": message_id,
            **({"thread": f"mail:{provider}:{snapshot['thread']}"} if snapshot.get("thread") else {}),
            **{key: snapshot[key] for key in ("input_scope", "retained_at", "body_format") if snapshot.get(key)},
            **({"captured_at": snapshot["fetched_at"]} if snapshot.get("fetched_at") else {}),
            **({"relationship_scope": snapshot["relationship_scope"]} if snapshot.get("relationship_scope") else {})}


def _material(manifest: dict, snapshots: list[dict]) -> tuple[dict[str, list[dict]], datetime, datetime]:
    own = {address.casefold() for address in manifest.get("owner_addresses", [])}
    by_provider: dict[str, list[dict]] = {provider: [] for provider in manifest.get("providers", [])}
    for snapshot in snapshots:
        by_provider.setdefault(snapshot["provider"], []).append(_material_item(snapshot, own))
    return (by_provider, datetime.fromisoformat(manifest["range_start"]),
            datetime.fromisoformat(manifest["range_end"]))


# An archive with bodies on disk. A complete one covers its window; any other
# is read for what it holds, and the mailbox is asked for the rest (#2042).
READABLE = ("complete", "partial", "running", "paused")

# 2026-10-20: parsing 1,209 observations and a 2.1 MB inventory cost ~4 s per
# page at one worker; repeated parsing competes for the GIL at 16 workers.
_MAIL_METADATA = {}
_MAIL_METADATA_LOCK = threading.Lock()


def mail_metadata(root: Path) -> list[dict]:
    """Retained observations plus initial metadata, with the initial row taking precedence."""
    # The folder is checked once; a link check per file (state_path) cost more than
    # the parse it saved. read_json still refuses a linked file when it is parsed.
    paths = sorted(state_path(root, "mail/observed-metadata").glob("*/*.json"))
    for folder in {path.parent for path in paths}:
        state_path(root, folder.relative_to(root / ".state").as_posix())   # refuses a linked provider folder
    observed = []
    for path in paths:
        stat = path.lstat()
        observed.append((path.parent.name, path.name, stat.st_size, stat.st_mtime_ns))
    inventory = state_path(root, "source-inventory.jsonl")
    stat = inventory.stat() if inventory.is_file() else None
    key = (tuple(observed), (stat.st_size, stat.st_mtime_ns) if stat else None)
    resolved = root.resolve()
    # Parsed under the lock: pages starting together each parsed the same files.
    with _MAIL_METADATA_LOCK:
        kept = _MAIL_METADATA.get(resolved)
        if not kept or kept[0] != key:
            kept = key, _parse_metadata(paths, inventory if stat else None)
            _MAIL_METADATA[resolved] = kept
    # person/domain material, investigation, store and review only read row dicts.
    return list(kept[1])


def _parse_metadata(paths: list[Path], inventory: Path | None) -> list[dict]:
    found = {}
    for path in paths:
        row = read_json(path, {})
        if row.get("type") == "mail" and row.get("id") and row.get("source") in ("gmail", "outlook"):
            found[(row["source"], row["id"])] = row
    for line in inventory.read_text(encoding="utf-8").splitlines() if inventory else []:
        row = json.loads(line) if line.strip() else {}
        if row.get("type") == "mail" and row.get("id") and row.get("source") in ("gmail", "outlook"):
            found[(row["source"], row["id"])] = row
    return list(found.values())


def _saved_ref(root: Path, row: dict, *, addresses: set | None = None) -> dict | None:
    provider, native = row["source"], row["id"]
    path = message_path(root, provider, native)
    if not path.is_file():
        path = observed_message_path(root, provider, native)
    if not path.is_file():
        return None
    saved = read_json(path, {})
    if saved.get("provider") != provider or saved.get("id") != native:
        raise RemError("Retained mail identity does not match its metadata")
    if addresses is not None and not addresses.intersection(participants(saved)):
        return None
    return {"provider": provider, "id": native, "message": path.relative_to(root).as_posix()}


def _thread_context(root: Path, refs: list[dict], rows: list[dict]) -> list[dict]:
    direct = {(ref["provider"], ref["id"]) for ref in refs}
    threads = {(row["source"], row["thread"]) for row in rows
               if row.get("thread") and (row["source"], row["id"]) in direct}
    return [{**ref,
             "relationship_scope": "Same provider thread as a message involving this person, "
                 "but this message is not addressed to this person. Use as thread context, not their "
                 "statement, contact date or personal obligation."}
            for row in rows if row.get("thread")
            and (row["source"], row["thread"]) in threads and (row["source"], row["id"]) not in direct
            and (ref := _saved_ref(root, row))]


def person_material(root: Path, record: str, *, handles=()) -> tuple[dict[str, list[dict]], datetime, datetime] | None:
    """One mapped page's saved mail, without a provider query; while the archive
    is unfinished, only the bodies saved so far. Observations add messages,
    not continuous coverage beyond the manifest's initial window."""
    manifest = read_json(state_path(root, "mail/archive.json"), {})
    index = person_index_path(root, record)
    addresses = {handle.casefold() for handle in handles if is_address(handle)}
    if manifest.get("phase") not in READABLE or (not index.is_file() and not addresses):
        return None
    snapshots = []
    refs = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines() if line] if index.is_file() else []
    rows = mail_metadata(root)
    threads = {(row["source"], row["id"]): row.get("thread") or "" for row in rows}
    direct = {(ref["provider"], ref["id"]) for ref in refs}
    refs += [ref for row in rows if (row["source"], row["id"]) not in direct
             and addresses.intersection(participants(row)) and (ref := _saved_ref(root, row, addresses=addresses))]
    for ref in [*refs, *_thread_context(root, refs, rows)]:
        path = state_path(root, ref["message"].removeprefix(".state/"))
        if manifest["phase"] != "complete" and not path.is_file():
            continue   # not saved yet: the investigation fetches it
        snapshot = read_json(path, {})
        if (not isinstance(snapshot, dict) or snapshot.get("id") != ref["id"]
                or snapshot.get("provider") != ref["provider"] or "body" not in snapshot):
            return None
        snapshots.append({**snapshot, "thread": threads.get((ref["provider"], ref["id"]), ""),
                          **({"relationship_scope": ref["relationship_scope"]}
                                        if ref.get("relationship_scope") else {})})
    return _material(manifest, snapshots)


def _domain_observations(root: Path, domains: list[str], snapshots: list[dict], keep, exclude: set) -> list[dict]:
    """Saved observations add originals; the manifest still describes only init."""
    rows = mail_metadata(root)
    seen = {(saved['provider'], saved['id']) for saved in snapshots}
    threads = {(row['source'], row['id']): row.get('thread') or '' for row in rows}
    output = [{**saved, 'thread': threads.get((saved['provider'], saved['id']), '')} for saved in snapshots]
    for row in rows:
        if (row['source'], row['id']) in seen:
            continue
        ref = _saved_ref(root, row)
        if not ref:
            continue
        saved = read_json(root / ref['message'], {})
        own_domain = org_member(saved, domains, exclude)
        if keep(saved):
            output.append({**saved, 'thread': threads[(row['source'], row['id'])],
                           **({'relationship_scope': RELATED_ORG_SCOPE} if not own_domain else {})})
    return output


def domain_material(root: Path, domains: list[str], *, contact_addresses=(),
                    include_observed: bool = False,
                    left_out: dict | None = None) -> tuple[dict[str, list[dict]], datetime, datetime] | None:
    """An org's archived mail through members other than the owner or notice addresses.

    People get an index at init; an org has none, so UNSW's page said "0 loaded
    from private init archive" and listed 3,800 headers from the providers
    instead (#1963). Each snapshot carries its own from/to/cc, so reading them
    is the index: a few thousand small local files, not a mailbox walked a week
    at a time. `.sub.domain` counts too -- student.unsw.edu.au is UNSW.
    Exact shared-contact addresses can add primary correspondence from another
    domain; those entries are marked for identity/scope verification.
    Investigations opt into separately retained observations; those do not
    extend the initial archive's continuous coverage.
    """
    manifest = read_json(state_path(root, "mail/archive.json"), {})
    if manifest.get("phase") not in READABLE or not domains:
        return None
    from .investigate import known_addresses
    contacts = {address.casefold() for address in contact_addresses}
    own = {address.casefold() for address in manifest.get('owner_addresses', [])}
    notices, known = notice_addresses(root), known_addresses(root)

    def keep(row):
        kept = org_mail(row, domains, own, notices, known, contacts)
        if not kept and on_domains(row, domains) and left_out is not None:
            left_out[(row['provider'], row['id'])] = row.get('date', '')
        return kept

    snapshots = []
    for provider in manifest.get("providers", []):
        for path in sorted(state_path(root, f"mail/messages/{provider}").glob("*.json")):
            snapshot = read_json(path, {})
            if not isinstance(snapshot, dict) or snapshot.get("provider") != provider or "body" not in snapshot:
                return None
            own_domain = org_member(snapshot, domains, own)
            if keep(snapshot):
                if not own_domain:
                    snapshot["relationship_scope"] = RELATED_ORG_SCOPE
                snapshots.append(snapshot)
    if include_observed:
        snapshots = _domain_observations(root, domains, snapshots, keep, own)
    return _material(manifest, snapshots)


def topic_material(root: Path, aliases: list[str]):
    """Search saved mail bodies by topic alias, including separately observed mail."""
    from .topic_map import _pattern
    pattern = _pattern(aliases)
    manifest = read_json(state_path(root, 'mail/archive.json'), {})
    own = set(manifest.get('owner_addresses', []))
    found, seen = {}, set()
    for folder in ('mail/messages', 'mail/observed'):
        for path in sorted(state_path(root, folder).glob('*/*.json')):
            snapshot = read_json(path, {})
            key = (snapshot.get('provider'), snapshot.get('id'))
            if key in seen or not isinstance(snapshot.get('body'), str):
                continue
            if pattern.search(snapshot['body'] + ' ' + str(snapshot.get('subject', ''))):
                found.setdefault(snapshot['provider'], []).append(_material_item(snapshot, own))
                seen.add(key)
    if not found:
        return None
    start = datetime.fromisoformat(manifest['range_start']) if manifest.get('range_start') else None
    end = datetime.fromisoformat(manifest['range_end']) if manifest.get('range_end') else None
    return found, start, end


# No checkpoint for this long means no process is saving: init stamps `updated`
# every 25 messages, seconds apart.
STALL_SECONDS = 600
# What one sync may spend resuming it: the rest waits for the next sync.
RESUME_SECONDS = 300


def archive_state(root: Path, now: datetime | None = None) -> dict | None:
    """An unfinished init archive, as status and doctor show it; None when there is none (#2035).

    The 1.9.0a6 acceptance notebook's archive sat at `phase: running`, 550 of
    3,152 bodies saved, for a day: every investigation skipped it and asked the
    mail servers, and nothing said so. `on_disk` counts the snapshots that exist,
    which is what a resume reuses.
    """
    path = state_path(root, "mail/archive.json")
    manifest = read_json(path, {})
    if not isinstance(manifest, dict) or manifest.get("phase") not in ("running", "paused"):
        return None
    now = now or _utcnow()
    updated = manifest.get("updated") or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    stalled = (now - datetime.fromisoformat(updated)).total_seconds() > STALL_SECONDS
    on_disk, target = saved_share(root, manifest)
    if stalled:
        summary = (f"Mail archive incomplete: {on_disk} of {target} bodies saved, no progress since "
                   f"{updated[:16]}; investigations ask the mail servers until it is done. The next "
                   f"scheduled run resumes it from the saved bodies.")
    else:
        summary = f"Mail archive saving: {on_disk} of {target} bodies so far."
    return {"phase": manifest["phase"], "target": target, "on_disk": on_disk, "updated": updated,
            "stalled": stalled, "summary": summary}


def saved_share(root: Path, manifest: dict | None = None) -> tuple[int, int]:
    """(bodies on disk, bodies the archive is for): what an unfinished archive holds."""
    manifest = manifest if manifest is not None else read_json(state_path(root, "mail/archive.json"), {})
    on_disk = sum(1 for provider in manifest.get("providers", []) if provider in ("gmail", "outlook")
                  for _ in state_path(root, f"mail/messages/{provider}").glob("*.json"))
    return on_disk, manifest.get("target", 0)


def _announcer(say, start: int, target: int):
    """A line each tenth of the way, not one per 25 bodies: 3,152 bodies would be 126 lines."""
    step, last = max(25, target // 10), [start]

    def on_saved(on_disk, total):
        if on_disk - last[0] >= step and on_disk < total:
            last[0] = on_disk
            say(f"Saving mail bodies: {on_disk:,} of {total:,}")
    return on_saved


def resume_stalled(root: Path, clients: dict, *, seconds: float = RESUME_SECONDS, clock=time.monotonic,
                   now=_utcnow, say=None) -> dict | None:
    """Continue a stalled or paused init archive for at most `seconds`; None when there is nothing to do.

    It reuses every body already on disk (`archive_init` checks each one) and
    reads the inventory the map last wrote, so it asks no server for a list.
    A mailbox it cannot open leaves the archive as it is, and says so.
    """
    state = archive_state(root, now=now())
    if not state or not state["stalled"]:
        return None
    report = read_json(state_path(root, "map.json"), {})
    if not report.get("started") or not state_path(root, "source-inventory.jsonl").is_file():
        return None
    providers = read_json(state_path(root, "mail/archive.json"), {}).get("providers", [])
    missing = [provider for provider in providers if clients.get(provider) is None]
    if missing:
        return {"phase": state["phase"], "resumed": False, "reason": f"{', '.join(missing)} unavailable"}
    # Saving bodies took all five minutes of a sync with nothing said (#2042).
    say = say or (lambda text: None)
    say(f"Saving mail bodies: {state['on_disk']:,} of {state['target']:,} saved by init; "
        f"resuming for at most {round(seconds / 60):g} minutes")
    result = archive_init(root, report, {provider: clients[provider] for provider in providers},
                          seconds=seconds, clock=clock, now=now,
                          on_saved=_announcer(say, state["on_disk"], state["target"]))
    on_disk, target = saved_share(root)
    say(f"Saving mail bodies: {on_disk:,} of {target:,}, "
        + ("done" if result["phase"] == "complete" else
           f"{result['phase']}; the next sync continues" if result["phase"] == "paused" else result["phase"]))
    return result

"""What became of each mail and chat message a batch read, in the authoritative notebook database (#2835, #3662).

A batch used to count as read once any page took something from it. A mail that no page used, that belonged to a
sixth page, or whose page was resting for the day left no trace. Now each item ends in one of these:

| result | meaning |
|---|---|
| written | `pages` cite it |
| to_investigate | it is from someone whose page nobody has investigated yet; the investigation reads their mailbox or chat |
| not_needed | `reason` says why no page needs it: an advertisement, a notice, said again in another mail |
| waiting | none of these; its text is kept, and the source's next batch reads it again |
| no_result | read TRIES times without an answer; kept in the count, never read again |

Coding sessions are not listed: each has a page of its own.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from . import mail_store
from .files import Notebook, read_json, safe_path
from .notebook_db import holds

TABLE = "item_results"
SCHEMA = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    source TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    result TEXT NOT NULL CHECK(result IN ('written', 'to_investigate', 'not_needed', 'waiting', 'no_result')),
    pages TEXT NOT NULL CHECK(json_valid(pages)),
    reason TEXT NOT NULL,
    tries INTEGER NOT NULL,
    at TEXT NOT NULL,
    item TEXT CHECK(item IS NULL OR json_valid(item))
)"""
KINDS = ("gmail", "outlook", "whatsapp", "wechat")
TRIES = 3
# Two batches of one night are not two chances: the next round is.
REST = timedelta(hours=6)
NOT_KEPT = "## Not kept"
_SECTION = re.compile(rf"(?ms)^{NOT_KEPT}[^\n]*\n(.*?)(?=^## |\Z)")


# ---- what the models are asked --------------------------------------------------------------------------------

DIGEST_ASKS = (f"End the file with a section `{NOT_KEPT}`: every message no bullet cites, as "
               "`- <source id>, <source id> — <reason>`, for example an advertisement, an automatic notice, or said "
               "again in <source id>. Copy the ids from the material. A message with neither a bullet nor a reason is "
               "read again. When nothing is worth keeping, this section follows that sentence. ")


def page_asks(directory: Path, sources: list[str]) -> str:
    """For the last page turn of a batch: what to say about the messages no page has used."""
    return (f"\n\n## Messages without a result\nNo page cites these messages yet: {', '.join(sources)}. If one belongs "
            f"on what you are writing, use it there. For the others you read, write {directory / 'items.json'}: a JSON "
            'list of {"sources": ["<id>", ...], "page": "<record path of the existing page it belongs on, or empty>", '
            '"reason": "<why no page needs it, or what it adds to that page>"}. Reasons are short: an advertisement, an '
            "automatic notice, said again in <id>. Leave out a message you could not judge; it is read again. ")


def answers(directory: Path) -> list[dict]:
    """The rows a page turn wrote; anything that is not one is no answer."""
    try:
        rows = read_json(Path(directory) / "items.json", [])
    except Exception:  # noqa: BLE001 -- a model's malformed file means its messages are read again, not a failed page
        return []
    return [row for row in rows if isinstance(row, dict) and isinstance(row.get("sources"), list)
            and str(row.get("reason") or "").strip()] if isinstance(rows, list) else []


def not_kept(notes: str) -> dict[str, str]:
    """{source id: reason} from a digest's last section."""
    from .page_review import SOURCE_ID
    found = {}
    for section in _SECTION.findall(notes):
        for line in section.splitlines():
            ids, dash, reason = line.partition(" — ")
            if dash and reason.strip():
                found.update((source.rstrip(".,;"), reason.strip()[:300]) for source in SOURCE_ID.findall(ids))
    return found


def without_not_kept(notes: str) -> str:
    """The digest as a page writer reads it."""
    return _SECTION.sub("", notes).strip()


# ---- the table ------------------------------------------------------------------------------------------------

def _rows(root: Path, query: str, *values) -> list:
    if not holds(root, TABLE):
        return []
    with mail_store._open(root) as db:
        return db.execute(query, values).fetchall()


def _cited(notebook: Notebook, records, wanted: set) -> dict[str, list[str]]:
    from .page_review import SOURCE_ID
    found = {}
    for record in records:
        if notebook.exists(record):
            for source in {match.rstrip(".,;") for match in SOURCE_ID.findall(notebook.read(record))} & wanted:
                found.setdefault(source, []).append(record)
    return found


def own_pages(notebook: Notebook, items: list[dict]) -> dict[str, str]:
    """{source: page} for each item from, or to, one person whose page lists that address or handle."""
    from .leads import wechat_pages
    people = notebook.people()
    by_address, found = {}, {}
    for person in people:
        for address in person["emails"]:
            by_address.setdefault(address.casefold(), person["path"])
    for item in items:
        page = by_address.get((item.get("correspondent") or "").casefold())
        if not page and item["source"].startswith("wechat:"):
            page = next(iter(wechat_pages(notebook, [item])), None)
        if page:
            found[item["source"]] = page
    return found


def open_sources(root: Path, items: list[dict], notes: str, said: list[dict], pages, material: list[dict]) -> list[str]:
    """The batch's messages in this turn's `material` that no page cites and nobody gave a reason for.

    A direct WeChat contact's page is given that chat alone, so it is never asked about anyone else's."""
    given = {source for item in material for source in [item.get("source"), *item.get("sources", [])]}
    items = [item for item in items if item["source"] in given]
    wanted = {item["source"] for item in items}
    done = set(_cited(Notebook(root), pages, wanted)) | set(not_kept(notes or ""))
    done |= {source for row in said for source in row["sources"] if isinstance(source, str)}
    return [item["source"] for item in items if item["source"] not in done]


def settle(root: Path, kind: str, items: list[dict], *, notes: str = "", said=(), pages=()) -> dict:
    """Give every item of a finished batch its result; {result: count}.

    Called before the batch's reading position is saved, so an interruption reads the batch again
    rather than losing it."""
    if kind not in KINDS or not items:
        return {}
    from .merge import mapped_only
    notebook = Notebook(root)
    cited = _cited(notebook, dict.fromkeys(pages), {item["source"] for item in items})
    dropped, reasons, belongs = not_kept(notes), {}, {}
    if notes.strip().startswith("Nothing worth keeping.") and not dropped:
        dropped = {item["source"]: "The digest found nothing worth keeping in this batch" for item in items}
    for row in said:
        page = str(row.get("page") or "").strip()
        for source in filter(lambda source: isinstance(source, str), row["sources"]):
            if page and _exists(notebook, page):
                belongs[source] = page
            else:
                reasons[source] = str(row["reason"]).strip()[:300]
    left = [item for item in items if item["source"] not in cited and item["source"] not in reasons
            and (item["source"] in belongs or item["source"] not in dropped)]
    own = own_pages(notebook, left) if left else {}
    now, counts, rows = datetime.now(timezone.utc).isoformat(), {}, []
    tried = {source: tries for source, tries in _tries(root, [item["source"] for item in left])}
    for item in {item["source"]: item for item in items}.values():
        source, tries, kept = item["source"], 0, None
        if source in cited:
            result, where, reason = "written", cited[source], ""
        elif source in reasons:
            result, where, reason = "not_needed", [], reasons[source]
        elif source in dropped and source not in belongs:
            result, where, reason = "not_needed", [], dropped[source]
        else:
            page, tries = belongs.get(source) or own.get(source), tried.get(source, 0) + 1
            result, where, reason = "waiting", [page] if page else [], ""
            if page and mapped_only(notebook.read(page)):
                result = "to_investigate"  # every night's queue holds a page nobody has investigated
            elif tries >= TRIES:
                result, reason = "no_result", f"Read {tries} times; no page used it and no reason was given"
            else:
                kept = json.dumps(item, ensure_ascii=False)
        counts[result] = counts.get(result, 0) + 1
        rows.append((source, kind, result, json.dumps(where), reason, tries, now, kept))
    _save(root, rows)
    return counts


def _exists(notebook: Notebook, record: str) -> bool:
    try:
        safe_path(notebook.root, record)
        return notebook.exists(record)
    except Exception:  # noqa: BLE001 -- a path a model made up
        return False


def _tries(root, sources):
    return _rows(root, f"SELECT source, tries FROM {TABLE} WHERE source IN (SELECT value FROM json_each(?))",
                 json.dumps(sources)) if sources else []


def _save(root, rows, *, keep=False):
    with mail_store._open(root, write=True) as db:
        db.execute(SCHEMA)
        db.executemany(f"INSERT INTO {TABLE} VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(source) DO "
                       + ("NOTHING" if keep else "UPDATE SET result=excluded.result, pages=excluded.pages, "
                          "reason=excluded.reason, tries=excluded.tries, at=excluded.at, item=excluded.item"), rows)


def passed_over(root: Path, kind: str, mails: list[dict]) -> None:
    """Mail from an automatic sender is not read into a batch; it is listed as such."""
    now = datetime.now(timezone.utc).isoformat()
    if mails:
        _save(root, [(f"{kind}:{mail_store.short_id(mail['id'])}", kind, "not_needed", "[]", "An automatic sender", 0,
                      now, None) for mail in mails], keep=True)


def waiting(root: Path, kind: str, max_items: int, room: int) -> tuple[list[dict], dict[str, str]]:
    """(items to read again, {source: the page it belongs on}); an item some page has used since is settled here."""
    before = (datetime.now(timezone.utc) - REST).isoformat()
    rows = _rows(root, f"SELECT source, pages, tries, at, item FROM {TABLE} WHERE kind=? AND result='waiting' AND at<? "
                       "ORDER BY tries, at, source LIMIT 200", kind, before)
    if not rows:
        return [], {}
    notebook = Notebook(root)
    # An investigation or a refused page's retry may have written it after its batch was over.
    cited = _cited(notebook, notebook.list(), {row[0] for row in rows})
    if cited:
        now = datetime.now(timezone.utc).isoformat()
        _save(root, [(source, kind, "written", json.dumps(pages), "", 0, now, None) for source, pages in cited.items()])
    items, homes = [], {}
    for source, pages, _, _, item in rows:
        if source in cited:
            continue
        if len(items) >= max_items or len(item) > room:
            break
        room -= len(item)
        items.append(json.loads(item))
        if page := next(iter(json.loads(pages)), None):
            homes[source] = page
    return items, homes


def counts(root: Path, kind: str) -> dict:
    return dict(_rows(root, f"SELECT result, count(*) FROM {TABLE} WHERE kind=? GROUP BY result", kind))

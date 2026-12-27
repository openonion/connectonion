"""WhatsApp as a co rem source: read the files the listener already keeps, one chat at a time.

No second connection. WhatsApp allows one socket per linked device, and
`co whatsapp listen` holds it; a co rem that dialled in as well would drop the
listener. Everything co rem needs is already on disk under the inbox:

- received.jsonl -- what everyone else said, groups included;
- own.jsonl      -- what the account owner typed on their own phone;
- sent.jsonl     -- what the agent sent, which also comes back as "own" and is
                    left out, because it is execution, not the user.

Only the chats the user named are read. A linked device sees every group the
number is in -- family, unrelated communities, other clients -- and one
client's group must never feed another client's pages. Progress is per chat,
so naming a chat later still reads its history inside the lookback window.

Like mail, both sides are kept, because the other side is a person; like mail,
a batch takes whole chats, oldest chat first, so a page is written from a
conversation rather than from a week of several interleaved ones.
"""

import hashlib
import json
import re
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .files import KEY_SHAPES, RemError, read_json, state_path, write_json
from .source import MAX_MESSAGE_CHARS, TRUNCATION_NOTE, Batch, timestamp

CHAT_KINDS = ("whatsapp", "wechat")
# WeChat is read straight from WeChat for Mac's own databases (read-only), with no intermediate files;
# "*" stands for every one-to-one chat: people, never groups (@chatroom) or official accounts (gh_).
EVERY_PERSON = "*"
WECHAT_SNAPSHOT_SECONDS = 120
_WECHAT_LOCK = threading.Lock()
_wechat_snapshot: tuple | None = None
# Records that are not someone saying something: an emoji on a message, a
# group changing its subject. They stay in the inbox; they are not material.
NOT_SAID = {"reaction", "revoke", "protocol", "group", "senderkeydistribution"}


def chat_home(kind: str) -> Path:
    from ..inbox.store import default_home
    return default_home(kind)


def _records(path: Path) -> list[dict]:
    """Every complete record. A last line without its newline is the listener
    mid-write; it is read next time, whole."""
    if not path.is_file():
        return []
    data = path.read_bytes()
    rows = []
    for line in data[:data.rfind(b"\n") + 1].splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue   # a torn record the store isolated behind a newline
        if isinstance(row, dict) and row.get("id") and row.get("chat"):
            rows.append(row)
    return rows


def _text(row: dict, kind: str) -> str:
    text = str(row.get("text") or "")
    media = row.get("media") if isinstance(row.get("media"), dict) else None
    what = row.get("kind") or "text"
    if media and media.get("path"):
        text = (text + "\n" if text else "") + f"[{what} saved at {media['path']}]"
    elif media and media.get("error"):
        text = (text + "\n" if text else "") + f"[{what} could not be fetched: {media['error']}]"
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[:MAX_MESSAGE_CHARS] + TRUNCATION_NOTE.format(dropped=len(text) - MAX_MESSAGE_CHARS)
    return text


def _chat_chosen(chat: str, chats: set[str], row: dict) -> bool:
    return chat in chats or (EVERY_PERSON in chats and _one_to_one(chat) and not row.get("not_person"))


def _said(row: dict, kind: str) -> bool:
    return row.get("kind") not in NOT_SAID and (kind != "wechat" or row.get("kind") != "system")


def _item(kind: str, chat: str, row: dict, role: str, when: datetime, text: str) -> dict:
    identity = f"{chat}/{row['id']}"
    if kind == "wechat":
        # A local ID can recur in another database. Use the same identity
        # even when the older database becomes available on a later scan.
        identity += "@" + when.isoformat()
    return {"role": role,
            "speaker": "user" if role == "user" else (row.get("sender_name") or row.get("sender") or ""),
            "correspondent": chat, "text": text, "timestamp": when.isoformat(),
            "source": f"{kind}:" + hashlib.sha256(identity.encode()).hexdigest()[:12],
            **({"reference": f"{kind}:{identity}"} if kind != "wechat" else {}),
            "project": "", "subject": chat}


def collect_chat(subscription: dict, progress: dict, max_items: int, max_chars: int, *, max_chats=None) -> Batch:
    if not subscription.get("enabled") or not subscription.get("consented"):
        raise RemError("Source is disabled or not yet authorized; run start to confirm access")
    kind = subscription.get("kind", "whatsapp")
    chats = set(subscription.get("chats") or [])
    updated = dict(progress)
    if not chats:
        return Batch([], updated)
    since = timestamp(subscription["since"])
    pending = defaultdict(list)
    if kind == "wechat":
        streams = _wechat_streams()  # read now, in memory; nothing is written to disk
    else:
        home = Path(subscription["root"])
        agent = {row.get("id") for row in _records(home / "sent.jsonl") if row.get("id")}
        streams = (("other", _records(home / "received.jsonl")),
                   ("user", [row for row in _records(home / "own.jsonl") if row.get("id") not in agent]))
    for role, rows in streams:
        for row in rows:
            chat = row["chat"]
            if not _chat_chosen(chat, chats, row) or not _said(row, kind):
                continue
            try:
                when = timestamp(str(row.get("at") or ""))
            except RemError:
                continue
            mark = progress.get(chat) or {}
            cursor = timestamp(mark["cursor"]) if mark.get("cursor") else None
            if when < since or (cursor and (when < cursor or (when == cursor and row["id"] in mark.get("seen", [])))):
                continue
            text = _text(row, kind)
            if not text.strip():
                continue
            pending[chat].append((when, row["id"], role, row, text))

    items, used = [], 0
    order = sorted(pending, key=lambda chat: min(entry[0] for entry in pending[chat]))
    for chat in order[:max_chats]:
        rows = sorted(pending[chat], key=lambda entry: (entry[0], entry[1]))
        # WeChat can checkpoint a prefix independently for each contact.
        if kind != "wechat" and items and len(items) + len(rows) > max_items:
            break   # the next chat waits whole for the next batch
        for when, message_id, role, row, text in rows:
            item = _item(kind, chat, row, role, when, text)
            size = len(json.dumps(item, ensure_ascii=False))
            if len(items) >= max_items or (items and used + size > max_chars):
                return Batch(items, updated)
            items.append(item)
            used += size
            mark = updated.get(chat) or {}
            if mark.get("cursor") and timestamp(mark["cursor"]) == when:
                updated[chat] = {"cursor": mark["cursor"], "seen": sorted(set(mark.get("seen", [])) | {message_id})}
            else:
                updated[chat] = {"cursor": when.isoformat(), "seen": [message_id]}
    return Batch(items, updated)


def _one_to_one(chat: str) -> bool:
    """A chat with one person: not a group, not an official account, not WeChat's own service chats."""
    return not (chat.endswith("@chatroom") or chat.startswith("gh_") or chat in ("filehelper", "weixin", "newsapp", "fmessage"))


def _wechat_streams():
    """WeChat's messages now, straight from WeChat for Mac's databases: ("other", rows) and ("user", rows).

    Read-only, in memory; nothing is written to ~/.co/inbox. The owner's own messages are the "user" side.
    """
    from ..useful_tools import wechat as engine
    db_storage = engine.db_storage_in_use()
    if db_storage is None:
        why = engine.container_problem()
        raise RemError("WeChat for Mac is not readable: run `co wechat` to grant access and capture keys"
                       + (f" ({why})" if why else ""))
    if not engine.KEY_MAP.is_file():
        raise RemError("No WeChat keys saved: run `co wechat key capture`")
    owner = engine.owner_username(db_storage)
    try:
        with closing(_open_wechat_contacts(engine, db_storage)) as contacts:
            known = engine.names(contacts)
            verified = engine.verified_accounts(contacts)
    except (ValueError, sqlite3.Error, OSError) as error:
        raise RemError("WeChat contacts could not be read; run `co wechat doctor`") from error
    other, mine = [], []
    for row in engine.every_message(db_storage, known):
        if row["chat"] == owner or row["chat"] in verified:
            row = {**row, "not_person": True}
        (mine if row["sender"] == owner else other).append(row)
    return (("other", other), ("user", mine))


def _open_wechat_contacts(engine, db_storage):
    path = db_storage / "contact" / "contact.db"
    key = engine.key_for(path)
    if not key:
        raise RemError("No WeChat contact database key; run `co wechat key capture`")
    return engine.open_readonly(engine.decrypt_db(path, key))


def _wechat_by_chat() -> dict:
    """Share one short-lived, in-memory snapshot across research jobs in a process."""
    global _wechat_snapshot
    with _WECHAT_LOCK:
        if (_wechat_snapshot is not None and _wechat_snapshot[0] is _wechat_streams
                and time.monotonic() - _wechat_snapshot[1] < WECHAT_SNAPSHOT_SECONDS):
            return _wechat_snapshot[2]
        indexed = defaultdict(list)
        for role, rows in _wechat_streams():
            for row in rows:
                indexed[row["chat"]].append((role, row))
        _wechat_snapshot = (_wechat_streams, time.monotonic(), indexed)
        return indexed


def wechat_window(subscription: dict, start: datetime, *, handles: set[str] | None = None,
                  counterpart_only: bool = False, legacy: dict | None = None) -> list[dict]:
    """Read one authorized research window once. A person's DMs match exact handles."""
    if not subscription.get("enabled") or not subscription.get("consented"):
        raise RemError("Source is disabled or not yet authorized; run start to confirm access")
    chats = set(subscription.get("chats") or [])
    if not chats:
        return []
    since = max(start, timestamp(subscription["since"])) if subscription.get("since") else start
    items = []
    for chat, rows in _wechat_by_chat().items():
        if not _chat_chosen(chat, chats, rows[0][1]):
            continue
        if counterpart_only and (not _one_to_one(chat) or rows[0][1].get("not_person")):
            continue
        if handles is not None and _one_to_one(chat) and chat.lower() not in handles:
            continue
        for role, row in rows:
            if not _said(row, "wechat"):
                continue
            if counterpart_only and (role != "other" or (row.get("sender") or "").casefold() != chat.casefold()
                                     or row.get("kind", "text") != "text"):
                continue
            when = timestamp(row["at"])
            if when >= since and (text := _text(row, "wechat")).strip():
                item = _item("wechat", chat, row, role, when, text)
                if legacy:
                    old = "wechat:" + hashlib.sha256(f"{chat}/{row['id']}".encode()).hexdigest()[:12]
                    saved = legacy.get(old)
                    if (saved and saved["time"] == item["timestamp"] and saved["excerpt"] == text
                            and saved["sender"] == item["speaker"]):
                        items.append((when, chat, row["id"], {**item, "source": old}))
                items.append((when, chat, row["id"], item))
    return [item for _, _, _, item in sorted(items, key=lambda row: row[:3])]


WECHAT_CITATION = re.compile(r"wechat:[0-9a-f]{12}")


def citable_chat_item(item: dict) -> dict:
    """Hide legacy WeChat storage references when laying out evidence."""
    if "reference" in item and WECHAT_CITATION.fullmatch(item.get("source") or ""):
        return {key: value for key, value in item.items() if key != "reference"}
    return item


def wechat_evidence(directory: Path, originals: list[dict]) -> dict:
    """Make an extracted batch auditable for both manual and scheduled maintenance."""
    path = directory / "wechat-originals.json"
    write_json(path, originals, readable=True)
    return {"role": "original_evidence", "source": "investigation:original-evidence",
            "file": str(path), "timestamp": originals[-1]["timestamp"],
            "text": f"Check the digest and citations against the original messages in {path}."}


def retry_material(items, *, root=None):
    """Keep the messages a parked WeChat page needs after its private task folder is scrubbed."""
    digest = next((i for i in items if i.get("role") == "extract" and i.get("source") == "wechat"), None)
    if not digest:
        return items
    files = [i for i in items if i.get("role") == "original_evidence"
             and Path(i["file"]).name == "wechat-originals.json"]
    if not files:
        return items
    wanted = set(digest["sources"])
    messages = {m["source"]: m for item in files for m in read_json(Path(item["file"]), [])
                if m.get("source") in wanted}
    messages.update({m["source"]: m for m in items if m.get("source") in wanted})
    if root is not None and wanted - messages.keys():
        # A 1.9.8a22 ledger may outlive its evidence file. Use only
        # currently authorized messages matching the original IDs.
        from .service import subscriptions
        sub = subscriptions(root).get("wechat", {})
        if sub.get("enabled") and sub.get("consented"):
            # A legacy hash alone cannot distinguish two uses of the same
            # number. Reopen it only with corroborating retained evidence.
            saved = {s: entry for s in wanted - messages.keys() if (entry := wechat_context(root, s, True))}
            options = {"legacy": saved} if saved else {}
            for row in wechat_window(sub, datetime.min.replace(tzinfo=timezone.utc), **options):
                if row["source"] in wanted:
                    messages.setdefault(row["source"], row)
    if missing := wanted - messages.keys():
        if root is not None:
            raise RemError(f"WeChat retry is missing original messages ({len(missing)}). "
                           "Check source access and sync WeChat for Mac before retrying.")
        return items  # keep the digest and its IDs for a later retry
    other = [i for i in items if i is not digest and i not in files and i.get("source") not in wanted]
    return [*messages.values(), *other]


def retain_wechat_originals(root: Path, items: list[dict], cited: set[str]) -> None:
    """Keep only cited WeChat material in the owner's private notebook."""
    from .project_material import REDACTED

    for item in items:
        source, body = item.get("source", ""), item.get("text")
        if source not in cited or not WECHAT_CITATION.fullmatch(source) or not isinstance(body, str):
            continue
        path = state_path(root, f"chat-sources/{source.split(':', 1)[1]}.json")
        room = item.get("correspondent")
        thread = "wechat:" + hashlib.sha256(room.encode()).hexdigest() if room else source
        direction = {"user": "outgoing", "other": "incoming"}.get(item.get("role"), "unknown")
        original = {"source": source, "excerpt": KEY_SHAPES.sub(REDACTED, body),
                    "time": item.get("timestamp", ""), "sender": item.get("speaker", ""), "truncated": False}
        if path.is_file():
            # Legacy IDs can recur across databases. Never replace an existing quote or infer its room.
            saved = read_json(path, {})
            if not room or saved.get("thread") or any(saved.get(k) != v for k, v in original.items()):
                continue
            original = saved
        write_json(path, {**original, "thread": thread, "direction": direction})


def wechat_context(root: Path, source: str, private: bool) -> dict | None:
    if not private or not WECHAT_CITATION.fullmatch(source):
        return None
    saved = read_json(state_path(root, f"chat-sources/{source.split(':', 1)[1]}.json"), {})
    return {**saved, "source": "wechat"} if saved.get("source") == source else None


# Characters that render as nothing or as a blank: Hangul fillers and zero-width marks people put in WeChat names.
_FILLERS = frozenset("\u3164\u115f\u1160\uffa0\u200b\u200c\u200d\u2060\ufeff")


def usable_name(text: str) -> bool:
    """A name worth titling a page: at least one letter, digit or CJK character, not only punctuation, blanks or
    emoticons. WeChat nicknames such as ".", "...", "^ ^", "。" or a filler blank are not (#3368)."""
    import unicodedata
    return any(unicodedata.category(ch)[0] in "LN" and ch not in _FILLERS for ch in text or "")


def preview_line(text: str, limit: int = 80) -> str:
    """One line of a message for a page header: whitespace collapsed, markdown brackets dropped (so a pasted "[1]" or
    "[personal]" is never read as a citation or a privacy mark), cut at `limit` characters."""
    line = " ".join(str(text).replace("[", "").replace("]", "").split())
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def wechat_title(username: str, *names: str) -> str:
    """The first usable of the owner's remark and the contact's nickname; else a plain placeholder with a short
    hint, never the raw id. "" when the contact has no name at all (left out, as before)."""
    # A "name" that is only the raw id is no name: such a contact is left out, as before.
    tried = [name for name in (" ".join((n or "").split()) for n in names) if name != username]
    for name in tried:
        if usable_name(name):
            return name
    if not any(tried):
        return ""
    return f"微信好友（无名字 · …{username[-4:]}）"


def wechat_people(min_messages: int = 1, *, chats=None, since="", strict=False) -> list[dict]:
    """Candidate people from WeChat for Mac: every friend in the address book, plus anyone with a one-to-one chat.

    Shape matches the map's mail rows ({address, name, mails, sent, received}), with the bare WeChat id as
    the address so investigation's handle match finds the chat (its correspondent is that id). Read-only.
    `friend` marks an address-book friend (worth a page with no messages: the owner added them, #3347) and
    `remark` one the owner named. Counts come from the chats this Mac holds, else 0: WeChat for Mac keeps only
    what was synced to it, so most friends have none here. Groups, official and verified accounts (brands,
    companies, services), service chats and people only met in groups are left out. [] when WeChat isn't readable.
    """
    from ..useful_tools import wechat as engine
    db_storage = engine.db_storage_in_use()
    if db_storage is None or not engine.KEY_MAP.is_file():
        if strict:
            raise RemError("WeChat is not readable; run `co wechat doctor`")
        return []
    try:
        contacts = _open_wechat_contacts(engine, db_storage)
        known = engine.names(contacts)
        verified = engine.verified_accounts(contacts)
        book = engine.friends(contacts)
    except RemError:
        if strict:
            raise
        return []
    except (ValueError, sqlite3.Error, OSError) as error:
        if strict:
            raise RemError("WeChat contacts could not be read; run `co wechat doctor`") from error
        return []
    owner = engine.owner_username(db_storage)
    chosen = set(chats if chats is not None else (EVERY_PERSON,))
    start = timestamp(since).isoformat() if since else ""
    def is_person(handle):
        return (_one_to_one(handle) and handle != owner and handle not in verified
                and (EVERY_PERSON in chosen or handle in chosen))

    # When the owner last talked with each friend, and how much lately: People's columns read these (#3346).
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    counts = {}
    for row in engine.every_message(db_storage, known):
        chat = row["chat"]
        # A verified account (verify_flag set: a brand, a company or a service) is not a person (#3339).
        at = row.get("at") or ""
        if not is_person(chat) or not _said(row, "wechat") or at < start:
            continue
        c = counts.setdefault(chat, {"name": row["chat_name"], "mails": 0, "sent": 0, "received": 0,
                                     "last": "", "last_mine": None, "n90": 0, "first": "", "preview": ""})
        c["mails"] += 1
        c["sent" if row["sender"] == owner else "received"] += 1
        if at >= c["last"]:
            c["last"], c["last_mine"] = at, row["sender"] == owner
            # What was last said, for the page header before any investigation (#3372); the reader curtains it.
            c["preview"] = preview_line(row.get("text") or "")
        if at and (not c["first"] or at < c["first"]):
            c["first"] = at
        c["n90"] += at >= cutoff
    friend_ids = {f["username"] for f in book}
    remarked = {f["username"] for f in book if f["remark"].strip()}
    by_user = {f["username"]: f for f in book}
    people = []
    for chat, c in counts.items():
        entry = by_user.get(chat)
        name = wechat_title(chat, entry["remark"], entry["nick_name"]) if entry else wechat_title(chat, c["name"] or "")
        # A real name, not the raw id and not a group/service; the id is the handle, the name titles the page.
        if c["mails"] < min_messages or not name or name == chat:
            continue
        people.append({"address": chat, "name": name, "mails": c["mails"], "sent": c["sent"],
                       "received": c["received"], "kind": "wechat", "friend": chat in friend_ids,
                       "remark": chat in remarked, "last": c["last"], "last_mine": c["last_mine"], "n90": c["n90"],
                       "first": c["first"], "preview": c["preview"]})
    # The rest of the address book: a friend with no chat on this Mac is still someone the owner knows (#3347).
    for f in book:
        chat, name = f["username"], wechat_title(f["username"], f["remark"], f["nick_name"])
        if chat in counts or not is_person(chat) or not name or name == chat:
            continue
        people.append({"address": chat, "name": name, "mails": 0, "sent": 0, "received": 0, "kind": "wechat",
                       "friend": True, "remark": chat in remarked})
    return people


def seed_chat_people(root, subscriptions: dict) -> list[str]:
    """The WeChat people pages a map of that source creates; the generic onboarding step does the work (#3331).

    Kept for its callers: additive and local, no model and no network. A contact already on a page by handle
    is left alone, a full-name match gains the WeChat id, the rest get mapped pages.
    """
    from . import onboard
    created = []
    for name, sub in (subscriptions or {}).items():
        if sub.get("kind") == "wechat" and sub.get("enabled") and sub.get("consented"):
            people = onboard.onboard(root, name, sub, 0)["people"]
            created += [row["record"] for row in people["create"]]
    return created

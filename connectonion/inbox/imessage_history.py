"""
Purpose: The iMessage history already on this Mac: recent chats, one chat's messages, and a search across all of them (read-only)
LLM-Note:
  Dependencies: imports from [inbox/imessage.py (IMessage: rows(), to_message(), attachments(); apple_time, decode_attributed_body, is_chat_id, APPLE_EPOCH)] | imported by [cli/commands/imessage_commands.py] | tested by [tests/unit/test_imessage_history.py]
  Data flow: recent() → chat rows with their newest message date, one entry per conversation | find() → who the caller named (chat id, phone, email, group name) → the conversations it fits | read() → one conversation's newest messages, returned oldest first | search() → every message newest first, matched on text and attachment names
  State/Effects: read-only: the caller opens chat.db mode=ro with IMessage.connect(); nothing is written anywhere, and the inbox (queue, cursor, log) is not touched
  Integration: a conversation is every chat row with the same chat_identifier, because Messages keeps one row per service (iMessage and SMS) for the same person; its id is the newest row's chat.guid, which `co imessage send` takes back
  Errors: sqlite3 errors reach the caller | text that cannot be decoded is counted by search(), never skipped silently
"""

import re
from typing import Iterator, Optional

from .imessage import APPLE_EPOCH, IMessage, apple_time, decode_attributed_body, is_chat_id

# Full message rows are fetched this many at a time: their text can sit in a
# blob, and sorting a whole history of blobs to show 20 messages is waste.
CHUNK = 200
GROUP = 43  # chat.style of a group; 45 is one person
# Fewer digits than this is an extension or a short code: match it exactly.
PHONE_DIGITS = 7
# message.date is nanoseconds since macOS 10.13 and seconds before it.
_SECONDS = "(CASE WHEN m.date > 100000000000 THEN m.date / 1000000000 ELSE m.date END)"


def conversations(db) -> list:
    """Every conversation on this Mac, newest first: id, kind, name, people, at."""
    people: dict = {}
    for row in db.execute("SELECT j.chat_id, h.id FROM chat_handle_join j "
                          "JOIN handle h ON h.ROWID = j.handle_id ORDER BY h.ROWID"):
        people.setdefault(row[0], []).append(row[1])
    found: dict = {}
    for row in db.execute("SELECT c.ROWID AS chat, c.guid, c.chat_identifier, c.display_name, c.style, "
                          "MAX(m.date) AS newest FROM chat c "
                          "JOIN chat_message_join j ON j.chat_id = c.ROWID "
                          "JOIN message m ON m.ROWID = j.message_id "
                          "GROUP BY c.ROWID ORDER BY newest DESC"):
        key = row["chat_identifier"] or row["guid"]
        chat = found.setdefault(key, {
            "id": row["guid"], "key": key, "kind": "group" if row["style"] == GROUP else "direct",
            "name": "", "people": [], "at": apple_time(row["newest"]), "rows": [], "guids": []})
        chat["rows"].append(row["chat"])
        chat["guids"].append(row["guid"])
        chat["name"] = chat["name"] or row["display_name"] or ""
        chat["people"] += [p for p in people.get(row["chat"], []) if p not in chat["people"]]
    return list(found.values())


def label(chat: dict) -> str:
    """What to call a conversation: its name, else who is in it."""
    return chat["name"] or ", ".join(chat["people"]) or chat["key"]


def find(chats: list, who: str) -> list:
    """The conversations `who` names. One is an answer; several is a question for the caller."""
    who = who.strip()
    if not who:
        return []
    if is_chat_id(who):
        # The part after the last ";" is chat_identifier. Newer macOS writes
        # "any;-;+61…" where older wrote "iMessage;-;+61…" for the same person.
        who = who.split(";")[2]
        return [c for c in chats if c["key"] == who]
    exact = [c for c in chats if who.casefold() in (c["key"].casefold(), c["name"].casefold())]
    if exact:
        return exact
    phone = re.sub(r"[\s().-]", "", who)
    if re.fullmatch(r"\+?\d+", phone):
        # 0412 345 678 and +61 412 345 678 are the same phone. A "+" already
        # names the country, so only a local number may match by its ending.
        local = phone.lstrip("0")
        return [c for c in chats if c["kind"] == "direct" and (
            c["key"] == phone or (not phone.startswith("+") and len(local) >= PHONE_DIGITS
                                  and c["key"].startswith("+") and c["key"].endswith(local)))]
    return [c for c in chats if c["name"] and who.casefold() in c["name"].casefold()]


def _newest_first(app: IMessage, db, chat: Optional[dict], since: Optional[float]) -> Iterator:
    """Full rows, newest first, fetched a chunk at a time."""
    where, params = ["1"], []
    if chat is not None:
        where.append(f"m.ROWID IN (SELECT message_id FROM chat_message_join WHERE chat_id IN "
                     f"({','.join('?' * len(chat['rows']))}))")
        params += chat["rows"]
    if since is not None:
        where.append(f"{_SECONDS} >= ?")
        params.append(since - APPLE_EPOCH)
    ids = [r[0] for r in db.execute(f"SELECT m.ROWID FROM message m WHERE {' AND '.join(where)} "
                                    f"ORDER BY {_SECONDS} DESC, m.ROWID DESC", params)]
    for start in range(0, len(ids), CHUNK):
        wanted = ids[start:start + CHUNK]
        rows = {r["ROWID"]: r for r in app.rows(
            db, f"m.ROWID IN ({','.join('?' * len(wanted))}) GROUP BY m.ROWID", wanted)}
        yield from (rows[i] for i in wanted if i in rows)


def _record(app: IMessage, db, row, chat: Optional[dict]) -> Optional[dict]:
    """One message as the agent reads it, or None for a Tapback or a group event.
    `chat` is its conversation; None for a message Messages kept outside any."""
    message = app.to_message(row, db=db)
    if message is None:
        return None
    record = {"id": message.id, "chat": chat["id"] if chat else message.chat,
              "chat_name": label(chat) if chat else message.chat, "at": message.at, "sender": message.sender,
              "from_me": bool(row["is_from_me"]), "kind": message.kind, "text": message.text}
    if message.quoted:
        record["quoted"] = message.quoted
    if message.attachments:
        record["files"] = [{"name": a["name"], "path": a["path"]} for a in message.attachments]
    return record


def read(app: IMessage, db, chat: dict, last: int, since: Optional[float] = None) -> tuple:
    """(the newest `last` messages, oldest first; whether there are older ones)."""
    kept = []
    for row in _newest_first(app, db, chat, since):
        record = _record(app, db, row, chat)
        if record is None:
            continue
        if len(kept) == last:
            return kept[::-1], True
        kept.append(record)
    return kept[::-1], False


def recent(app: IMessage, db, last: int) -> tuple:
    """(the `last` conversations with their newest message, newest first; how many there are in all)."""
    chats = conversations(db)
    rows = []
    for chat in chats[:last]:
        messages, _ = read(app, db, chat, 1)
        rows.append({"id": chat["id"], "kind": chat["kind"], "name": label(chat), "people": chat["people"],
                     "at": messages[0]["at"] if messages else chat["at"], "last": messages[0] if messages else None})
    return rows, len(chats)


def search(app: IMessage, db, words: str, last: int, chat: Optional[dict] = None,
           since: Optional[float] = None) -> tuple:
    """(the newest `last` matches, newest first; whether older ones exist; messages whose text could not be read)."""
    needle, hits, unread = words.casefold(), [], 0
    by_guid = {guid: c for c in conversations(db) for guid in c["guids"]}
    for row in _newest_first(app, db, chat, since):
        if row["associated_message_type"] or row["item_type"]:
            continue
        text = row["text"] or decode_attributed_body(row["attributedBody"]) or ""
        if row["cache_has_attachments"]:
            text += "\n" + "\n".join(a["name"] for a in app.attachments(db, row["ROWID"]))
        elif not text and row["attributedBody"]:
            unread += 1
        if needle not in text.casefold():
            continue
        record = _record(app, db, row, by_guid.get(row["chat_guid"]))
        if record is None:
            continue
        if len(hits) == last:
            return hits, True, unread
        hits.append(record)
    return hits, False, unread

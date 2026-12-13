"""Local archived messages. Never connect, start a listener or claim a queue entry."""

import json
from heapq import nlargest
from datetime import datetime
from typing import Annotated, Optional

import typer

from .discord_admin import Json, Message, _id
from .discord_rest import fail
from .command_tips import selected_tip, success_tips_enabled
from .. import style


DM = Annotated[bool, typer.Option("--dm", help="Only confirmed personal one-to-one DMs. Excludes groups and unknowns.")]
Chat = Annotated[Optional[str], typer.Option("--chat", callback=_id, help="Conversation ID from co discord chats.")]
Sender = Annotated[Optional[str], typer.Option("--sender", help="Exact sender ID or display name.")]
Since = Annotated[Optional[str], typer.Option("--since", help="Window like 7d or an ISO date in UTC.")]
Count = Annotated[int, typer.Option("--limit", "-n", min=1, max=1000, help="Most recent matches to show.")]


IncludeSent = Annotated[bool, typer.Option("--include-sent", help="Also show archived messages you wrote.")]


def _rows(include_sent=False):
    yield from _file_rows("received.jsonl", False)
    if include_sent:
        yield from _file_rows("own.jsonl", True)


def _file_rows(filename, from_me):
    from ...inbox.store import Inbox, Message, default_home
    path = default_home("discord") / filename
    confirmed = {(r.get("id"), r.get("chat")) for r in Inbox._records(path.parent / "confirmed-direct.jsonl")
                 if isinstance(r.get("id"), str) and isinstance(r.get("chat"), str)} if not from_me else set()
    for record in Inbox._records(path):
        ids = (record.get("id"), record.get("chat"))
        if not all(isinstance(v, str) and v.isascii() and v.isdigit() for v in ids):
            continue
        # Rebuild the normalized message. Even a --raw listener may have saved
        # extra gateway data which has no place in a search result.
        row = Message.from_dict(record).to_dict()
        row.setdefault("chat_type", "direct" if ids in confirmed else "unknown")
        if from_me:
            row["from_me"] = True
        yield row


def _order(row):
    try:
        at = datetime.fromisoformat(row["at"])
        stamp = at.timestamp() if at.tzinfo else 0
    except (ValueError, OverflowError, OSError):
        stamp = 0
    return stamp, int(row["id"])


def _matches(query, dm, chat, sender, since, include_sent):
    from .mail_window import parse_since

    try:
        start = parse_since(since) if since else None
    except (ValueError, OverflowError) as exc:
        raise typer.BadParameter(str(exc), param_hint="--since") from None
    for row in _rows(include_sent):
        if dm and row["chat_type"] != "direct":
            continue
        if chat and chat != row["chat"]:
            continue
        if sender and sender not in (row["sender"], row["sender_name"]):
            continue
        if start:
            try:
                at = datetime.fromisoformat(row["at"])
            except ValueError:
                continue
            if not at.tzinfo or at < start:
                continue
        if query in row["text"].casefold():
            yield row


def _show(rows, as_json, single=False):
    if as_json:
        print(json.dumps(rows[0] if single else rows, ensure_ascii=False))
    elif not rows:
        print("No matching local messages. Offline periods and older Discord history may be missing.")
    else:
        out = style.console()
        for row in rows:
            sender = "You" if row.get("from_me") else row["sender_name"] or row["sender"]
            line = f"{row['id']}  {row['chat_type']} {row['chat']}  {row['at']}  {sender}  {row['text']}"
            out.print("".join(c if c.isprintable() else " " for c in line), markup=False, emoji=False)
    if success_tips_enabled():
        tip = "co discord inbox --help"
        if rows:
            tip = (f"co discord inbox --chat {rows[0]['chat']}" if single
                   else f"co discord read {rows[0]['id']}")
        style.console(stderr=True).print(style.next_line(selected_tip(tip)))


def inbox(dm: DM = False, chat: Chat = None, sender: Sender = None, since: Since = None,
          limit: Count = 20, as_json: Json = False, include_sent: IncludeSent = False):
    """Read-only local inbound messages, newest timestamps first. Includes handled messages.
    For an explicit history import see co discord backfill. Use --dm for personal DMs, ls for the unread queue."""
    rows = nlargest(limit, _matches("", dm, chat, sender, since, include_sent), key=_order)
    _show(rows, as_json)


def search(query: Annotated[str, typer.Argument(help="Case-insensitive text to find.")],
           dm: DM = False, chat: Chat = None, sender: Sender = None, since: Since = None,
           limit: Count = 20, as_json: Json = False, include_sent: IncludeSent = False):
    """Search locally received Discord messages by text. Read-only. Discord history outside this log is absent."""
    if not query.strip():
        raise typer.BadParameter("Supply nonblank message text.")
    rows = nlargest(limit, _matches(query.casefold(), dm, chat, sender, since, include_sent), key=_order)
    _show(rows, as_json)


def read(message: Message, as_json: Json = False):
    """Read-only lookup by message ID from inbox or search. Leaves the local queue and Discord read state alone."""
    row = next((row for row in _rows(include_sent=True) if row["id"] == message), None)
    if row is None:
        fail("No such message in the local Discord inbox.", "co discord inbox")
    _show([row], as_json, single=True)


def register(app):
    app.command("inbox", epilog="Example:  co discord inbox --dm --since 7d --json")(inbox)
    app.command("search", epilog='Example:  co discord search "agenda" --dm -n 10')(search)
    app.command("read", epilog="Example:  co discord read 345 --json")(read)

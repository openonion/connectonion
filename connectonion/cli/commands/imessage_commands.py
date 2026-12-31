"""
Purpose: `co imessage recent | read | search` — read the iMessage history already on this Mac, the way `co wechat` reads WeChat's (experimental, macOS only)
LLM-Note:
  Dependencies: imports from [json, sqlite3, sys, datetime, typer, inbox (provider), inbox/imessage_history.py, command_tips.py, mail_window.py (parse_since), cli/style.py] | imported by [cli/main.py (the imessage group)] | tested by [tests/unit/test_imessage_history.py]
  Data flow: provider("imessage").missing() → stop with exit 3 and the setup step | else open chat.db read-only → imessage_history → lines for a person, or one JSON object per line with --json | the Next: line comes after the results: stdout, or stderr under --json
  State/Effects: Read-only: nothing is sent, nothing is written, and the listener's queue, cursor and log are not touched
  Integration: unlike `chats` and `log`, which show what `co imessage listen` received, these read chat.db itself, so they need no listener and reach back as far as this Mac does
  Errors: exit 3 when macOS, Messages or Full Disk Access is missing | exit 1 when no conversation, or more than one, fits the name, and when chat.db stays locked | a bad --since is a usage error (exit 2)
"""

import json
import sqlite3
import sys
from datetime import datetime
from typing import Optional

import typer

from ...inbox import imessage_history as history
from ...inbox import provider
from .. import style
from .command_tips import mark_next_step_named, print_tip, selected_tip
from .mail_window import parse_since

ON_THIS_MAC = ("Only what is on this Mac is searched: older messages may still be in iCloud or on the iPhone "
               "(Messages > Settings > iMessage > Messages in iCloud).")


def _fail(text: str, code: int = 1) -> None:
    print(text, file=sys.stderr)
    if "Next: " in text:
        mark_next_step_named()
    raise typer.Exit(code)


def _with_history(work):
    """Run work(app, db) on chat.db, read-only, or stop with what is missing and its fix."""
    app = provider("imessage")
    problems = app.missing()
    if problems:
        _fail(problems[0], 3)
    try:
        with app.connect() as db:
            return work(app, db)
    except sqlite3.OperationalError as exc:
        if "locked" not in str(exc) and "busy" not in str(exc):
            raise
        _fail(f"Messages is writing to its database ({exc}). Wait a few seconds and run this again. "
              "Next: co imessage check")


def _next(command: str, as_json: bool) -> None:
    """After the results: on stdout, or on stderr under --json so stdout stays parseable."""
    if not as_json:
        print_tip(f"Next: {command}")
        return
    sys.stdout.flush()
    style.console(stderr=True).print(style.markup(f"Next: {selected_tip(command)}"))
    mark_next_step_named()


def _since(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return parse_since(value).timestamp()
    except (ValueError, OverflowError) as exc:
        raise typer.BadParameter(str(exc), param_hint="--since") from None


def _one(chats: list, who: str) -> dict:
    """The one conversation `who` names. Never a guess: the wrong chat reads like the right one."""
    found = history.find(chats, who)
    if len(found) == 1:
        return found[0]
    if not found:
        _fail(f"No iMessage chat on this Mac fits {who!r}. Use a phone number, an email, a group's name or a chat id. "
              "Names saved in Contacts are not read. Next: co imessage recent")
    listed = "\n".join(f"  {_quoted(c['id'])}  {_line(history.label(c))}" for c in found[:10])
    _fail(f"{len(found)} chats fit {who!r}. Name one by its chat id:\n{listed}\nNext: co imessage read '<chat id>'")


def _quoted(chat_id: str) -> str:
    """A chat id has semicolons, which end a shell command unless quoted."""
    return f'"{chat_id}"'


def _line(text: str, width: int = 0) -> str:
    """One printable line: a message is other people's text and must not steer a terminal."""
    line = "".join(c if c.isprintable() else " " for c in " ".join(text.split()))
    return line if not width or len(line) <= width else line[:width - 1] + "…"


def _when(at: str) -> str:
    return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")


def _body(message: dict) -> str:
    names = ", ".join(f["name"] for f in message.get("files", []) if f["name"])
    return message["text"] + (f" ({names})" if names else "")


def _snippet(text: str, needle: str, width: int = 120) -> str:
    """The part of a message that holds the match, on one line."""
    line = _line(text)
    start = max(line.casefold().find(needle.casefold()) - width // 3, 0) if len(line) > width else 0
    return ("…" if start else "") + line[start:start + width] + ("…" if start + width < len(line) else "")


def _print_json(rows: list) -> None:
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


def handle_recent(last: int, as_json: bool) -> None:
    rows, total = _with_history(lambda app, db: history.recent(app, db, last))
    if as_json:
        _print_json(rows)
    else:
        for row in rows:
            newest = row["last"]
            said = f"{newest['sender']}: {_line(_body(newest), 60)}" if newest else ""
            print(f"{row['id']}\t{row['kind']}\t{_when(row['at'])}\t{_line(row['name'], 40)}\t{said}")
    if not rows:
        print("No iMessage chats on this Mac yet. " + ON_THIS_MAC, file=sys.stderr)
        _next("co imessage check", as_json)
        return
    if total > len(rows):
        print(f"The newest {len(rows)} of {total} chats. For more, raise -n.", file=sys.stderr)
    _next(f"co imessage read {_quoted(rows[0]['id'])}", as_json)


def handle_read(who: str, last: int, since: Optional[str], as_json: bool) -> None:
    start = _since(since)

    def work(app, db):
        chat = _one(history.conversations(db), who)
        return chat, *history.read(app, db, chat, last, start)

    chat, rows, more = _with_history(work)
    if as_json:
        _print_json(rows)
    else:
        for row in rows:
            first, *rest = [_line(part) for part in _body(row).splitlines()] or [""]
            print(f"{_when(row['at'])}  {row['sender']}  {first}")
            for part in rest:
                print(f"    {part}")
    if not rows:
        print("No messages in that window. " + ON_THIS_MAC, file=sys.stderr)
    elif more:
        print(f"The newest {len(rows)} messages; there are older ones. For more, raise -n.", file=sys.stderr)
    _next(f'co imessage search "<words>" --chat {_quoted(chat["id"])}', as_json)


def handle_search(words: str, chat: Optional[str], last: int, since: Optional[str], as_json: bool) -> None:
    if not words.strip():
        raise typer.BadParameter("Supply the words to look for.", param_hint="WORDS")
    start = _since(since)

    def work(app, db):
        only = _one(history.conversations(db), chat) if chat else None
        return history.search(app, db, words.strip(), last, only, start)

    rows, more, unread = _with_history(work)
    if as_json:
        _print_json(rows)
    else:
        for row in rows:
            print(f"{_when(row['at'])}  {row['chat']}  {_line(row['chat_name'], 40)}  {row['sender']}  "
                  f"{_snippet(_body(row), words.strip())}")
    if not rows:
        print(f"No message on this Mac contains {words.strip()!r}. " + ON_THIS_MAC, file=sys.stderr)
    elif more:
        print(f"The newest {len(rows)} matches; there are older ones. For more, raise -n.", file=sys.stderr)
    if unread:
        print(f"Not complete: {unread} messages looked at here have text co could not decode, so a match in them "
              "is missing.", file=sys.stderr)
    _next(f"co imessage read {_quoted(rows[0]['chat'])}" if rows else "co imessage recent", as_json)

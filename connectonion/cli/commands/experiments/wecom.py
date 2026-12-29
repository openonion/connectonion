"""WeCom (企业微信) through its official CLI, wecom-cli 1.2.1 or later (#4088).

wecom-cli owns the login and the API; each command here is one call to it.
"""

import json
import re
from enum import Enum
from typing import Optional

import typer

from .api import group, mutation, text_file
from .native import run

wecom_app = group(
    "wecom",
    "WeCom: colleagues, calendar, to-dos, documents, meeting notes and bot messages, through wecom-cli.",
    "npm install -g @wecom/cli (1.2.1 or later), then wecom-cli auth init; wecom-cli keeps the login",
    "todos",
)


class Status(str, Enum):
    proceed = "proceed"
    finished = "finished"


CURSOR = typer.Option(None, "--cursor", help="next_cursor from the previous response")


def _call(*command: str, **body) -> None:
    """One wecom-cli call; fields that are None are left out."""
    body = {name: value for name, value in body.items() if value is not None}
    run("wecom-cli", [*command, "--json", json.dumps(body, ensure_ascii=False)])


def _moment(value: Optional[str], day: str = None) -> Optional[str]:
    """'2027-01-05 14:00' as WeCom takes it. A date alone means `day` (a clock time) on that date."""
    if value is None:
        return None
    if day and re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        return f"{value} {day}"
    if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", value):
        return value + ":00"
    raise typer.BadParameter(f'Give a time as "2027-01-05 14:00", not {value!r}.')


DAY_START, DAY_END = "00:00:00", "23:59:59"


@wecom_app.command("check", epilog="Example: co wecom check")
def check():
    """Print authorized or unauthorized, as plain text from wecom-cli. Read-only."""
    run("wecom-cli", ["auth", "show", "--status"])


@wecom_app.command("contacts", epilog='Example: co wecom contacts "Alice"')
def contacts(name: str = typer.Argument(..., help="Name, pinyin, English name or alias")):
    """Search colleagues, with their user IDs. Read-only."""
    _call("contact", "users", "search", keywords=[name])


@wecom_app.command("todos", epilog='Example: co wecom todos --search "invoice" --status finished')
def todos(
    search: Optional[str] = typer.Option(None, help="Words the to-do must contain, separated by spaces"),
    status: Status = typer.Option(Status.proceed, help="Open (proceed) or finished"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=20, help="Page size"),
    cursor: Optional[str] = CURSOR,
):
    """Read to-dos you created or take part in. Read-only."""
    _call("todo", "list", status_filter=[status.value], limit=limit, keywords=[search] if search else None,
          cursor=cursor)


@wecom_app.command("todo-create", epilog='Example: co wecom todo-create "Send the contract" --due 2027-01-05 --yes')
def todo_create(
    title: str = typer.Argument(..., help="To-do title"),
    due: Optional[str] = typer.Option(None, help='Deadline: 2027-01-05, or "2027-01-05 09:00:00"'),
    assign: Optional[list[str]] = typer.Option(None, help="User ID from contacts; repeat for more. Omitted means yourself"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Details as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Create the to-do; otherwise preview"),
):
    """Creates a to-do only with --yes. WeCom may remind the people assigned to it."""
    item = {"title": title}
    if input_file:
        item["description"] = text_file(input_file)
    if assign:
        item["follower_ids"] = assign
    if due:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d:\d\d)?", due):
            raise typer.BadParameter('--due takes 2027-01-05 or "2027-01-05 09:00:00".')
        item["deadline"] = {"type": "datetime" if " " in due else "date", "value": due}
    if mutation(yes, "Create WeCom to-do", {"items": [item]}):
        _call("todo", "create", items=[item])


@wecom_app.command("todo-done", epilog="Example: co wecom todo-done TODO_ID --yes")
def todo_done(
    todo: str = typer.Argument(..., help="todo_id from todos"),
    everyone: bool = typer.Option(False, "--everyone", help="Finish it for everyone in it, not only for you"),
    yes: bool = typer.Option(False, help="Finish the to-do; otherwise preview"),
):
    """Changes a to-do to finished, for you alone unless --everyone, only with --yes."""
    item = {"todo_id": todo, "finished_all": everyone}
    if mutation(yes, "Finish WeCom to-do", {"items": [item]}):
        _call("todo", "finish", items=[item])


@wecom_app.command("calendar", epilog="Example: co wecom calendar --from 2027-01-04 --to 2027-01-08")
def calendar(start: Optional[str] = typer.Option(None, "--from", help="First day; omitted means from now"),
             end: Optional[str] = typer.Option(None, "--to", help="Last day, included; omitted means 30 days on")):
    """Read your calendar events, the next 30 days unless dates are given. Read-only."""
    _call("calendar", "schedules", "list", begin_time=_moment(start, DAY_START), end_time=_moment(end, DAY_END))


@wecom_app.command("event-create", epilog='Example: co wecom event-create "Q1 review" '
                                          '--start "2027-01-05 14:00" --end "2027-01-05 15:00"')
def event_create(
    title: str = typer.Argument(..., help="Event title"),
    start: str = typer.Option(..., "--start", help='"2027-01-05 14:00", as WeCom shows times to you'),
    end: str = typer.Option(..., "--end", help='"2027-01-05 15:00"'),
    invite: Optional[list[str]] = typer.Option(None, "--invite", help="User ID from contacts; repeat for more"),
    location: Optional[str] = typer.Option(None, "--location", help="Place, as text; does not book a room"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Notes as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Create the event; otherwise preview"),
):
    """Creates a calendar event only with --yes."""
    event = {"subject": title, "begin_time": _moment(start), "end_time": _moment(end)}
    if event["end_time"] <= event["begin_time"]:
        raise typer.BadParameter("--end has to be after --start.")
    if invite:
        event["attendees"] = [{"userid": user} for user in invite]
    if location:
        event["location"] = location
    if input_file:
        event["description"] = text_file(input_file)
    if mutation(yes, "Create WeCom event", event, note="WeCom may notify the people invited." if invite else None):
        _call("calendar", "schedules", "create", **event)


@wecom_app.command("docs", epilog='Example: co wecom docs "launch plan"')
def docs(words: str = typer.Argument(..., help="Words to look for"),
         limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="Page size"),
         cursor: Optional[str] = CURSOR):
    """Search documents, sheets and other files in WeCom Docs. Read-only."""
    _call("doc", "search", keywords=[words], limit=limit, cursor=cursor)


@wecom_app.command("doc", epilog="Example: co wecom doc https://doc.weixin.qq.com/doc/DOC_ID")
def doc(document: str = typer.Argument(..., help="Document link, or its docid from docs")):
    """Read one document's text as Markdown. Read-only."""
    _call("doc", "contents", "get", docid=document, content_type="markdown")


@wecom_app.command("meetings", epilog='Example: co wecom meetings --search "weekly" --from 2027-01-04')
def meetings(
    search: Optional[str] = typer.Option(None, "--search", help="Words in the title"),
    start: Optional[str] = typer.Option(None, "--from", help="First day"),
    end: Optional[str] = typer.Option(None, "--to", help="Last day, included"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=20, help="Page size"),
    cursor: Optional[str] = CURSOR,
):
    """Read your meetings, past ones when dates are given. Read-only."""
    _call("meeting", "search" if search else "list", keywords=[search] if search else None,
          begin_time=_moment(start, DAY_START), end_time=_moment(end, DAY_END), limit=limit, cursor=cursor)


@wecom_app.command("meeting", epilog="Example: co wecom meeting MEETING_ID")
def meeting(
    meeting_id: str = typer.Argument(..., help="meeting_id from meetings"),
    sub: Optional[str] = typer.Option(None, "--sub", help="sub_meeting_id; needed for one of a repeating series"),
    transcript: bool = typer.Option(False, "--transcript", help="What was said, instead of the details and notes"),
    cursor: Optional[str] = typer.Option(None, "--cursor", help="Next page of a transcript"),
):
    """Read one meeting's details and AI notes, or one page of its transcript. Read-only."""
    if transcript:
        _call("meeting", "original", "get", meeting_id=meeting_id, sub_meeting_id=sub, cursor=cursor)
    else:
        _call("meeting", "get", meeting_ids=[{"meeting_id": meeting_id, **({"sub_meeting_id": sub} if sub else {})}])


@wecom_app.command("chats", epilog="Example: co wecom chats")
def chats():
    """Read the last 20 chats your bot is in, with the ID that send --chat takes. Read-only."""
    _call("message", "aibot", "sessions", "list")


@wecom_app.command("send", epilog='Example: co wecom send "Report is ready" --chat CHAT_ID')
def send(
    text: Optional[str] = typer.Argument(None, help="Message, as Markdown"),
    chat: str = typer.Option(..., "--chat", help="Chat ID from chats, or a user ID from contacts"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Message as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Send the message; otherwise preview"),
):
    """Sends a message as your bot, to one group or one person, only with --yes."""
    if (text is None) == (input_file is None):
        raise typer.BadParameter("Give the message as an argument or with --input-file.")
    text = text_file(input_file) if input_file else text
    size = len(text.encode())
    if not text.strip() or size > 20480:
        raise typer.BadParameter(f"A message has 1 to 20480 bytes; this one has {size}.")
    if mutation(yes, "Send WeCom bot message", {"text": text}, target={"chat": chat},
                note="Everyone in the chat is notified at once."):
        _call("message", "aibot", "send", chat_id=chat, msg_type="markdown", markdown={"content": text})

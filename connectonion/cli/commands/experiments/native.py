"""DingTalk (钉钉) through its official CLI, dws, which keeps the login (#350).

Each command here is one call to dws. `run` is also how the other official CLIs are called.
"""

import shutil
import subprocess
from datetime import datetime, time
from typing import Optional

import typer

from .api import ExperimentError, group, mutation, text_file

dingtalk_app = group(
    "dingtalk",
    "DingTalk: colleagues, calendar, to-dos, documents, meeting notes and bot messages, through dws.",
    "install the official dws CLI, then dws auth login; dws keeps the login and selects its own profile",
    "calendar",
)
PROFILE = typer.Option(None, "--profile", help="Saved dws profile; omitted uses dws's default")
LIMIT = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size")
CURSOR = typer.Option(None, "--cursor", help="nextCursor or nextToken from the previous response")
YES = typer.Option(False, "--yes", help="Do it; otherwise preview")


def run(program: str, args: list[str], *, timeout: int = 30, env: Optional[dict] = None):
    """env replaces the child's whole environment; omitted, it inherits co's."""
    executable = shutil.which(program)
    if not executable:
        raise ExperimentError(f"Install the official {program} CLI before using this experiment.")
    try:
        result = subprocess.run([executable, *args], timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"{program} gave no answer in {timeout} seconds. Try again, or ask for less.") from None
    if result.returncode:
        raise typer.Exit(result.returncode)


def _dws(*command: str, profile: Optional[str], yes: bool = False, **flags) -> None:
    """One dws call; flags that are None are left out. yes answers dws's own question after ours."""
    args = [*command]
    for name, value in {**flags, "format": "json", "profile": profile}.items():
        if value is not None:
            args += [f"--{name.replace('_', '-')}", str(value)]
    run("dws", args + ["--yes"] if yes else args)


def _moment(value: Optional[str], day: Optional[time] = None) -> Optional[str]:
    """'2027-01-05 14:00' as dws takes it, in this computer's time zone unless one is given.

    A date alone means `day` on that date; without `day` the hour has to be given.
    """
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise typer.BadParameter(f'Give a time as "2027-01-05 14:00", not {value!r}.')
    if len(value) == 10:
        if day is None:
            raise typer.BadParameter(f'Give the hour too, as "{value} 14:00".')
        moment = datetime.combine(moment, day)
    return moment.astimezone().isoformat(timespec="seconds")


DAY_START, DAY_END = time(0, 0), time(23, 59, 59)


@dingtalk_app.command("whoami", epilog="Example: co dingtalk whoami")
def whoami(profile: Optional[str] = PROFILE):
    """Read the authenticated DingTalk user's identity, with your user ID. Read-only."""
    _dws("contact", "user", "get-self", profile=profile)


@dingtalk_app.command("people", epilog='Example: co dingtalk people "Alice"')
def people(query: str = typer.Argument(..., help="Colleague name/keyword"), profile: Optional[str] = PROFILE):
    """Search colleagues, with their user IDs; does not choose a recipient or send. Read-only."""
    _dws("contact", "user", "search", query=query, profile=profile)


@dingtalk_app.command("groups", epilog='Example: co dingtalk groups "Launch"')
def groups(query: str = typer.Argument(..., help="Consecutive words from the group's name"),
           limit: int = LIMIT, cursor: Optional[str] = CURSOR, profile: Optional[str] = PROFILE):
    """Search your group chats, with the ID that send --group takes. Read-only."""
    _dws("chat", "search", query=query, limit=limit, cursor=cursor, profile=profile)


@dingtalk_app.command("bots", epilog="Example: co dingtalk bots")
def bots(name: Optional[str] = typer.Option(None, "--name", help="Part of the bot's name"),
         page: int = typer.Option(1, "--page", min=1, help="Page number"), profile: Optional[str] = PROFILE):
    """Read the bots you created, with the robot code that send --robot takes. Read-only."""
    _dws("chat", "bot", "search", name=name, page=page, profile=profile)


@dingtalk_app.command("send", epilog='Example: co dingtalk send "Report is ready" --robot CODE --group GROUP_ID')
def send(
    text: Optional[str] = typer.Argument(None, help="Message, as Markdown"),
    robot: str = typer.Option(..., "--robot", envvar="DINGTALK_CHAT_ROBOT_CODE", help="Robot code from bots"),
    group_id: Optional[str] = typer.Option(None, "--group", help="Group ID from groups"),
    user: Optional[list[str]] = typer.Option(None, "--user", help="User ID from people; repeat for more, up to 20"),
    title: Optional[str] = typer.Option(None, "--title", help="Shown in the notification; omitted uses the first line"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Message as a UTF-8 file, or - for stdin"),
    yes: bool = YES, profile: Optional[str] = PROFILE,
):
    """Sends a bot message to one group, or to people one to one, only with --yes."""
    if bool(group_id) == bool(user):
        raise typer.BadParameter("Give either --group or --user.")
    if (text is None) == (input_file is None):
        raise typer.BadParameter("Give the message as an argument or with --input-file.")
    text = text_file(input_file) if input_file else text
    if not text.strip():
        raise typer.BadParameter("The message is empty.")
    title = title or text.strip().splitlines()[0].lstrip("# ")[:50] or "Message"
    to = {"group": group_id} if group_id else {"users": ",".join(user)}
    if mutation(yes, "Send DingTalk bot message", {"title": title, "text": text}, target={"robot": robot, **to},
                note="Everyone it goes to is notified at once."):
        _dws("chat", "message", "send-by-bot", robot_code=robot, **to, title=title, text=text, profile=profile, yes=True)


@dingtalk_app.command("calendar", epilog="Example: co dingtalk calendar --from 2027-01-04 --to 2027-01-08")
def calendar(
    start: Optional[str] = typer.Option(None, "--from", help='First day, or "2027-01-04 09:00"; omitted means today'),
    end: Optional[str] = typer.Option(None, "--to", help="Last day, included; omitted means the end of the first day"),
    limit: int = LIMIT, cursor: Optional[str] = CURSOR, profile: Optional[str] = PROFILE,
):
    """Read your calendar events, today's unless dates are given. Read-only."""
    start = start or datetime.now().date().isoformat()
    _dws("calendar", "event", "list", start=_moment(start, DAY_START), end=_moment(end or start[:10], DAY_END),
         limit=limit, cursor=cursor, profile=profile)


@dingtalk_app.command("event-create", epilog='Example: co dingtalk event-create "Q1 review" '
                                             '--start "2027-01-05 14:00" --end "2027-01-05 15:00"')
def event_create(
    title: str = typer.Argument(..., help="Event title"),
    start: str = typer.Option(..., "--start", help='"2027-01-05 14:00", in this computer\'s time zone'),
    end: str = typer.Option(..., "--end", help='"2027-01-05 15:00"'),
    invite: Optional[list[str]] = typer.Option(None, "--invite", help="User ID from people; repeat for more"),
    location: Optional[str] = typer.Option(None, "--location", help="Place, as text; does not book a room"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Description as a UTF-8 file, or - for stdin"),
    yes: bool = YES, profile: Optional[str] = PROFILE,
):
    """Creates an event in your calendar only with --yes."""
    event = {"title": title, "start": _moment(start), "end": _moment(end), "location": location,
             "attendees": ",".join(invite) if invite else None, "desc": text_file(input_file) if input_file else None}
    event = {k: v for k, v in event.items() if v is not None}
    if datetime.fromisoformat(event["end"]) <= datetime.fromisoformat(event["start"]):
        raise typer.BadParameter("--end has to be after --start.")
    if mutation(yes, "Create DingTalk event", event, note="The people invited are notified." if invite else None):
        _dws("calendar", "event", "create", **event, profile=profile, yes=True)


@dingtalk_app.command("todos", epilog="Example: co dingtalk todos")
def todos(done: bool = typer.Option(False, "--done", help="Finished to-dos instead of open ones"),
          page: int = typer.Option(1, "--page", min=1, help="Page number, 20 to a page"),
          profile: Optional[str] = PROFILE):
    """Read the to-dos assigned to you. Read-only."""
    _dws("todo", "task", "list", status=str(done).lower(), page=page, role_types="executor", profile=profile)


@dingtalk_app.command("todo-create", epilog='Example: co dingtalk todo-create "Send the contract" '
                                            '--assign USER_ID --due 2027-01-05')
def todo_create(
    title: str = typer.Argument(..., help="To-do title"),
    assign: list[str] = typer.Option(..., "--assign", help="User ID from people, or your own from whoami; "
                                                          "repeat for more"),
    due: Optional[str] = typer.Option(None, "--due", help='Deadline: 2027-01-05, or "2027-01-05 18:00"'),
    yes: bool = YES, profile: Optional[str] = PROFILE,
):
    """Creates a to-do only with --yes. DingTalk notifies the people assigned to it."""
    item = {"title": title, "executors": ",".join(assign)}
    if due:
        item["due"] = _moment(due, DAY_END)
    if mutation(yes, "Create DingTalk to-do", item):
        _dws("todo", "task", "create", **item, profile=profile, yes=True)


@dingtalk_app.command("todo-done", epilog="Example: co dingtalk todo-done TASK_ID --yes")
def todo_done(task: str = typer.Argument(..., help="Task ID from todos"),
              reopen: bool = typer.Option(False, "--reopen", help="Mark it open again"),
              yes: bool = YES, profile: Optional[str] = PROFILE):
    """Changes a to-do of yours to finished, or back to open, only with --yes."""
    if mutation(yes, "Change DingTalk to-do", {"done": not reopen}, target={"task": task}):
        _dws("todo", "task", "done", task_id=task, status=str(not reopen).lower(), profile=profile, yes=True)


@dingtalk_app.command("docs", epilog='Example: co dingtalk docs "launch plan"')
def docs(query: str = typer.Argument(..., help="Words to look for"),
         limit: int = typer.Option(10, "--limit", "-n", min=1, max=30, help="Page size"),
         cursor: Optional[str] = CURSOR, profile: Optional[str] = PROFILE):
    """Search the documents and DingTalk Drive files you can open. Read-only."""
    _dws("drive", "search", query=query, limit=limit, cursor=cursor, profile=profile)


@dingtalk_app.command("doc", epilog="Example: co dingtalk doc https://alidocs.dingtalk.com/i/nodes/DOC_ID")
def doc(node: str = typer.Argument(..., help="Document link, or its ID from docs"),
        profile: Optional[str] = PROFILE):
    """Read one document's text as Markdown. Read-only."""
    _dws("doc", "read", node=node, profile=profile)


@dingtalk_app.command("meetings", epilog='Example: co dingtalk meetings --search "weekly"')
def meetings(search: Optional[str] = typer.Option(None, "--search", help="Words in the title"),
             start: Optional[str] = typer.Option(None, "--from", help="First day: 2027-01-04"),
             end: Optional[str] = typer.Option(None, "--to", help="Last day, included"),
             limit: int = LIMIT, cursor: Optional[str] = CURSOR, profile: Optional[str] = PROFILE):
    """Read the list of AI meeting notes (听记) you can open. Read-only."""
    _dws("minutes", "list", "all", query=search, start=_moment(start, DAY_START), end=_moment(end, DAY_END),
         limit=limit, cursor=cursor, profile=profile)


@dingtalk_app.command("meeting", epilog="Example: co dingtalk meeting TASK_UUID")
def meeting(uuid: str = typer.Argument(..., help="taskUuid from meetings"),
            transcript: bool = typer.Option(False, "--transcript", help="What was said, instead of the summary"),
            cursor: Optional[str] = typer.Option(None, "--cursor", help="Next page of a transcript"),
            profile: Optional[str] = PROFILE):
    """Read one meeting's AI summary, or one page of its transcript. Read-only."""
    if transcript:
        _dws("minutes", "get", "transcription", id=uuid, cursor=cursor, profile=profile)
    else:
        _dws("minutes", "get", "summary", id=uuid, profile=profile)

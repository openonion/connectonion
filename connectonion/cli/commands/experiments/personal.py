"""Chat bots and personal tools: LINE (#4101), QQ (#4102), Anki (#4105) and TickTick / 滴答清单 (#4091)."""

from datetime import datetime
from enum import Enum
from typing import Optional

import typer

from .api import ExperimentError, cache_name, emit, group, key, mutation, request, segment, text_file, with_cached_token

line_app = group(
    "line",
    "LINE: your Official Account's bot info, webhook, profiles, push and reply.",
    "save LINE_CHANNEL_ACCESS_TOKEN of a Messaging API channel (LINE Developers console) with co env set --secret; "
    "this is an Official Account, not your personal LINE",
    "bot",
)
qq_app = group(
    "qq",
    "QQ: your official bot as an inbox (listen, receive, reply), its guilds and channels.",
    "save QQ_BOT_APP_ID and QQ_BOT_SECRET of an official bot (q.qq.com) with co env set --secret; this cannot read "
    "or send from a personal QQ account",
    "check  |  co qq listen  |  co qq receive -t 60",
    "send previews until --yes; reply and consume send to the chat at once.",
)
anki_app = group(
    "anki",
    "Anki: decks, card search, statistics and new notes, on this computer.",
    "open Anki with the AnkiConnect add-on (code 2055492159); no login",
    "decks",
)
ticktick_app = group(
    "ticktick",
    "TickTick / 滴答清单: projects, tasks, what is due today, create and complete.",
    "save TICKTICK_TOKEN (Settings > Account > API Token) with co env set --secret; for a 滴答清单 account also "
    "co env set TICKTICK_HOST dida365.com",
    "projects",
)
MESSAGE_FILE = typer.Option(..., "--input-file", help="Message as a UTF-8 file, or - for stdin")


# -- LINE -----------------------------------------------------------------------

def line(path: str, **kwargs):
    return request("https://api.line.me/v2/bot/" + path, token=key("LINE_CHANNEL_ACCESS_TOKEN"), **kwargs)


@line_app.command("bot", epilog="Example: co line bot")
def line_bot():
    """Read the bot's name, ID and settings. Read-only."""
    emit(line("info"))


@line_app.command("webhook", epilog="Example: co line webhook")
def line_webhook():
    """Read the webhook address and whether it is on. Read-only."""
    emit(line("channel/webhook/endpoint"))


@line_app.command("profile", epilog="Example: co line profile <user-id>")
def line_profile(user: str = typer.Argument(..., help="User ID from a webhook event, starting with U; not a LINE ID")):
    """Read the profile of someone who added the account as a friend. Read-only."""
    emit(line(f"profile/{segment(user)}"))


@line_app.command("push", epilog="Example: co line push <user-id> --input-file message.txt --yes")
def line_push(
    to: str = typer.Argument(..., help="User, group or room ID from a webhook event"),
    input_file: str = MESSAGE_FILE,
    yes: bool = typer.Option(False, help="Send the message; otherwise preview"),
):
    """Sends a text message only with --yes. Counts toward the account's monthly message limit."""
    body = {"to": to, "messages": [{"type": "text", "text": text_file(input_file)}]}
    if mutation(yes, "Send LINE message", body):
        emit(line("message/push", method="POST", body=body))


@line_app.command("reply", epilog="Example: co line reply <reply-token> --input-file message.txt --yes")
def line_reply(
    reply_token: str = typer.Argument(..., help="replyToken from a webhook event; works once, for a short time"),
    input_file: str = MESSAGE_FILE,
    yes: bool = typer.Option(False, help="Send the reply; otherwise preview"),
):
    """Sends a text reply to one webhook event only with --yes."""
    body = {"replyToken": reply_token, "messages": [{"type": "text", "text": text_file(input_file)}]}
    if mutation(yes, "Reply on LINE", body):
        emit(line("message/reply", method="POST", body=body))


# -- QQ official bot --------------------------------------------------------------

class QQTarget(str, Enum):
    channel = "channel"
    group = "group"
    user = "user"


def qq(path: str, retry: bool = True, **kwargs):
    app = key("QQ_BOT_APP_ID")
    fetch = lambda: request("https://bots.qq.com/app/getAppAccessToken", method="POST", body={  # noqa: E731
        "appId": app, "clientSecret": key("QQ_BOT_SECRET")})
    return with_cached_token(cache_name("qq", app), fetch, lambda token: request(
        f"https://api.sgroup.qq.com/{path}", headers={"Authorization": f"QQBot {token}"}, **kwargs), retry=retry)


@qq_app.command("bot", epilog="Example: co qq bot")
def qq_bot():
    """Read the bot's own identity. Read-only."""
    emit(qq("users/@me"))


@qq_app.command("guilds", epilog="Example: co qq guilds")
def qq_guilds(
    after: Optional[str] = typer.Option(None, help="Last guild ID of the previous page"),
    limit: int = typer.Option(100, "--limit", "-n", min=1, max=100, help="Page size"),
):
    """Read the guilds (频道) the bot has joined. Read-only."""
    emit(qq("users/@me/guilds", params={"after": after, "limit": limit}))


@qq_app.command("channels", epilog="Example: co qq channels <guild-id>")
def qq_channels(guild: str = typer.Argument(..., help="Guild ID from guilds")):
    """Read a guild's channels (子频道). Read-only."""
    emit(qq(f"guilds/{segment(guild)}/channels"))


@qq_app.command("send", epilog="Example: co qq send channel <channel-id> --input-file message.txt --reply-to <msg-id> --yes")
def qq_send(
    kind: QQTarget = typer.Argument(..., help="Where: a guild channel, a QQ group, or one user"),
    target: str = typer.Argument(..., help="Channel ID, or a group or user openid: the part after the colon in co qq chats"),
    input_file: str = MESSAGE_FILE,
    reply_to: Optional[str] = typer.Option(None, help="ID of the message to answer; QQ may refuse a message that answers none"),
    yes: bool = typer.Option(False, help="Send the message; otherwise preview"),
):
    """Sends a text message as the bot only with --yes. QQ restricts messages that are not replies."""
    body = {"content": text_file(input_file)}
    if kind is not QQTarget.channel:
        body["msg_type"] = 0
    if reply_to:
        body["msg_id"] = reply_to
    path = {"channel": "channels", "group": "v2/groups", "user": "v2/users"}[kind.value]
    if mutation(yes, "Send QQ message", body, {kind.value: target}):
        emit(qq(f"{path}/{segment(target)}/messages", retry=False, method="POST", body=body))


# -- Anki ------------------------------------------------------------------------

def anki(action: str, **params):
    """One AnkiConnect action. It answers HTTP 200 with an error field when Anki refuses."""
    import httpx

    try:
        answer = request("http://127.0.0.1:8765", method="POST", body={"action": action, "version": 6, "params": params})
    except httpx.ConnectError:
        raise ExperimentError("Anki is not answering on this computer. Open Anki with the AnkiConnect add-on "
                              "(code 2055492159) installed. Next: co anki decks") from None
    if answer.get("error"):
        raise ExperimentError(f"Anki refused {action}: {answer['error']}. Next: co anki --help")
    return answer["result"]


@anki_app.command("decks", epilog="Example: co anki decks")
def anki_decks():
    """Read deck names and IDs. Read-only."""
    emit(anki("deckNamesAndIds"))


@anki_app.command("stats", epilog='Example: co anki stats "Japanese"')
def anki_stats(deck: str = typer.Argument(..., help="Deck name from decks")):
    """Read a deck's new, learning, due and total card counts. Read-only."""
    # AnkiConnect creates a deck it is asked about and does not have. Anki ignores case in names.
    if deck.casefold() not in {name.casefold() for name in anki("deckNames")}:
        raise ExperimentError(f"Anki has no deck named {deck!r}. Next: co anki decks")
    emit(anki("getDeckStats", decks=[deck]))


@anki_app.command("search", epilog='Example: co anki search "deck:Japanese is:due" -n 20')
def anki_search(
    query: str = typer.Argument(..., help="Anki search, as in its Browse window"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=500, help="Cards to return"),
    offset: int = typer.Option(0, min=0, help="Cards to skip, for the next page"),
):
    """Search cards; total counts every match, cards holds this page. Read-only."""
    found = anki("findCards", query=query)
    emit({"total": len(found), "cards": anki("cardsInfo", cards=found[offset:offset + limit])})


@anki_app.command("add", epilog='Example: co anki add "Japanese" "犬" "dog" --tag animals --yes')
def anki_add(
    deck: str = typer.Argument(..., help="Deck name from decks"),
    front: str = typer.Argument(..., help="Front of the card"),
    back: str = typer.Argument(..., help="Back of the card"),
    model: str = typer.Option("Basic", help="Note type with Front and Back fields; its name follows Anki's language"),
    tag: Optional[list[str]] = typer.Option(None, help="Tag to add; repeat for more"),
    yes: bool = typer.Option(False, help="Add the note; otherwise preview"),
):
    """Creates one note only with --yes. Anki refuses a duplicate front."""
    note = {"deckName": deck, "modelName": model, "fields": {"Front": front, "Back": back}, "tags": tag or []}
    if mutation(yes, "Add Anki note", note):
        emit({"note": anki("addNote", note=note)})


@anki_app.command("sync", epilog="Example: co anki sync --yes")
def anki_sync(yes: bool = typer.Option(False, help="Sync now; otherwise preview")):
    """Changes this computer's collection and AnkiWeb by syncing them, only with --yes."""
    if mutation(yes, "Sync Anki with AnkiWeb", {}):
        emit({"synced": anki("sync") is None})


# -- TickTick / 滴答清单 -------------------------------------------------------------

def ticktick(path: str, **kwargs):
    from ....environment import load_environment, setting

    load_environment()
    host = setting("TICKTICK_HOST") or "ticktick.com"
    if host not in ("ticktick.com", "dida365.com"):
        raise ExperimentError("TICKTICK_HOST must be ticktick.com or dida365.com.")
    return request(f"https://api.{host}/open/v1/{path}", token=key("TICKTICK_TOKEN"), **kwargs)


@ticktick_app.command("projects", epilog="Example: co ticktick projects")
def ticktick_projects():
    """Read your projects (lists). TickTick leaves the Inbox out. Read-only."""
    emit(ticktick("project"))


@ticktick_app.command("tasks", epilog="Example: co ticktick tasks <project-id>")
def ticktick_tasks(project: str = typer.Argument(..., help="Project ID from projects")):
    """Read a project's open tasks and columns. Read-only."""
    emit(ticktick(f"project/{segment(project)}/data"))


@ticktick_app.command("today", epilog="Example: co ticktick today")
def ticktick_today():
    """Read your open tasks for today and overdue ones, from every list; at most 200. Read-only."""
    end = datetime.now().astimezone().replace(hour=23, minute=59, second=59, microsecond=0)
    emit(ticktick("task/filter", method="POST", body={"status": [0], "endDate": f"{end:%Y-%m-%dT%H:%M:%S.000%z}"}))


@ticktick_app.command("create", epilog='Example: co ticktick create "Pay rent" --project <project-id> --due 2027-01-05T09:00:00+0000 --yes')
def ticktick_create(
    title: str = typer.Argument(..., help="Task title"),
    project: str = typer.Option(..., help="Project ID from projects; TickTick requires one"),
    due: Optional[str] = typer.Option(None, help="Due time with its UTC offset, such as 2027-01-05T09:00:00+0000"),
    yes: bool = typer.Option(False, help="Create the task; otherwise preview"),
):
    """Creates a task only with --yes."""
    body = {name: value for name, value in (("title", title), ("projectId", project), ("dueDate", due)) if value}
    if mutation(yes, "Create TickTick task", body):
        emit(ticktick("task", method="POST", body=body))


@ticktick_app.command("complete", epilog="Example: co ticktick complete <project-id> <task-id> --yes")
def ticktick_complete(
    project: str = typer.Argument(..., help="Project ID"),
    task: str = typer.Argument(..., help="Task ID from tasks"),
    yes: bool = typer.Option(False, help="Complete the task; otherwise preview"),
):
    """Changes a task to completed only with --yes."""
    if mutation(yes, "Complete TickTick task", {}, {"project": project, "task": task}):
        emit(ticktick(f"project/{segment(project)}/task/{segment(task)}/complete", method="POST"))

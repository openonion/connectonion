"""Instagram: your own chats, and profiles and posts, from the browser you signed in with.

LLM-Note:
  Dependencies: imports from [datetime, re, typer, .api (ExperimentError, emit, group, mutation, text_file), .instagram_web] | imported by [experiments/register.py] | tested by [tests/unit/test_instagram.py]
  Data flow: a command → one or two requests in instagram_web → short JSON with the fields an agent acts on, ids whole
  State/Effects: only `send --yes` changes anything; `login` opens a browser window | co never marks a chat as read
"""

import re
from datetime import datetime, timezone
from typing import Optional

import typer

from . import instagram_web as web
from .api import ExperimentError, emit, group, mutation, text_file

instagram_app = group(
    "instagram",
    "Instagram: your own chats, profiles and posts.",
    "co instagram login, then sign in yourself in the window it opens. Instagram's terms do not allow automated "
    "access without its permission and it can ban an account for it: use an account you can afford to lose",
    "inbox",
    output="Prints short JSON",
)

KINDS = {
    "SlideMessageText": "text", "SlideMessageImageContent": "photo", "SlideMessageMultiMediaContent": "photos",
    "SlideMessageVideosContent": "video", "SlideMessageAudiosContent": "voice",
    "SlideMessageAnimatedMediaContent": "gif", "SlideMessageRavenImageContent": "view-once",
    "SlideMessageRavenVideoContent": "view-once", "SlideMessageXMAContent": "share",
    "SlideMessageAdminText": "notice",
}


# -- answers into short records ----------------------------------------------

def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _when(milliseconds) -> str:
    """UTC time from Instagram's milliseconds, or '' when it sent none."""
    try:
        moment = datetime.fromtimestamp(int(milliseconds) / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _message(node: dict, people: dict, me: str) -> dict:
    content = _dict(node.get("content"))
    kind = KINDS.get(content.get("__typename") or "SlideMessageText", "other")
    if "Sticker" in (content.get("__typename") or ""):
        kind = "sticker"
    text = node.get("text_body") or content.get("text_body") or ""
    if kind == "share":
        shared = _dict(content.get("xma"))
        parts = [content.get("xma_text_body"), shared.get("title_text"), shared.get("target_url")]
        text = " ".join(dict.fromkeys(str(part) for part in parts if part))
    elif kind == "notice":
        text = "".join(str(part.get("plaintext") or "") for part in _list(content.get("text_fragments")))
    sender = str(node.get("sender_fbid") or "")
    person = people.get(sender, {})
    return {"id": node.get("message_id") or node.get("id"), "time": _when(node.get("timestamp_ms")),
            "from": person.get("username") or sender, "from_me": bool(me) and person.get("id") == me,
            "kind": kind, "text": text or node.get("igd_snippet") or ""}


def _people(thread: dict) -> dict:
    """Who a message's sender number belongs to; messages carry a second id, not the account's own."""
    return {str(user.get("interop_messaging_user_fbid")): {"id": str(user.get("id")), "username": user.get("username")}
            for user in [*_list(thread.get("users")), _dict(thread.get("viewer"))] if user}


def _messages(thread: dict, people: dict, me: str) -> tuple:
    """(messages oldest first, the cursor of older ones or None)."""
    page = _dict(thread.get("slide_messages"))
    nodes = [_dict(edge.get("node")) for edge in _list(page.get("edges"))]
    info = _dict(page.get("page_info"))
    return ([_message(node, people, me) for node in reversed(nodes) if node],
            info.get("end_cursor") if info.get("has_next_page") else None)


def _unread(thread: dict, me: str) -> Optional[bool]:
    """Whether something arrived after you last looked; None when Instagram does not say."""
    if thread.get("marked_as_unread"):
        return True
    mine = {number for number, person in _people(thread).items() if person["id"] == me}
    seen = [int(receipt.get("watermark_timestamp_ms") or 0) for receipt in _list(thread.get("slide_read_receipts"))
            if str(receipt.get("participant_fbid")) in mine]
    return max(seen) < int(thread.get("last_activity_timestamp_ms") or 0) if seen else None


def _chat(thread: dict, me: str) -> dict:
    people = [user.get("username") for user in _list(thread.get("users")) if str(user.get("id")) != me]
    messages, _ = _messages(thread, _people(thread), me)
    return {"id": str(thread.get("id")), "name": thread.get("thread_title") or ", ".join(filter(None, people)),
            "people": people, "unread": _unread(thread, me), "time": _when(thread.get("last_activity_timestamp_ms")),
            "last": messages[-1] if messages else None}


def _chats() -> list:
    """The chats on the first page of the inbox, newest first, pinned ones included once."""
    answer = web.inbox()
    mailbox = answer["data"].get("get_slide_mailbox_for_iris_subscription")
    if not isinstance(mailbox, dict):
        raise ExperimentError(f"Instagram's inbox answer has a new shape this command cannot read. Report it: {web.ISSUES}")
    wrapped = [edge.get("node") for edge in _list(_dict(mailbox.get("threads_by_folder")).get("edges"))]
    found = {}
    for item in [*wrapped, *_list(mailbox.get("pinned_threads_v2"))]:
        thread = _dict(_dict(item).get("as_ig_direct_thread"))
        if thread.get("id"):
            found.setdefault(str(thread["id"]), _chat(thread, answer["viewer"]))
    return sorted(found.values(), key=lambda chat: chat["time"], reverse=True)


def _find(name: str) -> str:
    """The id of the one chat this names: an id as it is, else an exact @username or chat name in the inbox."""
    if re.fullmatch(r"\d{10,}", name):
        return name
    wanted = name.removeprefix("@").casefold()
    if not wanted:
        raise ExperimentError("Name a chat. Next: co instagram inbox")

    def named(chat: dict) -> bool:
        # @name is a person: their own chat, never a group, whatever the group is called.
        own = [wanted] == [str(person).casefold() for person in chat["people"]]
        return own or (not name.startswith("@") and wanted == str(chat["name"]).casefold())

    matches = [chat for chat in _chats() if named(chat)]
    if len(matches) == 1:
        return matches[0]["id"]
    if matches:
        ids = ", ".join(f"{chat['id']} ({chat['name']})" for chat in matches)
        raise ExperimentError(f"{len(matches)} chats are named {name}: {ids}. Use the id.")
    raise ExperimentError(f"No recent chat is named {name}, and this command starts no new ones. Next: co instagram inbox")


# -- commands ----------------------------------------------------------------

@instagram_app.command("login", epilog="Example: co instagram login")
def login():
    """Opens Instagram in co browser, where you sign in yourself. The password stays between you and Instagram. Changes nothing."""
    web.open_page()
    try:
        web.viewer()
    except ExperimentError as error:
        if str(error) != web.SIGNED_OUT:
            raise
        emit({"signed_in": False, "next": "Sign in in the browser window, then run: co instagram check"})
        return
    emit({"signed_in": True, "next": "co instagram inbox"})


@instagram_app.command("check", epilog="Example: co instagram check")
def check():
    """Say which account co browser is signed in to. Read-only."""
    user_id = web.viewer()
    user = _dict(web.account(user_id)["data"].get("user"))
    emit({"signed_in": True, "username": user.get("username"), "id": user_id})


@instagram_app.command("inbox", epilog="Example: co instagram inbox -n 5")
def inbox(limit: int = typer.Option(20, "--limit", "-n", min=1, max=20, help="How many chats, newest first")):
    """List your most recent chats, with their ids and last message. Read-only: it asks for nothing to be marked as read."""
    emit(_chats()[:limit])


@instagram_app.command("read", epilog="Example: co instagram read <chat-id>  |  co instagram read @<username>")
def read(
    chat: str = typer.Argument(..., help="Chat id from co instagram inbox, a @username or a chat's exact name"),
    before: Optional[str] = typer.Option(None, help="Older messages: the 'older' value of the last read; needs a chat id"),
):
    """Print up to 20 messages of one chat, oldest first. Read-only: it does not ask for the chat to be marked as read."""
    if before and not re.fullmatch(r"\d{10,}", chat):
        raise typer.BadParameter("--before needs the chat id that the last read printed, not a name")
    chat_id = _find(chat)
    answer = web.chat(chat_id)
    thread = _dict(_dict(answer["data"].get("get_slide_thread_nullable")).get("as_ig_direct_thread"))
    if not thread:
        raise ExperimentError(f"Instagram showed no chat {chat_id}. Next: co instagram inbox")
    people, me = _people(thread), answer["viewer"]
    if before:
        page = _dict(web.older(chat_id, before)["data"].get("fetch__SlideThread"))
        thread = _dict(page.get("as_ig_direct_thread"))
    messages, cursor = _messages(thread, people, me)
    emit({"chat": chat_id, "messages": messages, "older": cursor})


@instagram_app.command("send", epilog='Example: co instagram send @<username> "On my way" --yes')
def send(
    chat: str = typer.Argument(..., help="Chat id from co instagram inbox, a @username or a chat's exact name"),
    text: Optional[str] = typer.Argument(None, help="The message"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Message as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Send the message; otherwise preview"),
):
    """Sends one text message to a chat you already have, only with --yes. Never retried."""
    if (text is None) == (input_file is None):
        raise typer.BadParameter("give the message as text or with --input-file, not both")
    body = text if text is not None else text_file(input_file)
    if not body.strip():
        raise typer.BadParameter("the message is empty")
    if not mutation(yes, "Send Instagram message", {"text": body}, target={"chat": chat}):
        return
    chat_id = _find(chat)
    sent = _dict(web.send(chat_id, body)["data"].get("xig_direct_text_send_with_slide_messaging_response"))
    message_id = sent.get("message_id") or sent.get("id")
    if not message_id:
        raise ExperimentError("Instagram gave no message id, so it may or may not have been sent. Look before "
                              f"sending again. Next: co instagram read {chat_id}")
    emit({"sent": message_id, "chat": chat_id, "time": _when(sent.get("timestamp_ms"))})


@instagram_app.command("profile", epilog="Example: co instagram profile <username>")
def profile(username: str = typer.Argument(..., help="Username, with or without @")):
    """Print one account's name, bio and counts. Read-only."""
    user = _dict(web.profile(username.removeprefix("@"))["data"].get("user"))
    if not user:
        raise ExperimentError(f"Instagram has no account {username} that you can see.")
    counted = lambda name: _dict(user.get(name)).get("count")  # noqa: E731
    emit({"username": user.get("username"), "id": user.get("id"), "name": user.get("full_name"),
          "bio": user.get("biography"), "link": user.get("external_url"), "followers": counted("edge_followed_by"),
          "following": counted("edge_follow"), "posts": counted("edge_owner_to_timeline_media"),
          "private": user.get("is_private"), "verified": user.get("is_verified")})


@instagram_app.command("posts", epilog="Example: co instagram posts <username> -n 6")
def posts(
    username: str = typer.Argument(..., help="Username, with or without @"),
    limit: int = typer.Option(12, "--limit", "-n", min=1, max=12, help="How many posts, newest first"),
    after: Optional[str] = typer.Option(None, help="Older posts: the 'older' value of the last page"),
):
    """List an account's posts with caption, link and counts. Read-only."""
    data = web.posts(username.removeprefix("@"), limit, after)["data"]
    page = _dict(data.get("xdt_api__v1__feed__user_timeline_graphql_connection"))
    info = _dict(page.get("page_info"))
    items = []
    for edge in _list(page.get("edges"))[:limit]:
        post = _dict(edge.get("node"))
        items.append({"url": f"{web.HOME}p/{post.get('code')}/", "id": post.get("pk") or post.get("id"),
                      "time": _when((post.get("taken_at") or 0) * 1000) if post.get("taken_at") else "",
                      "caption": _dict(post.get("caption")).get("text") or "",
                      "likes": post.get("like_count"), "comments": post.get("comment_count")})
    emit({"posts": items, "older": info.get("end_cursor") if info.get("has_next_page") else None})

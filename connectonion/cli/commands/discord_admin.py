"""Discord bot commands. Personal inbox sessions never authorize administration."""

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional
from urllib.parse import quote

import typer

from ..typer_groups import _OneSuggestion
from .discord_rest import display, fail, read, request, write


def _id(value):
    if value is not None and (not re.fullmatch(r"[1-9][0-9]{0,19}", value) or int(value) >= 2**64):
        raise typer.BadParameter("Use a numeric Discord ID.")
    return value


def _name(value):
    if value is not None and (not value.strip() or len(value) > 100):
        raise typer.BadParameter("Use a nonblank name up to 100 characters.")
    return value


def _reason(value):
    if value and len(quote(value, safe="")) > 512:
        raise typer.BadParameter("Use a shorter audit reason (512 URL-encoded characters maximum).")
    return value


Server = Annotated[str, typer.Argument(callback=_id, help="Server ID from co discord server list.")]
Channel = Annotated[str, typer.Argument(callback=_id, help="Channel ID from co discord channel list.")]
Member = Annotated[str, typer.Argument(callback=_id, help="User ID from co discord member list or bans.")]
Role = Annotated[str, typer.Argument(callback=_id, help="Role ID from co discord role list.")]
Message = Annotated[str, typer.Argument(callback=_id, help="Message ID from channel history or the inbox.")]
Name = Annotated[str, typer.Argument(callback=_name, help="New display name.")]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Apply as the bot. Omit for an offline preview.")]
Json = Annotated[bool, typer.Option("--json", help="Emit one JSON result on stdout.")]
Reason = Annotated[Optional[str], typer.Option("--reason", callback=_reason, help="Discord audit log reason.")]
Before = Annotated[Optional[str], typer.Option("--before", callback=_id, help="Get entries before this ID.")]
After = Annotated[Optional[str], typer.Option("--after", callback=_id, help="Get entries after this ID.")]
Limit = Annotated[int, typer.Option("--limit", min=1, help="Page size.", max=100)]
Page = Annotated[int, typer.Option("--limit", min=1, help="Page size.", max=1000)]
Parent = Annotated[Optional[str], typer.Option("--parent", callback=_id, help="Category ID.")]
Rename = Annotated[Optional[str], typer.Option("--name", callback=_name, help="New name.")]
InChannel = Annotated[Optional[str], typer.Option("--channel", callback=_id, help="Channel ID. Omit to use the local log.")]


def _group(help_text, example):
    return typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help=help_text,
                       epilog=f"Example:  co discord {example}")


server = _group("Manage servers as your bot. Read-only until a change has --yes. Start with list.", "server list")
channel = _group("Browse channels and history as your bot. Changes require --yes.", "channel list 123")
role = _group("Manage roles as your bot. Changes require --yes and Manage Roles.", "role list 123")
member = _group("Manage members as your bot. Changes require --yes and the appropriate permission.", "member list 123")
invite = _group("Manage server invites as your bot. Changes require --yes.", "invite list 123")


def _first(rows, command, fallback):
    return f"{command} {rows[0]['id']}" if rows else fallback


@server.command("list", epilog="Example:  co discord server list  |  co discord server list --after 123 --json")
def servers(limit: Annotated[int, typer.Option(min=1, help="Page size.", max=200)] = 100, after: After = None, as_json: Json = False):
    """List one page of servers the bot has joined. Read-only. Use the last ID with --after."""
    read("/users/@me/guilds", "Servers", lambda rows: _first(rows, "co discord channel list", "co discord bot"),
         as_json, limit=limit, after=after)


@server.command("show", epilog="Example:  co discord server show 123")
def server_show(server: Server, as_json: Json = False):
    """Show server settings and approximate counts. Read-only. Use --json for nested details."""
    read(f"/guilds/{server}", "Server", f"co discord channel list {server}", as_json, with_counts="true")


@server.command("rename", epilog='Example:  co discord server rename 123 "Workshop"')
def rename(server: Server, name: Name, yes: Yes = False, reason: Reason = None, as_json: Json = False):
    """Changes the server name with --yes. Requires Manage Server."""
    if len(name) < 2:
        raise typer.BadParameter("Server names need at least two characters.")
    write("PATCH", f"/guilds/{server}", f"co discord server show {server}", yes, as_json, {"name": name}, reason)


@server.command("audit", epilog="Example:  co discord server audit 123 --limit 10")
def audit(server: Server, limit: Limit = 25, before: Before = None, as_json: Json = False):
    """Read-only audit log. Requires View Audit Log. Page with the last entry ID."""
    read(f"/guilds/{server}/audit-logs", "Audit entries", f"co discord server show {server}",
         as_json, key="audit_log_entries", limit=limit, before=before)


@server.command("threads", epilog="Example:  co discord server threads 123")
def threads(server: Server, as_json: Json = False):
    """List active threads visible to the bot. Read-only. A thread ID works as a channel ID."""
    read(f"/guilds/{server}/threads/active", "Active threads",
         lambda rows: _first(rows, "co discord channel history", f"co discord channel list {server}"),
         as_json, key="threads")


@server.command("events", epilog="Example:  co discord server events 123")
def events(server: Server, as_json: Json = False):
    """List scheduled events. Read-only."""
    read(f"/guilds/{server}/scheduled-events", "Events", f"co discord server show {server}", as_json)


@server.command("emojis", epilog="Example:  co discord server emojis 123")
def emojis(server: Server, as_json: Json = False):
    """List custom emoji names and IDs for reactions. Read-only."""
    read(f"/guilds/{server}/emojis", "Emojis", "co discord react --help", as_json)


@channel.command("list", epilog="Example:  co discord channel list 123")
def channels(server: Server, as_json: Json = False):
    """List channels and categories. Read-only. Use server threads for active threads."""
    read(f"/guilds/{server}/channels", "Channels",
         lambda rows: _first(rows, "co discord channel show", f"co discord channel create {server} notes"), as_json)


@channel.command("show", epilog="Example:  co discord channel show 234")
def channel_show(channel: Channel, as_json: Json = False):
    """Show channel settings. Read-only. Use --json for permission overrides."""
    data = request("GET", f"/channels/{channel}")
    tip = _history(channel)
    if data.get("type") in (4, 15, 16) and data.get("guild_id"):
        action = "channel list" if data["type"] == 4 else "server threads"
        tip = f"co discord {action} {data['guild_id']}"
    display(data, as_json, tip)


@channel.command("create", epilog="Example:  co discord channel create 123 notes --kind text --parent 456")
def create_channel(server: Server, name: Name, kind: str = typer.Option("text", help="text, voice, category, announcement or forum"),
                   parent: Parent = None, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Creates a channel with --yes. Requires Manage Channels. Check category permissions first."""
    types = {"text": 0, "voice": 2, "category": 4, "announcement": 5, "forum": 15}
    if kind not in types or (kind == "category" and parent):
        raise typer.BadParameter("Choose a valid kind. Categories cannot have parents.")
    body = {"name": name, "type": types[kind]}
    if parent:
        body["parent_id"] = parent
    write("POST", f"/guilds/{server}/channels", f"co discord channel list {server}", yes, as_json, body, reason)


@channel.command("edit", epilog='Example:  co discord channel edit 234 --topic "Release notes" --slowmode 10')
def edit_channel(channel: Channel, name: Rename = None, topic: Optional[str] = typer.Option(None, help="New channel topic."),
                 slowmode: Optional[int] = typer.Option(None, min=0, max=21600, help="Seconds, 0 disables."),
                 parent: Parent = None, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes only the supplied settings with --yes. An empty topic clears it."""
    fields = dict(name=name, topic=topic, rate_limit_per_user=slowmode, parent_id=parent)
    body = {k: v for k, v in fields.items() if v is not None}
    if not body:
        raise typer.BadParameter("Supply --name, --topic, --slowmode or --parent.")
    write("PATCH", f"/channels/{channel}", f"co discord channel show {channel}", yes, as_json, body, reason)


@channel.command("delete", epilog="Example:  co discord channel delete 234")
def delete_channel(channel: Channel, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Deletes a channel and its history permanently with --yes. Check channel show first."""
    write("DELETE", f"/channels/{channel}", "co discord server list", yes, as_json, reason=reason)


def _history(channel):
    return f"co discord channel history {channel}"


@channel.command("history", epilog="Example:  co discord channel history 234 --limit 10")
def history(channel: Channel, before: Before = None, limit: Limit = 25, as_json: Json = False):
    """Read-only live messages, newest first. Page with the oldest ID. Empty text may mean missing Message Content intent."""
    read(f"/channels/{channel}/messages", "Messages", f"co discord channel pins {channel}",
         as_json, limit=limit, before=before)


@channel.command("pins", epilog="Example:  co discord channel pins 234")
def pins(channel: Channel, limit: Annotated[int, typer.Option(min=1, help="Page size.", max=50)] = 25,
         before: Optional[str] = typer.Option(None, help="ISO pinned_at timestamp from --json."), as_json: Json = False):
    """List pinned messages. Read-only. Use --json for timestamps and has_more."""
    read(f"/channels/{channel}/messages/pins", "Pins", _history(channel), as_json, key="items",
         limit=limit, before=before)


@channel.command("pin", epilog="Example:  co discord channel pin 234 345")
def pin(channel: Channel, message: Message, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes the channel pins with --yes. Requires Pin Messages."""
    write("PUT", f"/channels/{channel}/messages/pins/{message}", f"co discord channel pins {channel}",
          yes, as_json, reason=reason)


@channel.command("unpin", epilog="Example:  co discord channel unpin 234 345")
def unpin(channel: Channel, message: Message, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Removes a pin with --yes. Keeps the message."""
    write("DELETE", f"/channels/{channel}/messages/pins/{message}", f"co discord channel pins {channel}",
          yes, as_json, reason=reason)


def _text(text):
    if not text.strip() or len(text) > 2000:
        raise typer.BadParameter("Use 1 to 2000 characters of nonblank text.")
    return {"content": text, "allowed_mentions": {"parse": [], "replied_user": False}}


@channel.command("send", epilog='Example:  co discord channel send 234 "Welcome"')
def send(channel: Channel, text: Annotated[str, typer.Argument(help="Message text, up to 2000 characters.")],
          yes: Yes = False, as_json: Json = False):
    """Sends text as the bot with --yes, even with a linked inbox. Suppresses mentions."""
    write("POST", f"/channels/{channel}/messages", _history(channel), yes, as_json, _text(text))


def _roles(server):
    return f"co discord role list {server}"


@role.command("list", epilog="Example:  co discord role list 123")
def roles(server: Server, as_json: Json = False):
    """List roles, IDs and permission bitfields. Read-only. Use --json for position and managed flags."""
    read(f"/guilds/{server}/roles", "Roles", f"co discord member list {server}", as_json)


def _role_body(name, permissions):
    body = {}
    if name is not None:
        body["name"] = name
    if permissions is not None:
        if not re.fullmatch("[0-9]{1,20}", permissions) or int(permissions) >= 2**64:
            raise typer.BadParameter("Permissions must be an unsigned decimal bitfield.")
        body["permissions"] = permissions
    if not body:
        raise typer.BadParameter("Supply --name or --permissions.")
    return body


@role.command("create", epilog="Example:  co discord role create 123 Helpers")
def create_role(server: Server, name: Name, permissions: str = typer.Option("0", help="Decimal permission bitfield."),
                reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Creates a role with --yes. By default it grants no extra permissions."""
    write("POST", f"/guilds/{server}/roles", _roles(server), yes, as_json, _role_body(name, permissions), reason)


@role.command("edit", epilog="Example:  co discord role edit 123 456 --name Moderators")
def edit_role(server: Server, role: Role, name: Rename = None, permissions: Optional[str] = typer.Option(None, help="Full decimal permission bitfield."),
              reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes a role with --yes. Supplying --permissions replaces the entire decimal bitfield."""
    write("PATCH", f"/guilds/{server}/roles/{role}", _roles(server), yes, as_json, _role_body(name, permissions), reason)


@role.command("delete", epilog="Example:  co discord role delete 123 456")
def delete_role(server: Server, role: Role, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Deletes a role for every member with --yes. Requires a higher bot role."""
    write("DELETE", f"/guilds/{server}/roles/{role}", _roles(server), yes, as_json, reason=reason)


def _member(server, member):
    return f"co discord member show {server} {member}"


@member.command("list", epilog="Example:  co discord member list 123 --limit 50")
def members(server: Server, after: After = None, limit: Page = 100, as_json: Json = False):
    """List one page of members. Read-only. Requires Server Members Intent. Page with the last user ID."""
    read(f"/guilds/{server}/members", "Members", _roles(server), as_json, after=after, limit=limit)


@member.command("show", epilog="Example:  co discord member show 123 345")
def show_member(server: Server, member: Member, as_json: Json = False):
    """Read-only member details, including roles and timeout."""
    read(f"/guilds/{server}/members/{member}", "Member", _roles(server), as_json)


@member.command("grant", epilog="Example:  co discord member grant 123 345 456")
def grant(server: Server, member: Member, role: Role, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes one member's roles by adding one role with --yes. Check role list and bot hierarchy."""
    write("PUT", f"/guilds/{server}/members/{member}/roles/{role}", _member(server, member),
          yes, as_json, reason=reason)


@member.command("revoke", epilog="Example:  co discord member revoke 123 345 456")
def revoke(server: Server, member: Member, role: Role, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Removes one role from a member with --yes. Other roles stay unchanged."""
    write("DELETE", f"/guilds/{server}/members/{member}/roles/{role}", _member(server, member),
          yes, as_json, reason=reason)


@member.command("nick", epilog="Example:  co discord member nick 123 345 Alex")
def nick(server: Server, member: Member, nickname: Annotated[str, typer.Argument(help="New nickname, empty to clear.")],
         reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes a server nickname with --yes. Use an empty string to reset it."""
    if len(nickname) > 32:
        raise typer.BadParameter("Use a nickname up to 32 characters.")
    write("PATCH", f"/guilds/{server}/members/{member}", _member(server, member),
          yes, as_json, {"nick": nickname or None}, reason)


@member.command("timeout", epilog="Example:  co discord member timeout 123 345 10")
def timeout(server: Server, member: Member, minutes: Annotated[int, typer.Argument(min=0, max=40320, help="Duration, 0 to clear.")],
            reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes a communication timeout with --yes. Use 0 to clear it, up to 28 days to set it."""
    end = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    write("PATCH", f"/guilds/{server}/members/{member}", _member(server, member), yes, as_json,
          {"communication_disabled_until": end.isoformat() if minutes else None}, reason)


@member.command("kick", epilog="Example:  co discord member kick 123 345")
def kick(server: Server, member: Member, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Removes a member with --yes. They can rejoin with an invite."""
    write("DELETE", f"/guilds/{server}/members/{member}", f"co discord server audit {server}",
          yes, as_json, reason=reason)


@member.command("ban", epilog="Example:  co discord member ban 123 345")
def ban(server: Server, member: Member, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Removes a user and prevents rejoining with --yes. Preserves their messages."""
    write("PUT", f"/guilds/{server}/bans/{member}", f"co discord member bans {server}",
          yes, as_json, {"delete_message_seconds": 0}, reason)


@member.command("bans", epilog="Example:  co discord member bans 123")
def bans(server: Server, after: After = None, limit: Page = 100, as_json: Json = False):
    """List bans and reasons. Read-only. Page with the last user ID."""
    read(f"/guilds/{server}/bans", "Bans", f"co discord server audit {server}", as_json, after=after, limit=limit)


@member.command("unban", epilog="Example:  co discord member unban 123 345")
def unban(server: Server, member: Member, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Removes a ban with --yes. The user still needs an invite to rejoin."""
    write("DELETE", f"/guilds/{server}/bans/{member}", f"co discord member bans {server}",
          yes, as_json, reason=reason)


@invite.command("list", epilog="Example:  co discord invite list 123")
def invites(server: Server, as_json: Json = False):
    """List active server invite codes. Read-only. Keep this output private."""
    read(f"/guilds/{server}/invites", "Invites", f"co discord channel list {server}", as_json)


@invite.command("create", epilog="Example:  co discord invite create 234 --uses 1 --hours 24")
def create_invite(channel: Channel, uses: int = typer.Option(1, min=1, max=100, help="Maximum invite uses."),
                  hours: int = typer.Option(24, min=1, max=168, help="Hours until expiry."), reason: Reason = None,
                  yes: Yes = False, as_json: Json = False):
    """Creates an expiring invite with --yes. Prints the private code without sending it."""
    write("POST", f"/channels/{channel}/invites", "co discord invite revoke --help", yes, as_json,
          {"unique": True, "max_age": hours * 3600, "max_uses": uses}, reason)


@invite.command("revoke", epilog="Example:  co discord invite revoke abc123")
def revoke_invite(code: Annotated[str, typer.Argument(help="Private invite code.")],
                  reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Deletes one invite with --yes. Use the code from invite list."""
    if not re.fullmatch("[a-zA-Z0-9_-]+", code):
        raise typer.BadParameter("Use the invite code alone.")
    write("DELETE", f"/invites/{code}", "co discord server list", yes, as_json, reason=reason)


def _channel(message, channel):
    if channel:
        return channel
    from ...inbox.store import Inbox

    box = Inbox("discord")
    sent = box.lookup_sent(message)
    received = None if sent else box.lookup(message)
    if not sent and not received:
        fail("Message missing from the local log. Supply --channel with the channel ID.",
             "co discord channel history --help", 2)
    return _id(sent["chat"] if sent else received.chat)


def edit(message: Message, text: Annotated[Optional[str], typer.Argument(help="New text, defaults to stdin.")] = None,
         channel: InChannel = None, yes: Yes = False, as_json: Json = False,
         plain: bool = typer.Option(False, help="Compatibility flag. Discord always receives the literal text.")):
    """Changes a bot message with --yes. Suppresses mentions. Use --channel for messages outside the inbox."""
    from .listen_commands import _text_from
    chat = _channel(message, channel)
    text = _text_from(text)
    write("PATCH", f"/channels/{chat}/messages/{message}", _history(chat), yes, as_json, _text(text))


def delete(message: Message, channel: InChannel = None, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Deletes a message permanently as the bot with --yes. Others' messages require Manage Messages."""
    chat = _channel(message, channel)
    write("DELETE", f"/channels/{chat}/messages/{message}", _history(chat), yes, as_json, reason=reason)


def react(message: Message, emoji: Annotated[str, typer.Argument(help="Emoji or name:id.")], channel: InChannel = None,
          remove: bool = typer.Option(False, help="Remove this reaction."),
          yes: Yes = False, as_json: Json = False):
    """Changes the bot's reaction with --yes. Use a Unicode emoji or name:id. --remove takes it back."""
    if not emoji.strip() or emoji in (".", "..") or "/" in emoji or len(emoji) > 100:
        raise typer.BadParameter("Use an emoji or name:id.")
    chat = _channel(message, channel)
    path = f"/channels/{chat}/messages/{message}/reactions/{quote(emoji, safe='')}/@me"
    write("DELETE" if remove else "PUT", path, _history(chat), yes, as_json)


def _identity(token=None):
    user = request("GET", "/users/@me", token=token)
    if not isinstance(user, dict) or not user.get("bot") or not user.get("id"):
        fail("Discord did not return a bot identity.", "co discord setup")
    url = f"https://discord.com/oauth2/authorize?client_id={user['id']}&scope=bot&permissions=0"
    return {"id": user["id"], "username": user.get("username"), "install": url}


def bot(as_json: Json = False):
    """Verify the bot and print its installation link. Read-only. Run co discord setup first.
    Grant only needed permissions in Server Settings. No listener needed."""
    display(_identity(), as_json, "co discord server list")


def setup(yes: Yes = False, as_json: Json = False,
          from_env: bool = typer.Option(False, "--from-env", help="Use the shell DISCORD_BOT_TOKEN."),
          token_stdin: bool = typer.Option(False, "--token-stdin", help="Read a bot token from standard input.")):
    """Set up a bot from https://discord.com/developers/applications (Bot page).
    Writes DISCORD_BOT_TOKEN to the selected env file with --yes, replacing any previous bot
    after verification. Defaults to a hidden prompt. Open the printed install link and grant permissions."""
    from ...environment import selected_env_file, process_environment, EnvironmentError
    from ...env_file import upsert_env
    if from_env and token_stdin:
        raise typer.BadParameter("Choose only one token source.")
    path = selected_env_file()
    if not yes:
        display({"preview": True, "action": "Verify and save DISCORD_BOT_TOKEN", "file": str(path),
                 "portal": "https://discord.com/developers/applications"}, as_json, "co discord setup --yes")
        return
    shell = process_environment()
    if "DISCORD_BOT_TOKEN" in shell and not from_env:
        fail("Your shell overrides the bot token. Unset DISCORD_BOT_TOKEN before saving.", "co discord setup", 2)
    if from_env:
        token = shell.get("DISCORD_BOT_TOKEN", "").strip()
        if not token:
            fail("Set DISCORD_BOT_TOKEN in the shell.", "co discord setup --help", 3)
    elif token_stdin:
        import sys
        token = _prompt_token() if sys.stdin.isatty() else sys.stdin.readline().strip()
    else:
        token = _prompt_token()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", token):
        fail("Supply only the bot token from the Bot page.", "co discord setup", 2)
    identity = _identity(token)
    try:
        upsert_env(path, {"DISCORD_BOT_TOKEN": token})
    except (OSError, EnvironmentError):
        fail(f"Could not update {path}. Check file permissions and syntax.", "co env", 1)
    display({**identity, "saved": str(path)}, as_json, "co discord server list")


def _prompt_token():
    import getpass
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            token = getpass.getpass("Discord bot token (hidden): ").strip()
        except (getpass.GetPassWarning, EOFError):
            fail("A terminal with hidden input is required.", "co discord setup --help", 2)
    return token


def register(app):
    from . import discord_channels, discord_moderation, discord_export, discord_health
    discord_channels.register(channel)
    discord_moderation.register(app, channel)
    discord_export.register(app)
    discord_health.register(app)
    app.command("setup", epilog="Example:  co discord setup  |  co discord setup --yes")(setup)
    app.command("bot", epilog="Example:  co discord bot")(bot)
    for name, group in (("server", server), ("channel", channel), ("role", role), ("member", member), ("invite", invite)):
        app.add_typer(group, name=name)
    app.command("edit", epilog='Example:  co discord edit 345 "Correction" --channel 234')(edit)
    app.command("delete", epilog="Example:  co discord delete 345 --channel 234")(delete)
    app.command("react", epilog='Example:  co discord react 345 "👍" --channel 234')(react)

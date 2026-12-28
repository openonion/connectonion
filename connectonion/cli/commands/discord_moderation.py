"""Discord AutoMod rules and filtered deletion of recent messages."""

from datetime import datetime, timedelta, timezone
from typing import Optional

import typer

from .discord_admin import Channel, Json, Limit, Name, Reason, Server, Yes, _group, _id
from .discord_rest import display, read, request, write

automod = _group("Review or manage AutoMod rules. Requires Manage Server.", "automod list 123")


@automod.command("list", epilog="Example:  co discord automod list 123")
def rules(server: Server, as_json: Json = False):
    """Read-only list of rules. Use --json for trigger details."""
    read(f"/guilds/{server}/auto-moderation/rules", "Rules", "co discord automod create --help", as_json)


@automod.command("create", epilog="Example:  co discord automod create 123 Flood --preset mention-spam --mention-limit 5")
def create(server: Server, name: Name, preset: str = typer.Option(..., help="mention-spam, spam or keywords"),
           keywords: Optional[str] = typer.Option(None, help="Comma-separated keyword filters."),
           mention_limit: Optional[int] = typer.Option(None, min=1, max=50, help="Unique mentions allowed. Default 5."),
           alert_channel: Optional[str] = typer.Option(None, callback=_id, help="Also send alerts to this channel ID."),
           reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Creates an enabled rule with --yes to block matching messages."""
    triggers = {"mention-spam": 5, "spam": 3, "keywords": 1}
    if preset not in triggers or (mention_limit and preset != "mention-spam"):
        raise typer.BadParameter("Choose mention-spam, spam or keywords. Only mention-spam takes --mention-limit.")
    if (keywords is not None) != (preset == "keywords"):
        raise typer.BadParameter("Use --keywords only and always with the keywords preset.")
    body = {"name": name, "event_type": 1, "trigger_type": triggers[preset], "enabled": True, "actions": [{"type": 1}]}
    if keywords is not None:
        words = [k.strip() for k in keywords.split(",")]
        if len(words) > 1000 or any(not w or len(w) > 60 for w in words):
            raise typer.BadParameter("Supply 1–1000 nonempty keywords up to 60 characters each.")
        body["trigger_metadata"] = {"keyword_filter": words}
    if preset == "mention-spam":
        body["trigger_metadata"] = {"mention_total_limit": mention_limit or 5}
    if alert_channel:
        body["actions"].append({"type": 2, "metadata": {"channel_id": alert_channel}})
    write("POST", f"/guilds/{server}/auto-moderation/rules", f"co discord automod list {server}",
          yes, as_json, body, reason)


@automod.command("delete", epilog="Example:  co discord automod delete 123 456")
def delete(server: Server, rule: str = typer.Argument(..., callback=_id, help="Rule ID."),
           reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Deletes a rule with --yes."""
    write("DELETE", f"/guilds/{server}/auto-moderation/rules/{rule}", f"co discord automod list {server}",
          yes, as_json, reason=reason)


def timestamp(message):
    if message.get("timestamp"):
        return datetime.fromisoformat(message["timestamp"].replace("Z", "+00:00"))
    return datetime.fromtimestamp(((int(message["id"]) >> 22) + 1420070400000) / 1000, timezone.utc)


def purge(channel: Channel, limit: Limit = 25,
          user: Optional[str] = typer.Option(None, callback=_id, help="Only this author ID."),
          contains: Optional[str] = typer.Option(None, help="Literal case-sensitive content filter."),
          reason: Reason = None, yes: bool = typer.Option(False, "--yes", "-y", help="Delete the matching messages."),
          as_json: Json = False):
    """Read recent candidates even in preview. Deletes matches permanently only with --yes and only if under 14 days old."""
    if contains is not None and not contains.strip():
        raise typer.BadParameter("Use nonblank text for --contains.")
    path = f"/channels/{channel}/messages"
    messages = request("GET", path, params={"limit": limit})
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    rows = [{"id": _id(m["id"]), "name": m["author"].get("username"), "author_id": m["author"]["id"]}
            for m in messages if (not user or m["author"]["id"] == user)
            and (not contains or contains in m.get("content", "")) and timestamp(m) > cutoff]
    ids = [row["id"] for row in rows]
    if yes and len(ids) > 1:
        request("POST", path + "/bulk-delete", body={"messages": ids}, reason=reason)
    elif yes and ids:
        request("DELETE", path + "/" + ids[0], reason=reason)
    display({"preview": not yes, "channel": channel, "candidates": rows, "deleted": len(ids) if yes else 0},
            as_json, f"co discord channel history {channel}", key="candidates",
            title="Deleted messages" if yes else "Preview candidates (add --yes to delete)")


def register(app, channel):
    app.add_typer(automod, name="automod")
    channel.command("purge", epilog="Example:  co discord channel purge 234 --user 345 --limit 50")(purge)

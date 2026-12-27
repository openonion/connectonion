"""Bot-only permission overwrites and non-destructive channel archival."""

from typing import Annotated, Optional

import typer

from .discord_admin import Channel, Json, Reason, Yes, _id, _name
from .discord_flags import FLAGS, permission_names, permissions
from .discord_rest import display, fail, request, write

Target = Annotated[str, typer.Argument(callback=_id, help="Role or member ID.")]
RoleOption = Annotated[Optional[str], typer.Option("--role", callback=_id, help="Role ID. Defaults to @everyone.")]
LOCK = permissions("SEND_MESSAGES,SEND_MESSAGES_IN_THREADS,ADD_REACTIONS")


def _tip(channel):
    return f"co discord channel permissions {channel}"


def show(channel: Channel, as_json: Json = False):
    """Read-only list of channel overwrites. Names are best effort. Requires channel access."""
    data = request("GET", f"/channels/{channel}")
    guild = data.get("guild_id")
    if not guild:
        raise typer.BadParameter("Choose a server channel.")
    rows = data.get("permission_overwrites", [])
    roles = {guild: "@everyone"}
    if any(r["type"] == 0 and r["id"] != guild for r in rows):
        values = request("GET", f"/guilds/{guild}/roles", optional=(403,))
        roles.update({r["id"]: r["name"] for r in values or []})
    for row in rows:
        target = row["id"]
        if row["type"] == 1:
            member = request("GET", f"/guilds/{guild}/members/{target}", optional=(403, 404)) or {}
            row["name"] = member.get("nick") or member.get("user", {}).get("username")
        else:
            row["name"] = roles.get(target)
        row["allow_names"] = permission_names(row["allow"])
        row["deny_names"] = permission_names(row["deny"])
    display(rows, as_json, f"co discord channel show {channel}", title="Permission overwrites")


def overwrite(channel: Channel, target: Target, kind: str = typer.Option(..., "--type", help="role or member"),
              allow: str = typer.Option("0", help="Comma-separated flags or decimal bits."),
              deny: str = typer.Option("0", help="Comma-separated flags or decimal bits."),
              reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Writes a complete replacement for one overwrite with --yes. Omitted fields become zero."""
    allowed, denied = permissions(allow), permissions(deny)
    if kind not in ("role", "member") or allowed & denied:
        raise typer.BadParameter("Choose role or member and disjoint allow and deny flags.")
    body = {"type": int(kind == "member"), "allow": str(allowed), "deny": str(denied)}
    write("PUT", f"/channels/{channel}/permissions/{target}", _tip(channel), yes, as_json, body, reason)


def remove(channel: Channel, target: Target, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Removes one entire permission overwrite with --yes."""
    write("DELETE", f"/channels/{channel}/permissions/{target}", _tip(channel), yes, as_json, reason=reason)


def _change(data, role, mask, clear=False):
    current = next((r for r in data.get("permission_overwrites", [])
                    if r["id"] == role and r["type"] == 0), {})
    allow, deny = int(current.get("allow", 0)), int(current.get("deny", 0))
    return {"type": 0, "allow": str(allow if clear else allow & ~mask),
            "deny": str(deny & ~mask if clear else deny | mask)}


def _restrict(channel, role, mask, clear, reason, yes, as_json):
    if not yes:
        display({"preview": True, "channel": channel, "role": role or "@everyone",
                 "clear deny" if clear else "deny": ", ".join(permission_names(mask)),
                 "reason": reason}, as_json, _tip(channel))
        return
    data = request("GET", f"/channels/{channel}")
    if not data.get("guild_id") or data.get("type") in (10, 11, 12):
        raise typer.BadParameter("Choose a server channel. Threads inherit parent permissions.")
    role = role or data["guild_id"]
    body = _change(data, role, mask, clear)
    write("PUT", f"/channels/{channel}/permissions/{role}", _tip(channel), yes, as_json, body, reason)


def lock(channel: Channel, role: RoleOption = None, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes role permissions with --yes to deny messages, thread messages and new reactions."""
    _restrict(channel, role, LOCK, False, reason, yes, as_json)


def unlock(channel: Channel, role: RoleOption = None, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes permissions with --yes to clear the three lock denies. Does not restore previous grants."""
    _restrict(channel, role, LOCK, True, reason, yes, as_json)


def private(channel: Channel, reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes permissions with --yes to deny VIEW_CHANNEL for @everyone. Explicit grants may still allow access."""
    _restrict(channel, None, FLAGS["VIEW_CHANNEL"], False, reason, yes, as_json)


def archive(channel: Channel, category: Optional[str] = typer.Option(None, callback=_id, help="Existing category ID."),
            prefix: str = typer.Option("archived-", help="Name prefix. Use an empty string to keep the name."),
            reason: Reason = None, yes: Yes = False, as_json: Json = False):
    """Changes the category and locks @everyone with --yes. Requires an existing archive category. Keeps history."""
    if len(prefix) >= 100:
        raise typer.BadParameter("Use a shorter prefix.")
    if not yes:
        display({"preview": True, "channel": channel, "category": category or "archive or archived",
                 "prefix": prefix, "deny @everyone": ", ".join(permission_names(LOCK)), "reason": reason},
                as_json, _tip(channel))
        return
    data = request("GET", f"/channels/{channel}")
    guild = data.get("guild_id")
    if not guild:
        raise typer.BadParameter("Choose a server channel.")
    if data["type"] not in (0, 2, 5, 13, 15, 16):
        raise typer.BadParameter("Choose a server channel that can be moved under a category.")
    if not category:
        matches = [c["id"] for c in request("GET", f"/guilds/{guild}/channels")
                   if c["type"] == 4 and c["name"].casefold() in ("archive", "archived")]
        if len(matches) != 1:
            fail("Choose an existing archive category with --category.", f"co discord channel list {guild}", 2)
        category = matches[0]
    body = {"parent_id": category}
    if prefix and not data["name"].startswith(prefix):
        body["name"] = _name(prefix + data["name"])
    # Move and lock in one change, retaining all other channel-specific overrides.
    if "permission_overwrites" not in data:
        fail("Cannot safely preserve the channel overwrites.", _tip(channel))
    body["permission_overwrites"] = [r for r in data["permission_overwrites"] if r["id"] != guild]
    body["permission_overwrites"].append({"id": guild, **_change(data, guild, LOCK)})
    write("PATCH", f"/channels/{channel}", _tip(channel), yes, as_json, body, reason)


def register(channel):
    for name, command, example in (
        ("permissions", show, "234"), ("overwrite", overwrite, "234 345 --type role --deny SEND_MESSAGES"),
        ("overwrite-delete", remove, "234 345"), ("lock", lock, "234"), ("unlock", unlock, "234"),
        ("private", private, "234"), ("archive", archive, "234 --category 456"),
    ):
        channel.command(name, epilog=f"Example:  co discord channel {name} {example}")(command)

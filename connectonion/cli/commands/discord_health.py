"""Read-only bot diagnostics and bounded moderation signals."""

import re
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Optional

import typer

from .discord_admin import Json, Server, _id, _identity
from .discord_export import Channels, TEXT, mask, recent
from .discord_flags import permission_names, permissions
from .discord_moderation import timestamp
from .discord_rest import _print, display, fail, request

CAPABILITIES = ("VIEW_CHANNEL", "READ_MESSAGE_HISTORY", "MANAGE_CHANNELS", "MANAGE_ROLES",
                "MANAGE_MESSAGES", "MODERATE_MEMBERS", "BAN_MEMBERS", "KICK_MEMBERS",
                "CREATE_INSTANT_INVITE", "VIEW_AUDIT_LOG", "MANAGE_GUILD")
STAFF = permissions("ADMINISTRATOR,MANAGE_GUILD,MANAGE_MESSAGES,MODERATE_MEMBERS,MENTION_EVERYONE")
QUESTION_START = re.compile(
    r"(?:<@!?\d+>[,:]?\s*)?(?:how|what|why|where|when|who|which|can|does|is|are|do|anyone|could|would)\b",
    re.I,
)
QUESTION_END = re.compile(r"""？|\?["'’”)\]]*(?=\s|$)""")
INVITE = re.compile(r"\b(?:discord\.gg|discord(?:app)?\.com/invite)/([\w-]+)", re.I)


def _guilds():
    result = []
    params = {"limit": 200}
    while True:
        page = request("GET", "/users/@me/guilds", params=dict(params))
        result.extend(page)
        if len(page) < 200:
            return result
        params["after"] = page[-1]["id"]


def _guild_bits(guild):
    if guild.get("permissions") is not None:
        return int(guild["permissions"])
    server = guild["id"]
    member = request("GET", f"/users/@me/guilds/{server}/member")
    ids = {server, *member["roles"]}
    bits = 0
    for role in request("GET", f"/guilds/{server}/roles"):
        if role["id"] in ids:
            bits |= int(role["permissions"])
    return bits


def _sample(server, bot):
    channels = request("GET", f"/guilds/{server}/channels", optional=(403,))
    candidates = [c for c in channels or [] if c["type"] in TEXT]
    status = "inconclusive"
    for c in candidates[:5]:
        rows = request("GET", f"/channels/{c['id']}/messages", params={"limit": 10}, optional=(403,))
        for m in rows or []:
            if (m.get("type", 0) not in (0, 19) or m.get("author", {}).get("id") == bot
                    or any(u["id"] == bot for u in m.get("mentions", []))):
                continue
            if any(m.get(key) for key in ("content", "attachments", "embeds", "components", "poll")):
                return "readable"
            if not m.get("sticker_items"):
                status = "possibly restricted"
    return status


def doctor(server: Optional[str] = typer.Argument(None, callback=_id, help="Optional server ID."),
           as_json: Json = False):
    """Verify bot identity and memberships. Read-only. With a server, check guild permissions and sample history."""
    bot = _identity()
    guilds = _guilds()
    report = {"bot": bot, "servers": guilds, "healthy": bool(guilds)}
    tips = [] if guilds else ["Install the bot using its install link."]
    guild = next((g for g in guilds if g["id"] == server), None)
    if server and not guild:
        tips.append("Check the server ID and install the bot there.")
    if guild:
        names = permission_names(_guild_bits(guild))
        admin = guild.get("owner") or "ADMINISTRATOR" in names
        available = [name for name in CAPABILITIES if admin or name in names]
        missing = [name for name in CAPABILITIES if name not in available]
        sample = _sample(server, bot["id"])
        report.update(server=server, permission_names=names, available=available, missing=missing, message_content=sample)
        if missing:
            tips.append("Review missing bot role permissions in Server Settings. Grant only what you need.")
        if sample != "readable":
            tips.append("Check Message Content Intent, channel overrides and recent unmentioned messages.")
    report.update(healthy=not tips, tips=tips)
    if not as_json:
        _print(f"Bot {bot['username']} ({bot['id']})")
        for g in guilds:
            _print(f"Server {g['id']}  {g.get('name', '')}")
        if guild:
            _print("Available  " + (", ".join(available) or "none"))
            _print("Missing  " + (", ".join(missing) or "none"))
            _print("Message content  " + sample)
    display(report if as_json else {"healthy": not tips}, as_json, "co discord server list")
    if tips:
        typer.echo(" ".join(tips), err=True)
        raise typer.Exit(1)


def _staff(server, message, cache):
    author = message["author"]["id"]
    if author not in cache:
        member = message.get("member")
        if member is None:
            member = request("GET", f"/guilds/{server}/members/{author}", optional=(403, 404))
        if member and "staff" not in cache:
            roles = request("GET", f"/guilds/{server}/roles", optional=(403,))
            cache["staff"] = {r["id"] for r in roles or [] if int(r["permissions"]) & STAFF}
        cache[author] = bool(member and cache["staff"].intersection([server, *member["roles"]]))
    return cache[author]


def _bursts(message, text, seen, windows, reported):
    """Messages arrive newest first, so the previous timestamp is later."""
    author = message["author"]["id"]
    now = timestamp(message)
    normalized = " ".join(text.split()).casefold()
    if len(normalized) >= 12:
        key = (author, normalized)
        last, repeated = seen.get(key, (None, False))
        close = last is not None and last - now <= timedelta(minutes=10)
        seen[key] = (now, close)
        if close and not repeated:
            yield "repeated content"

    window = windows[author]
    window.append(now)
    if len(window) == 5 and window[0] - now <= timedelta(seconds=30):
        # Overlapping groups of five belong to the same burst.
        new_burst = author not in reported or reported[author] > window[0]
        reported[author] = now
        if new_burst:
            yield "five messages in 30 seconds"


def _spam(server, message, cache):
    text = message.get("content", "").strip()
    if message.get("mention_everyone") or re.search(r"@(everyone|here)\b", text):
        if not _staff(server, message, cache):
            yield "mass mention"
    for code in INVITE.findall(mask(text)):
        key = ("invite", code)
        if key not in cache:
            invite = request("GET", f"/invites/{code}", optional=(400, 403, 404)) or {}
            cache[key] = (invite.get("guild") or {}).get("id")
        if cache[key] != server:
            yield "external invite" if cache[key] else "unverified invite"
            break


def _question(text, automated):
    if len(text) > 400:
        return False
    if len(text) > 80:
        text = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]+.*$", "", text)
    return QUESTION_END.search(text) or (not automated and QUESTION_START.match(text))


def _leak(message, text):
    parts = [text]
    for embed in message.get("embeds", []):
        parts.extend([embed.get("title"), embed.get("description"), embed.get("url")])
        parts.extend(f.get("value") for f in embed.get("fields", []))
    parts.extend(a.get("filename") for a in message.get("attachments", []))
    for part in filter(None, parts):
        masked = mask(part)
        if masked != part or "[redacted]" in part:
            return masked


def _findings(server, cid, messages, cache):
    seen, reported, windows = {}, {}, defaultdict(lambda: deque(maxlen=5))
    replies = set()
    later_authors = set()
    for m in messages:
        author = m["author"]["id"]
        text = m.get("content", "").strip()
        snippet = mask(text)
        leaked = _leak(m, text)
        base = {"channel": cid, "id": m["id"], "author_id": author, "snippet": snippet[:140]}
        if leaked:
            yield {**base, "snippet": leaked[:140], "kind": "secret", "reason": "possible secret leak"}
        automated = m["author"].get("bot") or m.get("webhook_id")
        if _question(text, automated) and m["id"] not in replies and later_authors.issubset({author}):
            yield {**base, "kind": "question", "reason": "unanswered question"}
        if not automated:
            for reason in _bursts(m, text, seen, windows, reported):
                yield {**base, "kind": "spam", "reason": reason}
        for reason in _spam(server, m, cache):
            yield {**base, "kind": "spam", "reason": reason}
        later_authors.add(author)
        reference = m.get("message_reference") or {}
        replies.add(reference.get("message_id") or (m.get("referenced_message") or {}).get("id"))


def scan(server: Server, channel: Channels = None,
         limit: int = typer.Option(100, min=1, help="Maximum recent messages per channel."),
         days: int = typer.Option(7, min=1, max=3650, help="Look back this many days."),
         as_json: Json = False):
    """Read recent server messages for unanswered questions, possible spam and masked secret leaks. Read-only."""
    selected = {_id(cid) for cid in channel or []}
    channels = request("GET", f"/guilds/{server}/channels")
    ids = [c["id"] for c in channels if c["type"] in TEXT and (not selected or c["id"] in selected)]
    if selected - set(ids):
        raise typer.BadParameter("Select text-capable channels from this server.")
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    report = {"server": server, "messages": 0, "skipped": [], "findings": []}
    cache = {}
    for cid in ids:
        messages = []
        for page in recent(cid, limit):
            if page is None:
                report["skipped"].append(cid)
                messages = []
                break
            messages.extend(m for m in page if timestamp(m) >= cutoff)
            if timestamp(page[-1]) < cutoff:
                break
        report["messages"] += len(messages)
        report["findings"].extend(_findings(server, cid, messages, cache))
    if not as_json:
        _print(f"Scanned {report['messages']} messages · skipped {len(report['skipped'])} channels")
    display(report, as_json, f"co discord doctor {server}", title="Findings", key="findings")


def register(app):
    app.command("doctor", epilog="Example:  co discord doctor 123")(doctor)
    app.command("scan", epilog="Example:  co discord scan 123 --channel 234 --days 7")(scan)

"""Local, chronological server history exports using only bot GET requests."""

import json
import re
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, Optional

import typer

from .discord_admin import Json, Server, _id
from .discord_rest import display, fail, map_strings, request

Channels = Annotated[Optional[list[str]], typer.Option("--channel", help="Limit to this channel ID. Repeatable.")]
TEXT = (0, 2, 5, 13)
PARENTS = (0, 5, 15, 16)
PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.I | re.S,
)
CREDENTIAL_NAME = r"[\w-]{0,64}(?:password|passwd|pwd|api[_-]?key|secret|token)"
VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s,;]+)"""
SECRET = re.compile(
    r"(?:mfa\.[\w-]{20,}|[\w-]{20,40}\.[\w-]{6,12}\.[\w-]{20,})"
    r"|(?<![a-z0-9_-])(?:sk-[a-z0-9_-]{20,}|gh[pousr]_[a-z0-9]{36,}"
    r"|github_pat_[a-z0-9_]{36,}|(?-i:AKIA[A-Z0-9]{16})(?![a-z0-9]))"
    r"|\bbearer\s+[a-z0-9._~+/=-]+|\bbot\s+[a-z0-9._-]{16,}"
    # Query values need stronger evidence than assignments in code or prose.
    r"|(?<=[?&])(?:token|api[_-]?key)=[^&#\s<>]{20,}"
    r"|(?<=[?&])(?:(?:access|refresh|id|auth|bot)[_-]?token|key|password|passwd|pwd|(?:client[_-]?)?secret)"
    r"=[^&#\s<>]+"
    # Consume other parameters intact, even when a signature resembles a token.
    r"|(?P<public_query>(?<=[?&])[\w.-]+=[^&#\s<>]*)"
    rf"""|(?<![?&\w-]){CREDENTIAL_NAME}["']?\s*[:=]\s*{VALUE}"""
    rf"|\baccount\s*:\s*\S+\s+password(?:\s*[:=]\s*|\s+){VALUE}",
    re.I | re.S,
)


def mask(value):
    value = PRIVATE_KEY.sub("[redacted]", value)
    return SECRET.sub(lambda match: match["public_query"] or "[redacted]", value)


def _get(path, **params):
    return request("GET", path, params=params, optional=(403,))


def _archives(parent, kind, skipped):
    params = {"limit": 100}
    while True:
        page = _get(f"/channels/{parent}/{kind}", **params)
        if page is None:
            skipped.append({"id": parent, "scope": kind, "status": 403})
            if kind == "threads/archived/private":
                yield from _archives(parent, "users/@me/threads/archived/private", skipped)
            return
        threads = page["threads"]
        yield from threads
        if not page.get("has_more"):
            return
        last = threads[-1] if threads else {}
        before = last.get("id") if kind.startswith("users/") else last.get("thread_metadata", {}).get("archive_timestamp")
        if not before or before == params.get("before"):
            fail("Discord returned no advancing archived thread cursor.")
        params["before"] = before


def _channels(server, selected, no_threads, skipped):
    guild = f"/guilds/{server}"
    channels = request("GET", guild + "/channels")
    parents = {c["id"]: c for c in channels if c["type"] in TEXT + PARENTS and (not selected or c["id"] in selected)}
    result = dict(parents)
    if not no_threads and any(c["type"] in PARENTS for c in parents.values()):
        active = _get(guild + "/threads/active")
        if active is None:
            skipped.append({"id": server, "scope": "active threads", "status": 403})
        for t in (active or {}).get("threads", []):
            if t.get("parent_id") in parents:
                result[t["id"]] = t
        for cid, c in parents.items():
            if c["type"] in PARENTS:
                for kind in (["public", "private"] if c["type"] == 0 else ["public"]):
                    for thread in _archives(cid, f"threads/archived/{kind}", skipped):
                        result[thread["id"]] = thread
    for cid in sorted(selected - result.keys()):
        if no_threads:
            raise typer.BadParameter("Choose a server channel listed by channel list.")
        thread = _get(f"/channels/{cid}")
        if thread is None:
            skipped.append({"id": cid, "scope": "channel", "status": 403})
        elif thread.get("guild_id") == server and thread.get("type") in (10, 11, 12):
            result[cid] = thread
        else:
            raise typer.BadParameter("Choose a message channel or thread in the requested server.")
    return result.values()


def recent(channel, maximum):
    """Newest first. A forbidden page invalidates the whole channel."""
    before = None
    while maximum is None or maximum > 0:
        limit = min(100, maximum or 100)
        params = {"limit": limit}
        if before:
            params["before"] = before
        page = request("GET", f"/channels/{channel}/messages", params=params, optional=(403,))
        if page is None:
            yield None
            return
        if not page:
            return
        cursor = _id(page[-1]["id"])
        if before and int(cursor) >= int(before):
            fail("Discord returned no advancing message cursor.")
        yield page[:limit]
        if len(page) < limit:
            return
        before = cursor
        if maximum is not None:
            maximum -= len(page)


def _markdown(message):
    author = message.get("author", {})
    lines = [f"### {message.get('timestamp', '')} · {author.get('username', '')} ({message['id']})",
             "", message.get("content", "")]
    for embed in message.get("embeds", []):
        lines.extend(embed.get(k, "") for k in ("title", "description", "url"))
        lines.extend(f"{f['name']} — {f['value']}" for f in embed.get("fields", []))
    lines.extend(f"{a.get('filename', '')} {a.get('url', '')}" for a in message.get("attachments", []))
    return "\n".join(lines) + "\n\n"


def _save(out, row, formats, pages, offsets):
    for fmt in formats:
        name = row["id"] + (".md" if fmt == "markdown" else ".json")
        with (out / name).open("x", encoding="utf-8") as dest:
            dest.write(f"# {row['name']}\n\n" if fmt == "markdown" else "[")
            first = True
            for offset in reversed(offsets):
                pages.seek(offset)
                for message in reversed(json.loads(pages.readline())):
                    if fmt == "markdown":
                        dest.write(_markdown(message))
                    else:
                        if not first:
                            dest.write(",\n")
                        json.dump(message, dest, ensure_ascii=False)
                    first = False
            if fmt == "json":
                dest.write("]\n")
        row["files"].append(name)


def _export_channel(c, out, formats, redact, maximum, skipped):
    cid = _id(c["id"])
    name = c.get("name", cid)
    row = {"id": cid, "name": mask(name) if redact else name, "count": 0, "files": []}
    if c.get("parent_id"):
        row["parent_id"] = c["parent_id"]
    # Keep only page offsets in memory. Redact before even the temporary write.
    with TemporaryFile() as pages:
        offsets = []
        if c.get("type") not in (15, 16):
            for page in recent(cid, maximum):
                if page is None:
                    skipped.append({"id": cid, "name": row["name"], "scope": "history", "status": 403})
                    return None
                offsets.append(pages.tell())
                pages.write(json.dumps(map_strings(page, mask) if redact else page).encode() + b"\n")
                row["count"] += len(page)
        _save(out, row, formats, pages, offsets)
    return row


def export(server: Server, out: Path = typer.Option(..., "--out", help="New or empty output directory."),
           format: str = typer.Option("json", help="json, markdown or both."),
           channel: Channels = None, no_threads: bool = typer.Option(False, "--no-threads", help="Skip all threads."),
           redact: bool = typer.Option(False, "--redact", help="Mask likely credentials before writing."),
           max_messages: Optional[int] = typer.Option(None, min=1, help="Newest N messages per channel or thread."),
           as_json: Json = False):
    """Read bot-visible history into local files and manifest.json. No Discord changes."""
    selected = {_id(cid) for cid in channel or []}
    if format not in ("json", "markdown", "both"):
        raise typer.BadParameter("Use --format json, markdown or both.")
    formats = ("json", "markdown") if format == "both" else (format,)
    manifest = {"server": server, "channels": [], "skipped": [], "max_messages": max_messages, "redact": redact}
    try:
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise typer.BadParameter("Choose an empty directory to avoid overwriting existing exports.")
        for c in _channels(server, selected, no_threads, manifest["skipped"]):
            row = _export_channel(c, out, formats, redact, max_messages, manifest["skipped"])
            if row:
                manifest["channels"].append(row)
        with (out / "manifest.json").open("x", encoding="utf-8") as dest:
            json.dump(manifest, dest, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail(f"Could not write export ({type(exc).__name__}). Check destination and free space.", "co discord export --help")
    summary = {"manifest": str(out / "manifest.json"), "channels": len(manifest["channels"]),
               "messages": sum(r["count"] for r in manifest["channels"]), "skipped": len(manifest["skipped"])}
    display(manifest if as_json else summary, as_json, f"co discord channel list {server}")


def register(app):
    app.command("export", epilog="Example:  co discord export 123 --out history --format both --redact")(export)

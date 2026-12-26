"""Explicit opt-in to a bounded import from a linked personal Discord account."""

import json
from typing import Annotated, Optional

import typer

from .. import style
from .command_tips import selected_tip, success_tips_enabled
from .discord_admin import Before, Json, _id
from .discord_rest import fail


def _fetch(chat, chats, limit, before):
    from ...inbox.discord_history import backfill
    from ...inbox.discord_user import DiscordUser, account

    user = account()
    if not isinstance(user, DiscordUser):
        fail("History requires a linked personal account. A bot cannot read your DMs.", "co discord link --help", 3)
    if user.missing():
        user.http.close()
        fail("The personal session is missing or stopped. Check Discord in the official app.",
             "co discord link --help", 3)
    try:
        return backfill(user, user.box, chat=chat, chats=chats, limit=limit, before=before)
    except RuntimeError as error:
        fail(str(error), "co discord backfill --help")
    except OSError:
        fail("Local history could not be saved completely. Check disk space before retrying.",
             "co discord inbox --dm")
    finally:
        user.http.close()


def backfill(
    chat: Annotated[Optional[str], typer.Option("--chat", callback=_id, help="One DM channel ID, e.g. from Discord.")] = None,
    chats: int = typer.Option(1, min=1, max=10, help="Most recently active one-to-one DMs."),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=1000, help="Maximum records scanned per DM, both directions."),
    before: Before = None,
    yes: bool = typer.Option(False, "--yes", help="Accept the account risk and import. Omit for an offline preview."),
    as_json: Json = False,
):
    """Experimental. Writes older one-to-one messages to local history only with --yes.
    Discord forbids user automation and may terminate the account. Uses your linked account.
    No replies, read receipts or queue entries. Use --chat and --before to continue an older page."""
    if chat and chats != 1:
        raise typer.BadParameter("Use --chat for one conversation or --chats for recent conversations.")
    if before and not chat:
        raise typer.BadParameter("--before requires --chat.")
    if not yes:
        data = {"preview": True, "chat": chat, "chats": chats, "limit": limit, "before": before,
                "risk": "Discord forbids user automation and may terminate this account."}
    else:
        data = _fetch(chat, chats, limit, before)
    _report(data, as_json, limit)


def _report(data, as_json, limit):
    tip = "co discord inbox --dm --include-sent"
    out = style.console()
    if data.get("preview"):
        tip = "co discord backfill --help"
        if not as_json:
            target = data["chat"] or f'{data["chats"]} most recent DM(s)'
            cursor = f' before {data["before"]}' if data["before"] else ""
            out.print(f'Preview · {target}{cursor} · up to {limit} messages each (received and sent). No request sent.')
            out.print(data["risk"] + " Add --yes to import.", style="co.warn")
    elif not as_json:
        out.print(f'Scanned {data["scanned"]} messages across {len(data["chats"])} DMs. '
                  f'Added {data["received"]} received and {data["sent"]} sent. Queue unchanged.')
        for row in data["chats"]:
            if row["before"]:
                out.print(f'Older page preview: co discord backfill --chat {row["chat"]} --before {row["before"]} --limit {limit}')
    if as_json:
        print(json.dumps(data))
    if success_tips_enabled():
        style.console(stderr=True).print(style.next_line(selected_tip(tip)))


def register(app):
    app.command("backfill", epilog="Example:  co discord backfill --limit 20  |  "
                "co discord backfill --chat 234 --before 345 --json")(backfill)

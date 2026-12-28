"""
Purpose: CLI surface for Outlook email and contacts — send/read/search mail and add/list/search contacts from the terminal
LLM-Note:
  Dependencies: imports from [os, sys, json, pathlib, datetime, typer, dotenv, rich.console, rich.panel, rich.table, ...useful_tools.outlook.Outlook] | imported by [cli/main.py via handle_outlook_*()] | hits Microsoft Graph API through the Outlook tool
  Data flow: _microsoft_record() loads MICROSOFT_* from the global default or explicit --env-file and checks the operation scope (shared with outlook_calendar_commands) → _outlook() wraps it in an Outlook() instance | mail commands use list/read/send/reply methods and the numbered inbox cache | send and reply share _check_attachments() to reject missing or oversize --attach files before megabytes are base64-encoded | handle_outlook_reply(email_id, message, at, *, attachments, cc, bcc) keeps `at` third positional for pre-attachment callers, so attachments/cc/bcc are keyword-only | every handler ends with one print_tip() next command that survives piping; a scheduled send or reply names the cancel path (#1314) | contact commands use add_contact()/list_contacts()/search_contacts() and render Rich tables or tab-separated plain output
  Drafts: send/reply --draft save to Drafts and print the Outlook link | drafts numbers unsent drafts (scheduled sends left out) into the same remembered-listing file under kind "drafts" | send-draft <#> [--at] and delete-draft <#> resolve only numbers from that listing (#2729)
  State/Effects: writes one ~/.co/outlook-listings/<token>.json per inbox/search listing (15-minute, account-bound, via gmail_listings; numbers need --listing) and ~/.co/outlook_last_inbox.json for scheduled-send numbering | read changes mailbox state only with --mark-read; send/reply/contact commands mutate their named data | Outlook auto-refreshes expired tokens via oo-api and saves the selected credential record
  Integration: exposes handle_outlook_* functions for cli/main.py, including handle_outlook_contact_add/list/search | presentation mirrors existing mail tables | Graph logic lives in useful_tools/outlook.py | requires prior 'co auth microsoft'
  Errors: guarded failures print a hint and exit 1 (typer.Exit) — missing auth/Mail/Contacts.ReadWrite scopes, invalid files/times/ids | Graph API errors propagate from Outlook
"""

import json
import os
import re
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from .mail_window import NUMBERED_ROWS, numbered_window, parse_since, parse_until, print_json_listing, window_listing
from .microsoft_errors import microsoft_errors
from .command_tips import print_tip
from .gmail_listings import resolve_reference, save_listing

from ...provider_credentials import ProviderCredentialError, resolve_provider_credentials

console = Console()
# Errors on stderr, so redirecting stdout to a file collects the answer and not
# the failure. A caller piping `--json` gets one or the other, never both mixed.
errors = Console(stderr=True)

# Scheduled sends only now; inbox and search rows live in LISTINGS (#1754).
INBOX_CACHE = Path.home() / ".co" / "outlook_last_inbox.json"
# One immutable, 15-minute, account-bound file per listing shown, the same
# store Gmail and Drive use. A single "last listing" file could not tell which
# table a number came from: `inbox --json` and an empty search left it alone,
# so `reply 1` answered whoever was #1 yesterday.
LISTINGS = Path.home() / ".co" / "outlook-listings"

def _microsoft_record(required_scope: str = "Mail"):
    """Load the selected Microsoft record and require the Graph scope this command needs.

    Shared by mail, contacts and calendar so all three answer "not connected"
    and "permission missing" with the same words and the same next command.
    """
    from ...environment import load_environment
    load_environment()
    from ...provider_credentials import resolve_provider_credentials
    record = resolve_provider_credentials("microsoft")
    auth_tip = record.auth_command

    if not (record.get("ACCESS_TOKEN") or record.get("REFRESH_TOKEN")):
        console.print("\n❌ [bold red]Microsoft account not connected[/bold red]")
        console.print("\n[cyan]Connect Outlook first:[/cyan]")
        print(f"Next: {auth_tip}")
        raise typer.Exit(1)

    # "Mail" matches any Mail.* grant; "Contacts.ReadWrite" matches only itself.
    scopes = record.scopes
    if scopes and not any(s == required_scope or s.startswith(f"{required_scope}.") for s in scopes):
        console.print(f"\n❌ [bold red]Microsoft {required_scope} permission missing[/bold red]")
        console.print("\n[cyan]Reconnect Microsoft to grant it:[/cyan]")
        print(f"Next: {auth_tip}")
        raise typer.Exit(1)
    return record


def _outlook(required_scope: str = "Mail"):
    """Load Microsoft credentials and require the Graph scope this command needs."""
    _microsoft_record(required_scope)
    from ...useful_tools.outlook import Outlook
    return Outlook(allow_external_attachments=True)


def _when(iso: str) -> str:
    """Render a Graph UTC timestamp as short local time, e.g. 'Jul 06 15:23'."""
    import re
    from datetime import datetime

    # Graph sometimes returns 7-digit fractional seconds, which
    # fromisoformat() rejects on Python 3.10 — display is minute-granular.
    iso = re.sub(r"\.\d+", "", str(iso))
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%b %d %H:%M")


def _account(outlook) -> str:
    """The mailbox a listing belongs to: the selected record's, which is the token's."""
    email = resolve_provider_credentials("microsoft").get("EMAIL") or ""
    return email or outlook.get_my_email().split(":", 1)[-1].strip()


def _listing_owner(outlook, mailbox):
    return _account(outlook) + ("|" + mailbox if mailbox else "")


def _save_listing(outlook, emails: list, mailbox=None) -> str:
    """Freeze the rows just shown and print the token a row number must travel with."""
    token = save_listing(LISTINGS, _listing_owner(outlook, mailbox), "messages",
                         [email["id"] for email in emails], provider="outlook")
    print(f"Listing: {token} (expires in 15 minutes; use --listing {token} with a row number)")
    return token


def _print_listing(outlook, emails: list, title: str, mailbox=None):
    """Render emails as a numbered table (or plain ID-bearing text when piped) and freeze the numbering for read/reply."""
    token = _save_listing(outlook, emails, mailbox)
    suffix = f" --mailbox {mailbox}" if mailbox else ""

    if not console.is_terminal:
        # Scripts and agents get the untruncated format with full message ids —
        # and the same next-step tip: piped callers are exactly the AI audience
        # the tip exists for.
        console.print(outlook._format_dicts(emails), markup=False, highlight=False, soft_wrap=True)
        print_tip(f"Read one with: co outlook read 1 --listing {token}{suffix}")
        return

    table = Table(title=escape(title), show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("From", max_width=28, no_wrap=True)
    table.add_column("Subject", overflow="ellipsis", no_wrap=True)
    table.add_column("Received")

    for i, email in enumerate(emails, 1):
        unread_mark = "[bold green]●[/bold green] " if email["unread"] else ""
        sender = email.get("from_name") or email["from"]
        table.add_row(str(i), escape(sender), f"{unread_mark}{escape(email['subject'] or '')}", _when(email["date"]))

    console.print()
    console.print(table)
    print_tip(f"\n[dim]Read one with:[/dim] [bold]co outlook read 1 --listing {token}{suffix}[/bold]\n")


def _parse_send_at(at: str, command: str = "co outlook send") -> str:
    """Turn '+30m' / '+2h' into a UTC ISO timestamp; validate ISO strings. Exits 1 on bad input."""
    from datetime import datetime, timedelta, timezone

    def bad():
        console.print(f"\n❌ [bold red]Invalid --at value:[/bold red] {escape(at)}")
        console.print("   Use [bold]+30m[/bold], [bold]+2h[/bold], or UTC ISO like [bold]2026-07-06T15:30:00Z[/bold]\n")
        print_tip(f"Next: {command} --help")
        raise typer.Exit(1)

    if at.startswith("+"):
        n, unit = at[1:-1], at[-1]
        if unit not in ("m", "h") or not (n.isascii() and n.isdigit()):
            bad()
        delta = timedelta(**{{"m": "minutes", "h": "hours"}[unit]: int(n)})
        return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        parsed = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        bad()
    if parsed.tzinfo is None:
        # Exchange reads the deferred-send time as UTC; a naive local time
        # would silently go out hours off target.
        bad()
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_attachments(attachments: list):
    """Precheck attachment paths before base64-encoding megabytes. Exits 1 on bad input."""
    from ...useful_tools.outlook import OUTLOOK_ATTACHMENT_LIMIT

    paths = [Path(p).expanduser() for p in attachments]
    for given, path in zip(attachments, paths):
        if not path.is_file():
            console.print(f"\n❌ [bold red]Attachment not found:[/bold red] {escape(given)}\n")
            raise typer.Exit(1)
    if sum(p.stat().st_size for p in paths) > OUTLOOK_ATTACHMENT_LIMIT:
        console.print("\n❌ [bold red]Attachments exceed Outlook's 25MB send limit.[/bold red]\n")
        raise typer.Exit(1)


@microsoft_errors("co outlook sent")
def handle_outlook_send(to: str, subject: str, message: str, cc: str = None, bcc: str = None,
                        attachments: list = None, at: str = None, draft: bool = False):
    """Send an email from the connected Outlook account. A message of '-' reads the body from stdin."""
    _refuse_draft_at(draft, at)
    if message == "-":
        message = sys.stdin.read()
    send_at = _parse_send_at(at) if at else None
    if attachments:
        _check_attachments(attachments)

    outlook = _outlook()
    result = outlook.send(to, subject, message, cc=cc, bcc=bcc, attachments=attachments,
                          send_at=send_at, draft=draft)

    if draft:
        _print_draft(result)
    elif send_at:
        console.print(f"\n[green]✓ Scheduled[/green] for [bold]{send_at}[/bold] to [cyan]{escape(to)}[/cyan]")
    else:
        console.print(f"\n[green]✓ Sent[/green] to [cyan]{escape(to)}[/cyan]")
    console.print(f"  From: {resolve_provider_credentials('microsoft').get('EMAIL') or ''}")
    if cc:
        console.print(f"  Cc: {escape(cc)}")
    if bcc:
        console.print(f"  Bcc: {escape(bcc)}")
    if attachments:
        names = ", ".join(Path(p).name for p in attachments)
        console.print(f"  Attached: {escape(names)}")
    _after_send(send_at, draft)


def _refuse_draft_at(draft: bool, at: str | None) -> None:
    """--draft is never sent, so a send time on it would be ignored, silently. Exits 1."""
    if draft and at:
        console.print("\n❌ [bold red]--draft and --at do not go together:[/bold red] a draft waits for you to send it.\n")
        raise typer.Exit(1)


def _print_draft(result: str) -> None:
    console.print("\n[green]✓ Saved to Drafts[/green]")
    # soft_wrap: a link broken across lines no longer opens.
    console.print(f"  {result}", markup=False, highlight=False, soft_wrap=True)


def _after_send(send_at: str | None, draft: bool = False) -> None:
    """The send most likely to be taken back is the one that says how (#1314).

    Four emails queued for the next morning, wording that then had to change,
    and the cancel path found by reading useful_tools/outlook.py rather than
    any CLI output. So the confirmation names it, and the same tip survives
    piping — the agent that scheduled the mail is the one that needs it.
    """
    if draft:
        print_tip("Next: co outlook drafts")
    elif send_at:
        console.print("  Cancel before it goes out: co outlook scheduled, then co outlook cancel <#>",
                      markup=False, highlight=False)
        print_tip("Next: co outlook scheduled")
    else:
        print_tip("Next: co outlook sent")


@microsoft_errors("co outlook folders")
def handle_outlook_folders(mailbox=None, json_output=False):
    rows = _outlook().list_folders(mailbox=mailbox)
    if json_output:
        print(json.dumps(rows, ensure_ascii=False))
        return
    for row in rows:
        print(row["path"])
    print_tip('Next: co outlook inbox --folder "Inbox"' + (f" --mailbox {mailbox}" if mailbox else ""))


def _folder_messages(outlook, mailbox, folder, since, until, unread, last):
    from ...useful_tools.outlook_folders import Mailbox
    start = end = None
    if since:
        start, end = parse_since(since), parse_until(until)
        if start >= end:
            raise ValueError("--since has to be earlier than --until")
        start, end = start.isoformat(), end.isoformat()
    elif until:
        raise ValueError("--until requires --since.")
    return Mailbox(outlook, mailbox).messages(folder, start, end, unread, last)


@microsoft_errors("co outlook inbox")
def handle_outlook_inbox(last: int | None = 10, unread: bool = False,
                         since: str = None, until: str = None, json_output: bool = False,
                         mailbox: str | None = None, folder: str | None = None):
    """List recent Outlook inbox emails as a numbered table, and remember the numbering for 'read'."""
    outlook = _outlook()
    if mailbox is not None or folder is not None:
        path = "Inbox" if folder is None else folder
        # A numbered list holds NUMBERED_ROWS; one more is enough to know the
        # window does not fit, without paging through all of it first.
        limit = NUMBERED_ROWS + 1 if last is None and not json_output else last
        emails = _folder_messages(outlook, mailbox, path, since, until, unread, limit)
    elif since or until:
        # No -n is the whole window (#4048); -n still caps it.
        try:
            listing = window_listing if json_output else numbered_window
            emails = listing(outlook, since, until, last, inbox=True, unread=unread)
        except ValueError as error:
            console.print(f"[red]{escape(str(error))}[/red]")
            raise typer.Exit(2) from None
    else:
        emails = outlook.list_inbox(last=10 if last is None else last, unread=unread)
    if json_output:
        # Full ids only: the array has no row numbers, so it freezes no listing
        # and a number typed after it cannot mean one of these rows.
        print_json_listing(emails)
        return
    if not emails:
        # Still a listing: its token resolves no row, rather than an older one.
        _save_listing(outlook, [], mailbox)
        scope = "unread " if unread else ""
        console.print(f"\n[cyan]Outlook inbox:[/cyan] no {scope}emails\n")
        print_tip("Next: co outlook inbox -n 25" if unread else "Next: co outlook search <words>")
        return
    if len(emails) > NUMBERED_ROWS:
        raise ValueError(f"More than {NUMBERED_ROWS} rows. Use --json for all results or --last {NUMBERED_ROWS} for a numbered list.")
    account = mailbox or resolve_provider_credentials('microsoft').get('EMAIL') or ''
    _print_listing(outlook, emails, f"📬 Outlook — {account}", mailbox)


def _ref(email_id: str, listing: str | None) -> str:
    """How to name this email again in a next-step tip: with its listing, if it came from one."""
    return f"{email_id} --listing {listing}" if listing else email_id


def _remember_listing(kind: str, emails) -> None:
    """Which messages the numbers just shown refer to, and which listing they came from.

    The kind is not bookkeeping. `inbox` and `scheduled` both number from 1 into
    the same file, so a number survives the listing that produced it: after
    `co outlook inbox`, `co outlook cancel 1` resolved row 1 of the *inbox* and
    deleted a received email, reporting "✓ Canceled scheduled email 1".
    """
    INBOX_CACHE.parent.mkdir(exist_ok=True)
    INBOX_CACHE.write_text(json.dumps(
        {"kind": kind, "rows": {str(i): e["id"] for i, e in enumerate(emails, 1)}}),
        encoding="utf-8")


def _last_listing() -> tuple:
    """The remembered listing as (kind, rows). An older file is an inbox one."""
    if not INBOX_CACHE.exists():
        return "", {}
    try:
        cached = json.loads(INBOX_CACHE.read_text(encoding="utf-8"))
    except ValueError:
        return "", {}
    if isinstance(cached, dict) and "rows" in cached:
        return cached.get("kind", ""), cached.get("rows") or {}
    return "inbox", cached if isinstance(cached, dict) else {}


def _resolve_email_id(outlook, email_id: str, expect: str = "inbox", listing: str | None = None, mailbox=None) -> str:
    """Turn a listing number into a Graph message id; full ids pass through.

    An inbox or search number needs the token of the listing that showed it,
    and resolves only there: same account, under 15 minutes old (#1754). A
    number without one raises ListingError instead of guessing.

    Scheduled numbers still mean the last `co outlook scheduled` listing. A
    number from a different listing resolves to nothing rather than to whatever
    happens to sit at that row, because the two are not interchangeable and one
    of the verbs deletes what it is given.
    """
    if expect == "inbox":
        return resolve_reference(LISTINGS, email_id, _listing_owner(outlook, mailbox), "messages",
                                 listing, provider="outlook")

    kind, cached = _last_listing()
    if email_id in cached:
        return cached[email_id] if kind == expect else ""

    if not (email_id.isascii() and email_id.isdigit() and len(email_id) < 5):
        return email_id  # full Graph message id

    # A number that was not in the last scheduled listing, or no listing at
    # all: answering with a row of anything else is how a cancel once deleted
    # received mail. Nothing is the right answer.
    return ""


@microsoft_errors("co outlook inbox")
def handle_outlook_read(email_id: str, mark_read: bool = False, *, listing: str | None = None,
                        mailbox: str | None = None, json_output: bool = False, thread: bool = False):
    """Show one Outlook message, or its whole conversation; mark it read only with explicit opt-in."""
    if mark_read and (mailbox is not None or json_output):
        raise ValueError("--mailbox and --json are read-only. Omit --mark-read.")
    outlook = _outlook()
    resolved = _resolve_email_id(outlook, email_id, listing=listing, mailbox=mailbox)
    if not resolved:
        print_tip(f"\n[yellow]No email #{email_id} in that listing — run co outlook, then co outlook read <#> --listing <listing-id>.[/yellow]\n")
        raise typer.Exit(1)

    if json_output:
        fetch = outlook.list_thread if thread else outlook.get_message
        print(json.dumps(fetch(resolved, mailbox=mailbox), ensure_ascii=False))
        return
    if thread:
        body = outlook.get_email_thread(resolved, mailbox=mailbox)
        files = "\nAttachments: " in body
        console.print(body, markup=False, highlight=False, soft_wrap=True)
    else:
        body = outlook.get_email_body(resolved, mailbox=mailbox, attachments=True)
        header, _, content = body.partition("\n--- Email Body ---\n")
        files = "\nAttachments: " in header
        console.print()
        console.print(Panel.fit(re.sub(r"(?m)^(From|To|Cc|Subject|Date|Attachments):", r"[cyan]\1:[/cyan]", escape(header)),
                                title=f"✉️  Email {email_id}", border_style="cyan"))
        console.print()
        console.print(content.strip() or "[dim](empty body)[/dim]", markup=False, highlight=False, soft_wrap=True)

    # In a conversation the files belong to one email of it, named by the ID above it.
    source = "<message-id>" if thread else _ref(email_id, listing)
    if mailbox:
        print_tip(f"Next: co outlook download {source} --mailbox {mailbox}")
        return
    marked = "Unread state unchanged. "
    # The scope comes from the same selected record as the token — a per-field
    # os.getenv read could answer for a different account than the one that
    # is about to be written to.
    if mark_read and "Mail.ReadWrite" in outlook._credentials.scopes:
        # Marking read is a mailbox write — Graph rejects it with 403 on
        # tokens that only carry Mail.Read + Mail.Send.
        outlook.mark_read(resolved)
        marked = "Marked read. "
    elif mark_read:
        marked = "Not marked read: run co auth microsoft to grant Mail.ReadWrite. "
    save = f"[dim]Save the attachments with:[/dim] [bold]co outlook download {source}[/bold]\n" if files else ""
    print_tip(f"\n{save}[dim]{marked}Reply with:[/dim] [bold]co outlook reply {_ref(email_id, listing)} <message>[/bold]\n")


@microsoft_errors("co outlook inbox")
def handle_outlook_attachments(email_id: str, *, listing: str | None = None, mailbox: str | None = None,
                               json_output: bool = False):
    """List what is attached to an email, the pictures inside its text included, without downloading it."""
    from .gdrive_commands import _size
    outlook = _outlook()
    resolved = _resolve_email_id(outlook, email_id, listing=listing, mailbox=mailbox)
    rows = outlook.list_attachments(resolved, mailbox=mailbox)
    if json_output:
        print(json.dumps(rows, ensure_ascii=False))
        return
    ref = _ref(email_id, listing) + (f" --mailbox {mailbox}" if mailbox else "")
    if not rows:
        console.print("[yellow]No attachments on that email.[/yellow]")
        print_tip(f"Next: co outlook read {ref}")
        return
    for row in rows:
        console.print(f"{row['filename']}  {_size(row['size'])}  {row['mime_type']}"
                      + ("  (inside the text)" if row["inline"] else ""), markup=False, highlight=False, soft_wrap=True)
    only_inline = " --include-inline" if all(row["inline"] for row in rows) else ""
    print_tip(f"Next: co outlook download {ref}{only_inline}")


@microsoft_errors("co outlook inbox")
def handle_outlook_download(email_id: str, out_dir: str = ".", include_inline: bool = False, *,
                            listing: str | None = None, mailbox: str | None = None):
    """Save an email's attachments to disk. Accepts a listing # with --listing, or a full message id."""
    outlook = _outlook()
    resolved = _resolve_email_id(outlook, email_id, listing=listing, mailbox=mailbox)
    if not resolved:
        print_tip(f"\n[yellow]No email #{email_id} in that listing — run co outlook, then co outlook download <#> --listing <listing-id>.[/yellow]\n")
        raise typer.Exit(1)

    shared = {"mailbox": mailbox} if mailbox is not None else {}
    saved = outlook.download_attachments(resolved, out_dir, include_inline=include_inline, **shared)
    suffix = f" --mailbox {mailbox}" if mailbox else ""
    if not saved:
        console.print("\n[yellow]No file attachments on that email.[/yellow]")
        console.print("[dim]Embedded signature images are skipped — --include-inline saves them too.[/dim]\n")
        print_tip(f"Next: co outlook download {_ref(email_id, listing)} --include-inline{suffix}")
        return

    console.print()
    for path in saved:
        console.print(f"[green]✓[/green] {escape(str(path))}")
    print_tip(f"Next: co outlook read {_ref(email_id, listing)}{suffix}")


def _changing(email_id: str, listing: str | None) -> tuple:
    """The owner's own mailbox, with permission to change it, and the message a row number or ID means."""
    outlook = _outlook(required_scope="Mail.ReadWrite")
    return outlook, _resolve_email_id(outlook, email_id, listing=listing)


def _say_done(result: str) -> None:
    # soft_wrap: a message ID broken across lines can no longer be copied.
    console.print(f"[green]✓[/green] {escape(result)}", highlight=False, soft_wrap=True)


@microsoft_errors("co outlook inbox")
def handle_outlook_mark(email_id: str, read: bool, *, listing: str | None = None):
    """Mark an email read or unread."""
    outlook, resolved = _changing(email_id, listing)
    _say_done(outlook.mark_read(resolved) if read else outlook.mark_unread(resolved))
    print_tip("Next: co outlook inbox --unread")


@microsoft_errors("co outlook inbox")
def handle_outlook_archive(email_id: str, *, listing: str | None = None):
    """Move an email to the Archive folder."""
    outlook, resolved = _changing(email_id, listing)
    _say_moved_away(outlook.archive_email(resolved))


@microsoft_errors("co outlook inbox")
def handle_outlook_trash(email_id: str, *, listing: str | None = None):
    """Move an email to Deleted Items."""
    outlook, resolved = _changing(email_id, listing)
    _say_moved_away(outlook.trash_email(resolved))


def _say_moved_away(result: str) -> None:
    """The confirmation, then the way back: it ends with the email's ID, which the move may have changed."""
    _say_done(result)
    print_tip(f"Next: co outlook move {result.split()[-1]} --to inbox   (brings it back)")


@microsoft_errors("co outlook folders")
def handle_outlook_move(email_id: str, folder: str, *, listing: str | None = None):
    """Move an email to a folder."""
    outlook, resolved = _changing(email_id, listing)
    _say_done(outlook.move_email(resolved, folder))
    print_tip(f'Next: co outlook inbox --folder "{folder}"')


@microsoft_errors("co outlook folders")
def handle_outlook_folder_create(path: str):
    """Create a mail folder."""
    _say_done(_outlook(required_scope="Mail.ReadWrite").create_folder(path))
    print_tip(f'Next: co outlook move <message-id> --to "{path}"')


@microsoft_errors("co outlook folders")
def handle_outlook_folder_rename(path: str, new_name: str):
    """Rename a mail folder."""
    _say_done(_outlook(required_scope="Mail.ReadWrite").rename_folder(path, new_name))
    print_tip("Next: co outlook folders")


@microsoft_errors("co outlook folders")
def handle_outlook_folder_delete(path: str):
    """Move a mail folder, with its mail, to Deleted Items."""
    _say_done(_outlook(required_scope="Mail.ReadWrite").delete_folder(path))
    print_tip("Next: co outlook folders")


@microsoft_errors("co outlook sent")
def handle_outlook_reply(email_id: str, message: str, at: str = None, *, attachments: list = None,
                         cc: str = None, bcc: str = None, listing: str | None = None,
                         reply_all: bool = False, draft: bool = False):
    """Reply to an email from the last listing (threaded via Graph). A message of '-' reads stdin.

    `at` keeps its third-positional slot from before attachments existed;
    attachments, cc and bcc are keyword-only so no caller can pass a schedule
    as a file or an address.
    """
    _refuse_draft_at(draft, at)
    if message == "-":
        message = sys.stdin.read()
    send_at = _parse_send_at(at) if at else None
    if attachments:
        _check_attachments(attachments)

    outlook = _outlook()
    resolved = _resolve_email_id(outlook, email_id, listing=listing)
    if not resolved:
        print_tip(f"\n[yellow]No email #{email_id} in that listing — run co outlook, then co outlook reply <#> <message> --listing <listing-id>.[/yellow]\n")
        raise typer.Exit(1)

    result = outlook.reply(resolved, message, attachments=attachments, send_at=send_at, cc=cc, bcc=bcc,
                           reply_all=reply_all, draft=draft)
    if draft:
        _print_draft(result)
    elif send_at:
        console.print(f"\n[green]✓ Reply scheduled[/green] for [bold]{send_at}[/bold] to email {email_id}")
    else:
        console.print(f"\n[green]✓ Replied{' to all' if reply_all else ''}[/green] to email {email_id}")
    if not draft:
        _mark_listened_done(resolved)
    if cc:
        console.print(f"  Cc: {escape(cc)}")
    if bcc:
        console.print(f"  Bcc: {escape(bcc)}")
    if attachments:
        names = ", ".join(Path(p).name for p in attachments)
        console.print(f"  Attached: {escape(names)}")
    _after_send(send_at, draft)


@microsoft_errors("co outlook sent")
def handle_outlook_forward(email_id: str, to: str, message: str = "", *, attachments: list = None,
                           cc: str = None, bcc: str = None, listing: str | None = None, draft: bool = False):
    """Forward an email with its attachments; --draft saves it to Drafts. A message of '-' reads stdin."""
    if message == "-":
        message = sys.stdin.read()
    if attachments:
        _check_attachments(attachments)

    outlook = _outlook()
    result = outlook.forward(_resolve_email_id(outlook, email_id, listing=listing), to, message,
                             attachments=attachments, cc=cc, bcc=bcc, draft=draft)
    if draft:
        _print_draft(result)
    else:
        console.print(f"\n[green]✓[/green] {escape(result)}", highlight=False, soft_wrap=True)
    if cc:
        console.print(f"  Cc: {escape(cc)}")
    if bcc:
        console.print(f"  Bcc: {escape(bcc)}")
    _after_send(None, draft)


def _mark_listened_done(message_id: str) -> None:
    """A reply, sent now or scheduled, handles an email `co outlook listen`
    queued, so it leaves the queue instead of coming back from receive an hour
    later. Mail the listener never saw is left alone, and a broken queue never
    turns a sent reply into an error."""
    try:
        from ...inbox.store import Inbox, default_home
        if not default_home("outlook").is_dir():
            return
        inbox = Inbox("outlook")
        if inbox.known(message_id):
            inbox.done(message_id, by="reply")
    except OSError:
        pass


@microsoft_errors("co outlook inbox")
def handle_outlook_sent(last: int = 10):
    """List recently sent Outlook emails."""
    outlook = _outlook()
    console.print(f"\n📤 [bold cyan]Outlook sent[/bold cyan] [dim]({resolve_provider_credentials('microsoft').get('EMAIL') or ''})[/dim]\n")
    console.print(outlook.get_sent_emails(max_results=last), markup=False, highlight=False, soft_wrap=True)
    print_tip("Next: co outlook inbox")


@microsoft_errors("co outlook inbox")
def handle_outlook_search(query: str, last: int = 10, *, json_output: bool = False,
                          folder: str | None = None, unread: bool = False):
    """Search Outlook emails and list matches with the same numbering contract as the inbox."""
    outlook = _outlook()
    emails = outlook.list_search(query, max_results=last, folder=folder, unread=unread)
    if json_output:
        print_json_listing(emails)
        return
    if not emails:
        # Still a listing: its token resolves no row, rather than an older one.
        _save_listing(outlook, [])
        scope = "unread " if unread else ""
        place = f" in {escape(folder)}" if folder else ""
        console.print(f"\n[cyan]Search:[/cyan] no {scope}emails matching [bold]{escape(query)}[/bold]{place}\n")
        print_tip("Next: co outlook inbox -n 25")
        return
    _print_listing(outlook, emails, f"🔎 Outlook — {query}")


def _print_contacts(contacts: list, title: str):
    """Render contacts as a table, or stable tab-separated rows when piped."""
    if not console.is_terminal:
        # Plain print, not console.print: Rich expands \t into spaces, which
        # silently turns tab-separated output into something cut -f can't read.
        for contact in contacts:
            print(f"{contact['name']}\t{contact['email']}\t{contact['id']}")
        print_tip('Next: co outlook send <email from this listing> "<subject>" "<message>"')
        return

    table = Table(title=escape(title), show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("Name", max_width=36, no_wrap=True)
    table.add_column("Email", max_width=48, no_wrap=True)
    for index, contact in enumerate(contacts, 1):
        table.add_row(str(index), escape(contact["name"] or ""), escape(contact["email"]))
    console.print()
    console.print(table)
    print_tip('Next: co outlook send <email from this listing> "<subject>" "<message>"')


@microsoft_errors("co outlook inbox")
def handle_outlook_contact_add(name: str, email: str):
    """Create a contact in the connected Outlook account."""
    outlook = _outlook(required_scope="Contacts.ReadWrite")
    contact = outlook.add_contact(name, email)
    console.print(
        f"\n[green]✓ Saved contact[/green] "
        f"[bold]{escape(contact['name'] or '')}[/bold] <[cyan]{escape(contact['email'])}[/cyan]>\n"
    )
    print_tip("Next: co outlook contact list")


@microsoft_errors("co outlook inbox")
def handle_outlook_contact_list(last: int = 25):
    """List contacts from the connected Outlook account."""
    outlook = _outlook(required_scope="Contacts.ReadWrite")
    contacts = outlook.list_contacts(max_results=last)
    if not contacts:
        console.print("\n[cyan]Outlook contacts:[/cyan] none saved\n")
        print_tip('Next: co outlook contact add "<name>" <email>')
        return
    _print_contacts(contacts, "👥 Outlook contacts")


@microsoft_errors("co outlook inbox")
def handle_outlook_contact_search(query: str, last: int = 25):
    """Search Outlook contacts by name or email."""
    outlook = _outlook(required_scope="Contacts.ReadWrite")
    contacts = outlook.search_contacts(query, max_results=last)
    if not contacts:
        console.print(
            f"\n[cyan]Contact search:[/cyan] no contacts matching "
            f"[bold]{escape(query)}[/bold]"
        )
        print_tip("Next: co outlook contact list -n 100")
        return
    _print_contacts(contacts, f"🔎 Outlook contacts — {query}")


@microsoft_errors("co outlook inbox")
def handle_outlook_scheduled():
    """List emails waiting for scheduled delivery, numbered for cancel."""
    outlook = _outlook()
    scheduled = outlook.get_scheduled()
    if not scheduled:
        # Recorded even when empty. Returning early used to leave the previous
        # listing in place, so `cancel 1` still resolved — to the inbox row that
        # had been sitting there since before anything was scheduled.
        _remember_listing("scheduled", [])
        console.print("\n[cyan]No scheduled emails.[/cyan]\n")
        print_tip('Next: co outlook send <to> "<subject>" "<message>" --at +2h')
        return

    _remember_listing("scheduled", scheduled)

    if not console.is_terminal:
        # Scripts and agents get one plain line per email with the full id —
        # and the same next-step tip as the terminal table.
        for email in scheduled:
            console.print(f"{email['send_at']}  {email['to']}  {email['subject']}  {email['id']}",
                          markup=False, highlight=False, soft_wrap=True)
        print_tip("Cancel one with: co outlook cancel <#>")
        return

    table = Table(title="⏰ Outlook — scheduled sends", show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("To", max_width=32, no_wrap=True)
    table.add_column("Subject", overflow="ellipsis", no_wrap=True)
    table.add_column("Sends at")

    for i, email in enumerate(scheduled, 1):
        table.add_row(str(i), escape(email["to"]), escape(email["subject"] or ""), _when(email["send_at"]))

    console.print()
    console.print(table)
    print_tip("\n[dim]Cancel one with:[/dim] [bold]co outlook cancel <#>[/bold]\n")


@microsoft_errors("co outlook inbox")
def handle_outlook_drafts(last: int = 25):
    """List unsent drafts, newest first, numbered for send-draft and delete-draft."""
    drafts = _outlook().get_drafts(last)
    # Recorded even when empty, for the reason handle_outlook_scheduled gives.
    _remember_listing("drafts", drafts)
    if not drafts:
        console.print("\n[cyan]No drafts.[/cyan]\n")
        print_tip('Next: co outlook send <to> "<subject>" "<message>" --draft')
        return

    if not console.is_terminal:
        for i, draft in enumerate(drafts, 1):
            console.print(f"{i}  {draft['saved_at']}  {draft['to']}  {draft['subject']}  {draft['link']}",
                          markup=False, highlight=False, soft_wrap=True)
        print_tip("Send one with: co outlook send-draft <#> [--at +2h]  ·  delete one with: co outlook delete-draft <#>")
        return

    table = Table(title="📝 Outlook — drafts", show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("To", max_width=32, no_wrap=True)
    table.add_column("Subject", overflow="ellipsis", no_wrap=True)
    table.add_column("Saved")
    for i, draft in enumerate(drafts, 1):
        table.add_row(str(i), escape(draft["to"] or "(no recipient)"),
                      f"[link={draft['link']}]{escape(draft['subject'] or '(no subject)')}[/link]",
                      _when(draft["saved_at"]))
    console.print()
    console.print(table)
    print_tip("\n[dim]Click a subject to edit it in Outlook. Then:[/dim] [bold]co outlook send-draft <#> [--at +2h][/bold]"
              " [dim]or[/dim] [bold]co outlook delete-draft <#>[/bold]\n")


def _resolve_draft(outlook, number: str) -> str:
    """A row of the last `co outlook drafts` listing, or a full id. Exits 1 on a number from anywhere else."""
    resolved = _resolve_email_id(outlook, number, expect="drafts")
    if not resolved:
        errors.print(f"\n[yellow]No draft #{number}: numbers come from the last co outlook drafts listing.[/yellow]\n")
        print_tip("Next: co outlook drafts")
        raise typer.Exit(1)
    return resolved


@microsoft_errors("co outlook drafts")
def handle_outlook_send_draft(number: str, at: str = None):
    """Send a draft as it is now in Outlook, or schedule it with --at."""
    send_at = _parse_send_at(at) if at else None
    outlook = _outlook()
    result = outlook.send_draft(_resolve_draft(outlook, number), send_at=send_at)
    console.print(f"\n[green]✓[/green] {escape(result)}")
    _after_send(send_at)


@microsoft_errors("co outlook drafts")
def handle_outlook_delete_draft(number: str):
    """Delete a draft. Anything that is not a draft is refused."""
    outlook = _outlook()
    result = outlook.delete_draft(_resolve_draft(outlook, number))
    console.print(f"\n[green]✓[/green] {escape(result)}")
    print_tip("Next: co outlook drafts")


@microsoft_errors("co outlook inbox")
def handle_outlook_cancel(email_id: str):
    """Cancel a scheduled email before Exchange sends it."""
    outlook = _outlook()
    resolved = _resolve_email_id(outlook, email_id, expect="scheduled")
    if not resolved:
        errors.print(f"\n[yellow]No scheduled email #{email_id} — numbers come from the last "
                     f"co outlook scheduled listing, and cancel only ever acts on that one.[/yellow]\n")
        print_tip("Next: co outlook scheduled")
        raise typer.Exit(1)

    try:
        outlook.cancel_scheduled(resolved)
    except ProviderCredentialError as error:
        if error.status != 404:
            raise
        # The transport says 404; what the person needs is which of the two
        # things happened, and this is the only place that knows. The numbering
        # is a row in the last listing, so anything since — including the
        # scheduled mail firing on time — can move it out from under a number
        # that still looks valid.
        errors.print(
            f"\n[yellow]Scheduled email #{email_id} is not there any more — it may have "
            f"already gone out, or this number is from an earlier listing.[/yellow]")
        print_tip("Next: co outlook scheduled")
        raise typer.Exit(1) from None
    console.print(f"\n[green]✓ Canceled[/green] scheduled email {email_id}")
    print_tip("Next: co outlook scheduled")


def handle_outlook_accounts(json_output: bool = False):
    """Every connected Microsoft account, the default first."""
    import json
    from ...environment import load_environment
    from ...microsoft_accounts import accounts
    load_environment()
    rows = accounts()
    if json_output:
        for row in rows:
            print(json.dumps(row))
        return
    if not rows:
        print("No Microsoft account is connected. Next: co auth microsoft")
        return
    for row in rows:
        mark = "* " if row["default"] else "  "
        note = "  (default)" if row["default"] else ""
        note += "  mail read-only" if row["mail_only"] else ""
        print(f"{mark}{row['email']}{note}")
    if len(rows) == 1:
        print("Next: co auth microsoft --add   (connect another account beside it)")
    else:
        other = next(row["email"] for row in rows if not row["default"])
        print(f"Next: co outlook --account {other} inbox")


def handle_outlook_accounts_default(email: str):
    from ...microsoft_accounts import AccountError, set_default
    try:
        old = set_default(email)
    except AccountError as error:
        print(error)
        raise typer.Exit(1) from None
    if old and old != email.strip().casefold():
        print(f"{email.strip().casefold()} is now the default. {old} stays connected: co outlook --account {old} inbox")
    else:
        print(f"{email.strip().casefold()} is the default.")


def handle_outlook_accounts_remove(email: str):
    from ...microsoft_accounts import AccountError, remove
    try:
        remove(email)
    except AccountError as error:
        print(error)
        raise typer.Exit(1) from None
    print(f"Removed {email.strip().casefold()} from this computer. Its Microsoft sign-in is no longer saved here.")

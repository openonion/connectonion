"""
Purpose: CLI surface for the user's Gmail mailbox — send, list (inbox/sent), read, reply, and search from the terminal
LLM-Note:
  Dependencies: imports from [os, sys, json, pathlib, typer, dotenv, rich.console, rich.panel, rich.table, ...useful_tools.gmail.Gmail] | imported by [cli/main.py via handle_gmail_*()] | hits the Gmail API through the Gmail tool
  Data flow: _gmail() loads GOOGLE_* from the global default or explicit --env-file → Gmail() instance | inbox/search/sent and drafts → numbered Rich table (full IDs when piped) → immutable account-bound IDs under global gmail-listings/; rows require --listing | draft edits parse and replace Gmail's raw MIME message | Drive attachment reads reuse GDrive without writing local files
  State/Effects: writes Gmail inbox/draft numbering caches under ~/.co | draft commands create/update Gmail drafts, but only draft send can deliver and it always asks for confirmation | read changes mailbox state only with --mark-read | Gmail refreshes expired tokens via oo-api and saves the selected credential record
  Integration: exposes inbox/read/reply/send/sent/search plus draft list/create/attach/remove/replace/preview/send handlers for cli/main.py | presentation mirrors outlook_commands.py | Gmail/Drive API logic lives in useful_tools | requires prior 'co auth google'
  Errors: guarded failures exit 1 with a next command; provider and transport errors are sanitized by google_errors | send/reply connection failures point to sent-mail inspection because delivery may have completed
"""

import json
import os
import re
import sys
from functools import partial
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from .google_errors import google_errors, google_refusal
from .mail_window import numbered_window
from .command_tips import print_tip
from .gmail_listings import save_listing, resolve_reference, ListingError

from ...provider_credentials import resolve_provider_credentials

console = Console()

from ...environment import global_config_dir

INBOX_CACHE = global_config_dir() / "gmail_last_inbox.json"
DRAFT_CACHE = global_config_dir() / "gmail_last_drafts.json"


def _gmail(require_draft_write: bool = False, *, send: bool = False):
    """Load the selected global or explicit GOOGLE_* record and return a Gmail instance. Exits 1 with a hint if not connected."""
    from ...environment import load_environment
    load_environment()
    from ...provider_credentials import resolve_provider_credentials
    record = resolve_provider_credentials("google")
    auth_tip = record.auth_command

    if not (record.get("ACCESS_TOKEN") or record.get("REFRESH_TOKEN")):
        console.print("\n❌ [bold red]Google account not connected[/bold red]")
        console.print("\n[cyan]Connect Gmail first:[/cyan]")
        print(f"Next: {auth_tip}")
        raise typer.Exit(1)

    scopes = record.scopes
    required = "gmail.send" if send else "gmail.readonly"
    if scopes and not scopes.intersection({required, "gmail.modify", "https://mail.google.com/"}):
        console.print("\n❌ [bold red]Gmail permission missing[/bold red]")
        console.print("\n[cyan]Reconnect Google to grant it:[/cyan]")
        print(f"Next: {auth_tip}")
        raise typer.Exit(1)

    if require_draft_write and scopes and not any(
        scope in scopes for scope in ("gmail.modify", "gmail.compose", "https://mail.google.com/")
    ):
        console.print("\n❌ [bold red]Gmail draft permission missing[/bold red]")
        console.print("\n[cyan]Reconnect Google to grant it:[/cyan]")
        print(f"Next: {auth_tip}")
        raise typer.Exit(1)

    from ...useful_tools.gmail import Gmail
    # A person invoking the CLI explicitly names every path. Agent tool
    # instances keep Gmail's project-only default instead.
    return Gmail(allow_external_attachments=True, send_only=send)


def _when(date: str) -> str:
    """Render a Gmail RFC 2822 Date header as 'Jul 26 14:30' in local time.

    Messages without a Date header arrive here as 'Unknown', and spam carries
    outright malformed ones; parsedate_to_datetime() raises ValueError on both,
    which would take down the whole listing. Show the raw value instead.
    """
    from email.utils import parsedate_to_datetime

    try:
        parsed = parsedate_to_datetime(date)
    except ValueError:
        return date
    return parsed.astimezone().strftime("%b %d %H:%M")


def _print_page_status(gmail, attribute: str, count: int) -> None:
    page = getattr(gmail, attribute, None)
    if isinstance(page, dict):
        more = 'yes' if page.get('nextPageToken') else 'no'
        print(f'Page: {count} items; more available: {more}. Use --json for continuation context.')


def _print_listing(gmail, emails: list, title: str, *, sent: bool = False):
    """Render emails as a numbered table (or plain ID-bearing text when piped) and freeze an account-bound listing for read/reply."""
    token = save_listing(INBOX_CACHE.parent / "gmail-listings", gmail.get_account_email(),
                         "messages", [email["id"] for email in emails])
    _print_page_status(gmail, "_last_message_page", len(emails))
    print(f"Listing: {token} (expires in 15 minutes; use --listing {token} with a row number)")
    if not emails:
        return
    next_id = emails[0]["id"]

    if not console.is_terminal:
        # Scripts and agents get the untruncated format with full message ids —
        # and the same next-step tip: piped callers are exactly the AI audience
        # the tip exists for.
        console.print(gmail._format_dicts(emails, sent=sent), markup=False, highlight=False, soft_wrap=True)
        print_tip(f"Read one with: co gmail read {next_id}")
        return

    table = Table(title=escape(title), show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("To" if sent else "From", max_width=28, no_wrap=True)
    table.add_column("Subject", overflow="ellipsis", no_wrap=True)
    table.add_column("Received")

    for i, email in enumerate(emails, 1):
        unread_mark = "[bold green]●[/bold green] " if email["unread"] else ""
        person = ", ".join(email["to"]) if sent else email["from"]
        table.add_row(str(i), escape(person), f"{unread_mark}{escape(email['subject'])}", _when(email["date"]))

    console.print()
    console.print(table)
    print_tip(f"Read one with: co gmail read {next_id}")


@google_errors("co gmail inbox")
def handle_gmail_inbox(last: int | None = None, unread: bool = False,
                      since: str = None, until: str = None, json_output: bool = False):
    """List recent Gmail inbox emails as a numbered table, and remember the numbering for 'read'.

    `last=None` is 10 without a window and the whole window with one (#4048).
    """
    gmail = _gmail()
    if since or until:
        try:
            emails = numbered_window(gmail, since, until, last, inbox=True, unread=unread)
        except ValueError as error:
            console.print(f"[red]{escape(str(error))}[/red]")
            raise typer.Exit(2) from None
        # The page status line describes one provider call; a window is many,
        # and says itself on stderr when it came back incomplete.
        gmail._last_message_page = None
    else:
        emails = gmail.list_inbox(last=10 if last is None else last, unread=unread)
    if not emails:
        _print_listing(gmail, [], "Gmail")
        scope = "unread " if unread else ""
        console.print(f"\n[cyan]Gmail inbox:[/cyan] no {scope}emails\n")
        print_tip("Search mail: co gmail search <query>")
        return
    _print_listing(gmail, emails, f"📬 Gmail — {resolve_provider_credentials('google').get('EMAIL') or ''}")


def _resolve_email_id(gmail, email_id: str, listing: str | None = None) -> str:
    number = email_id.removeprefix('#')
    if not (number.isascii() and number.isdigit() and len(number) < 5):
        return email_id
    return resolve_reference(INBOX_CACHE.parent / "gmail-listings", email_id,
                             gmail.get_account_email(), "messages", listing)


@google_errors("co gmail inbox")
def handle_gmail_read(email_id: str, mark_read: bool = False, *, listing: str | None = None, thread: bool = False):
    """Show one Gmail message, or its whole conversation; mark it read only with explicit opt-in."""
    gmail = _gmail()
    resolved = _resolve_email_id(gmail, email_id, listing)
    if not resolved:
        console.print(f"\nNo email #{email_id} in your last listing.", markup=False)
        print_tip("Refresh the listing: co gmail inbox")
        raise typer.Exit(1)

    if thread:
        shown = [(message["id"], gmail._message_text(message)) for message in gmail._thread_messages(resolved)]
    else:
        shown = [(resolved, gmail.get_email_body(resolved))]
    with_files = []
    for number, (message_id, text) in enumerate(shown, 1):
        header, _, content = text.partition("\n--- Email Body ---\n")
        console.print()
        console.print(Panel.fit(re.sub(r"^(\w+:)", r"[cyan]\1[/cyan]", escape(header), flags=re.MULTILINE),
                                title=f"✉️  Email {number} of {len(shown)}: {message_id}" if thread else f"✉️  Email {email_id}",
                                border_style="cyan"))
        console.print()
        console.print(content.strip() or "[dim](empty body)[/dim]", markup=False, highlight=False, soft_wrap=True)
        if "\nAttachments: " in header:
            with_files.append(message_id)

    marked = "Unread state unchanged. "
    if mark_read:
        scopes = resolve_provider_credentials("google").scopes
        if scopes and not scopes.intersection({"gmail.modify", "https://mail.google.com/"}):
            print_tip("Not marked read: gmail.modify permission missing.\nNext: co auth google")
            raise typer.Exit(1)
        for message_id, _ in shown:
            gmail.mark_read(message_id)
        marked = "Marked read. "
    for message_id in with_files:
        print_tip(f"\nSave the attachments: co gmail download {message_id} --all --to .")
    print_tip(f"\n{marked}Reply with: co gmail reply {shown[-1][0]} <message>")


@google_errors("co gmail sent")
def handle_gmail_reply(email_id: str, message: str, *, listing: str | None = None, cc: str = None,
                       bcc: str = None, attachments: list = None, reply_all: bool = False, draft: bool = False,
                       at: str = None):
    """Reply in the email's thread; --draft saves it there unsent, --at sends it there later. A message of '-' reads stdin."""
    due = _due(at, "co gmail reply", draft)
    if message == "-":
        message = sys.stdin.read()
    if attachments:
        _check_attachments(attachments)

    gmail = _gmail(send=True) if due else _gmail(require_draft_write=draft)
    resolved = _resolve_email_id(gmail, email_id, listing)
    if not resolved:
        console.print(f"\nNo email #{email_id} in your last listing.", markup=False)
        print_tip("Refresh the listing: co gmail inbox")
        raise typer.Exit(1)

    # Only what was asked for reaches the tool, so a plain reply stays the plain call it was.
    options = {key: value for key, value in dict(cc=cc, bcc=bcc, attachments=attachments,
                                                 reply_all=reply_all).items() if value}
    if draft:
        saved = _draft_call(lambda: gmail.reply(resolved, message, draft=True, **options),
                            f"co gmail reply {email_id} <message> --draft")
        _print_saved_draft(f"Reply saved as a draft[/green] in the thread of email {email_id}", saved)
        return
    if due:
        from ...useful_tools import gmail_scheduled

        return _print_scheduled(gmail_scheduled.schedule_reply(gmail, resolved, message, due, **options))

    gmail.reply(resolved, message, **options)
    console.print(f"\n[green]✓ Replied[/green] to email {email_id}\n")
    print_tip("Check sent mail: co gmail sent")


def _print_saved_draft(done: str, saved: dict) -> None:
    console.print(f"\n[green]✓ {done}: {saved['id']}")
    console.print(f"  To: {saved['to']}" + (f"  Cc: {saved['cc']}" if saved['cc'] else ""), markup=False)
    if saved['attachments']:
        console.print("  Attached: " + ", ".join(item['name'] for item in saved['attachments']), markup=False)
    print_tip(f"Review it, then send: co gmail draft review {saved['id']}  ·  co gmail draft send {saved['id']}")


@google_errors("co gmail sent")
def handle_gmail_forward(email_id: str, to: str, message: str = "", *, listing: str | None = None, cc: str = None,
                         bcc: str = None, attachments: list = None, draft: bool = False):
    """Forward an email with its attachments; --draft saves it unsent. A message of '-' reads stdin."""
    if message == "-":
        message = sys.stdin.read()
    if attachments:
        _check_attachments(attachments)

    gmail = _gmail(require_draft_write=draft)
    forward = partial(gmail.forward, _resolve_email_id(gmail, email_id, listing), to, message,
                      cc=cc, bcc=bcc, attachments=attachments)
    if draft:
        saved = _draft_call(lambda: forward(draft=True), f"co gmail forward {email_id} {to} --draft")
        _print_saved_draft(f"Forward saved as a draft[/green] in the thread of email {email_id}", saved)
        return
    console.print(f"\n[green]✓[/green] {escape(forward())}\n", highlight=False, soft_wrap=True)
    print_tip("Check sent mail: co gmail sent")


def _check_attachments(attachments: list):
    """Precheck paths before base64-encoding megabytes. Exits 1 on bad input.

    Mirrors the Outlook precheck deliberately, including doing it here rather
    than in the tool: a missing file should cost a message, not a traceback
    after the encode. Each service has its own limit, so neither borrows the
    other's number.
    """
    from ...useful_tools.gmail import GMAIL_ATTACHMENT_LIMIT

    paths = [Path(p).expanduser() for p in attachments]
    for given, path in zip(attachments, paths):
        if not path.is_file():
            console.print(f"\n❌ [bold red]Attachment not found:[/bold red] {escape(given)}\n")
            print_tip("Check attachment syntax: co gmail send --help")
            raise typer.Exit(1)
    if sum(p.stat().st_size for p in paths) > GMAIL_ATTACHMENT_LIMIT:
        console.print("\n❌ [bold red]Attachments exceed Gmail's 25MB send limit.[/bold red]\n")
        print_tip("Prepare a Drive link instead: co gmail draft create <to> <subject> <message>")
        raise typer.Exit(1)


@google_errors("co gmail sent")
def handle_gmail_send(to: str, subject: str, message: str, cc: str = None,
                      bcc: str = None, attachments: list = None, at: str = None, draft: bool = False):
    """Send an email from the connected Gmail account, or save it unsent with --draft. A message of '-' reads the body from stdin."""
    due = _due(at, "co gmail send", draft)
    if message == "-":
        message = sys.stdin.read()

    if attachments:
        _check_attachments(attachments)

    if draft:
        gmail = _gmail(require_draft_write=True)
        saved = _draft_call(lambda: gmail.create_draft(to, subject, message, cc=cc, bcc=bcc, attachments=attachments),
                            "co gmail send <to> <subject> <message> --draft")
        _print_saved_draft("Email saved as a draft[/green]", saved)
        return

    gmail = _gmail(send=True)
    if due:
        from ...useful_tools import gmail_scheduled

        return _print_scheduled(gmail_scheduled.schedule(gmail, to, subject, message, due, cc=cc, bcc=bcc,
                                                         attachments=attachments))
    gmail.send(to, subject, message, cc=cc, bcc=bcc, attachments=attachments)

    console.print(f"\n[green]✓ Sent[/green] to [cyan]{escape(to)}[/cyan]")
    console.print(f"  From: {resolve_provider_credentials('google').get('EMAIL') or ''}")
    scopes = resolve_provider_credentials("google").scopes
    if "gmail.send" in scopes and not scopes.intersection({"gmail.readonly", "gmail.modify", "https://mail.google.com/"}):
        print_tip("Next: co gmail send --help")
    else:
        print_tip("Check sent mail: co gmail sent")


def _due(at: str | None, command: str, draft: bool) -> str | None:
    """When --at says to send, in UTC. Exits 1 on a time that is past or unreadable, or beside --draft."""
    from datetime import datetime, timezone
    from .outlook_commands import _parse_send_at, _refuse_draft_at

    _refuse_draft_at(draft, at)
    if not at:
        return None
    due = _parse_send_at(at, command)
    if datetime.fromisoformat(due.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
        console.print(f"\n❌ [bold red]--at {at} is in the past.[/bold red] Send now without --at.\n")
        raise typer.Exit(1)
    return due


def _print_scheduled(job: dict) -> None:
    """Start the sender and say where the message waits (#934).

    Gmail's API has no scheduled send, so co keeps the message and a
    background sender on this computer sends it. Say so: Gmail itself is not
    holding it, and a computer that is asleep sends late.
    """
    _start_sender()
    console.print(f"\n[green]✓ Scheduled[/green] to [cyan]{escape(job['to'])}[/cyan] for [bold]{job['due']}[/bold] (id {job['id']})")
    console.print("  This computer sends it, not Gmail: if it is asleep or off at that time, "
                  "the email goes out when co runs again, late.")
    print_tip("Next: co gmail scheduled")


def _start_sender() -> None:
    """Start the background sender unless one is running (it exits when nothing is left)."""
    import subprocess
    from ...environment import explicit_env_file
    from ...useful_tools import gmail_scheduled

    if gmail_scheduled.sender_running():
        return
    # Not a co command: a command only co itself should run would be a hidden
    # one, and co hides nothing (test_nothing_is_hidden). The module runs it.
    argv = [sys.executable, "-m", "connectonion.useful_tools.gmail_scheduled"]
    env_file = explicit_env_file()
    if env_file is not None:
        argv += ["--env-file", str(env_file)]
    folder = gmail_scheduled.directory()
    kwargs = {"stdin": subprocess.DEVNULL, "stderr": subprocess.STDOUT, "cwd": str(folder),
              "env": dict(os.environ, PYTHONIOENCODING="utf-8")}
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:  # pragma: no cover - Windows only
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
    with (folder / "sender.log").open("ab") as log:
        subprocess.Popen(argv, stdout=log, **kwargs)


def handle_gmail_scheduled():
    """List scheduled Gmail sends, and start the sender again if it stopped."""
    from ...useful_tools import gmail_scheduled

    jobs = [job for job in gmail_scheduled.jobs() if job["state"] in ("pending", "sending", "stuck", "failed")]
    if not jobs:
        console.print("\n[cyan]No scheduled Gmail sends.[/cyan]\n")
        print_tip("Schedule one: co gmail send you@example.com \"Subject\" \"Body\" --at +2h")
        return
    if any(job["state"] == "pending" for job in jobs) and not gmail_scheduled.sender_running():
        _start_sender()
        console.print("[yellow]The sender had stopped (the computer may have restarted); started it again. "
                      "Anything overdue goes out now.[/yellow]")
    table = Table(title="Gmail scheduled sends", show_header=True, header_style="bold cyan")
    for column in ("id", "To", "Subject", "Due (UTC)", "State"):
        table.add_column(column)
    words = {"pending": "waiting", "sending": "sending now", "failed": "not sent",
             "stuck": "may have been sent: check co gmail sent"}
    for job in jobs:
        state = words[job["state"]] + (f" ({job['error']})" if job.get("error") else "")
        table.add_row(job["id"], escape(job["to"]), escape(job["subject"]), job["due"], escape(state))
    console.print(table)
    print_tip(f"Take one back before it goes: co gmail cancel {jobs[0]['id']}")


def handle_gmail_cancel(job_id: str):
    """Cancel a scheduled Gmail send before it goes out."""
    from ...useful_tools import gmail_scheduled

    try:
        record = gmail_scheduled.cancel(job_id)
    except LookupError:
        console.print(f"\n❌ [bold red]No scheduled email {escape(job_id)}.[/bold red]\n")
        print_tip("Next: co gmail scheduled")
        raise typer.Exit(1)
    except RuntimeError as error:
        console.print(f"\n❌ [bold red]Too late to cancel {job_id}: {escape(str(error))}.[/bold red]\n")
        print_tip("Next: co gmail sent")
        raise typer.Exit(1)
    console.print(f"\n[green]✓ Cancelled[/green] the email to [cyan]{escape(record['to'])}[/cyan] due {record['due']}; "
                  "it will not be sent.")
    print_tip("Next: co gmail scheduled")


def run_scheduled_sender(env_file=None):
    """The background sender process: send what is due, then exit when nothing is left."""
    from ...environment import select_env_file
    from ...useful_tools import gmail_scheduled

    select_env_file(Path(env_file) if env_file else None)
    gmail_scheduled.run_sender(_gmail)


@google_errors("co gmail sent")
def handle_gmail_sent(last: int = 10):
    """List recently sent Gmail emails."""
    gmail = _gmail()
    emails = gmail.list_search("in:sent", max_results=last, recipients=True)
    _print_listing(gmail, emails, "Gmail sent", sent=True)
    if not emails:
        print_tip("No sent mail returned. Next: co gmail inbox")


@google_errors("co gmail inbox")
def handle_gmail_search(query: str, last: int = 10):
    """Search Gmail and list matches with the same numbering contract as the inbox."""
    gmail = _gmail()
    emails = gmail.list_search(query, max_results=last)
    if not emails:
        _print_listing(gmail, [], "Gmail")
        console.print(f"\n[cyan]Search:[/cyan] no emails matching [bold]{escape(query)}[/bold]\n")
        print_tip("Show recent mail: co gmail inbox")
        return
    _print_listing(gmail, emails, f"🔎 Gmail — {query}")


# === Draft attachment workflow ===

def _resolve_draft_id(gmail, draft_id: str, listing: str | None = None) -> str:
    number = draft_id.removeprefix('#')
    if not (number.isascii() and number.isdigit() and len(number) < 5):
        return draft_id
    return resolve_reference(DRAFT_CACHE.parent / "gmail-listings", draft_id,
                             gmail.get_account_email(), "drafts", listing)


def _draft_call(action, retry_command: str):
    """Run one draft API operation and turn provider failures into fix-it output."""
    from googleapiclient.errors import HttpError

    try:
        return action()
    except HttpError as exc:
        if google_refusal(exc):
            raise    # google_errors says why
        status = getattr(exc.resp, "status", None)
        if status in (401, 403):
            cause = "Google rejected the Gmail/Drive permission."
            retry_command = "co auth google"
        elif status == 404:
            cause = "Gmail draft or Drive file was not found."
            retry_command = "co gmail draft list"
        else:
            suffix = f" (HTTP {status})" if status else ""
            cause = f"Google could not complete the draft request{suffix}."
        console.print(f"\n❌ {cause}", markup=False, highlight=False)
        print_tip(f"Retry with: {retry_command}\n")
        raise typer.Exit(1) from None
    except (FileNotFoundError, PermissionError, ValueError) as exc:
        from ...provider_credentials import ProviderCredentialError
        if isinstance(exc, ProviderCredentialError):
            raise
        # These messages are generated locally by the bounded attachment and
        # OAuth checks. Provider response bodies (which can carry secrets) are
        # never printed.
        console.print(f"\n❌ {exc}", markup=False, highlight=False)
        print_tip(f"Retry with: {retry_command}\n")
        raise typer.Exit(1) from None


def _print_draft_list(gmail, drafts: list) -> None:
    _print_page_status(gmail, "_last_draft_page", len(drafts))
    token = save_listing(DRAFT_CACHE.parent / "gmail-listings", gmail.get_account_email(),
                         "drafts", [draft["id"] for draft in drafts])
    print(f"Listing: {token} (expires in 15 minutes; use --listing {token} with a row number)")
    if not drafts:
        return
    next_id = drafts[0]["id"]
    if not console.is_terminal:
        for i, draft in enumerate(drafts, 1):
            print(
                f"{i}.\t{draft['to']}\t{draft['subject']}\t"
                f"{draft['attachments']}\t{draft['id']}"
            )
        print_tip(f"Preview one with: co gmail draft preview {next_id}")
        return

    table = Table(title=f"📝 Gmail drafts — {resolve_provider_credentials('google').get('EMAIL') or ''}")
    table.add_column("#", justify="right")
    table.add_column("To", max_width=30, no_wrap=True)
    table.add_column("Subject", overflow="ellipsis", no_wrap=True)
    table.add_column("Files", justify="right")
    for i, draft in enumerate(drafts, 1):
        table.add_row(str(i), escape(draft["to"] or "-"), escape(draft["subject"] or "(no subject)"),
                      str(draft["attachments"]))
    console.print()
    console.print(table)
    print_tip(f"Preview one with: co gmail draft preview {next_id}")


def _print_draft_preview(draft: dict, tip: bool = True) -> None:
    console.print()
    console.print(f"Draft: {draft['id']}", markup=False, highlight=False)
    console.print(f"To: {draft['to'] or '-'}", markup=False, highlight=False)
    if draft.get("cc"):
        console.print(f"Cc: {draft['cc']}", markup=False, highlight=False)
    if draft.get("bcc"):
        console.print(f"Bcc: {draft['bcc']}", markup=False, highlight=False)
    console.print(f"Subject: {draft['subject'] or '(no subject)'}", markup=False, highlight=False)
    console.print("\n--- Body ---", markup=False)
    console.print(draft["body"] or "(empty body)", markup=False, highlight=False)
    console.print("\n--- Attachments ---", markup=False)
    items = draft.get("items", draft["attachments"])
    if items:
        for i, item in enumerate(items, 1):
            console.print(
                f"{i}. {item['name']} ({item['type']}, {item['size']} bytes)",
                markup=False,
                highlight=False,
            )
            if item.get("source"):
                console.print(f"   Source: {item['source']}", markup=False)
            for key in ("drive_file_id", "link", "export_type", "sharing"):
                if item.get(key):
                    console.print(f"   {key}: {item[key]}", markup=False)
        console.print(f"Total file bytes: {draft['attachment_size']}", markup=False)
    else:
        console.print("(none)", markup=False)
    if tip:
        print_tip(f"\nReview before sending: [bold]co gmail draft review {draft['id']}[/bold]\n")


def _draft_id_or_exit(gmail, draft_id: str, listing: str | None = None) -> str:
    resolved = _resolve_draft_id(gmail, draft_id, listing)
    if not resolved:
        console.print(f"\n❌ [bold red]No draft #{draft_id} in your last listing.[/bold red]")
        print_tip("List drafts: [bold]co gmail draft list[/bold]\n")
        raise typer.Exit(1)
    return resolved


@google_errors("co gmail draft list")
def handle_gmail_draft_list(last: int = 20):
    gmail = _gmail()
    drafts = _draft_call(lambda: gmail.list_drafts(last=last), "co gmail draft list")
    if not drafts:
        _print_draft_list(gmail, [])
        console.print("\nGmail drafts: none")
        print_tip("Create one with: [bold]co gmail draft create <to> <subject> <message>[/bold]\n")
        return
    _print_draft_list(gmail, drafts)


@google_errors("co gmail draft list")
def handle_gmail_draft_create(to: str, subject: str, message: str, cc: str = None,
                              bcc: str = None):
    if message == "-":
        message = sys.stdin.read()
    gmail = _gmail(require_draft_write=True)
    draft = _draft_call(
        lambda: gmail.create_draft(to, subject, message, cc=cc, bcc=bcc),
        "co gmail draft create <to> <subject> <message>",
    )
    console.print(f"\n[green]✓ Draft created[/green] {draft['id']}")
    print_tip(f"Attach a local file: [bold]co gmail draft attach {draft['id']} <path>[/bold]\n")


def _matching_drive(gmail):
    from .gdrive_commands import _gdrive
    drive = _gdrive()
    if drive.get_account_email().casefold() != gmail.get_account_email().casefold():
        from ...provider_credentials import ProviderCredentialError
        raise ProviderCredentialError("account_changed", "Drive and Gmail accounts differ; reconnect the selected Google account.", "co auth google")
    return drive


def _drive_source(item: dict) -> dict:
    return {"source":"drive_attachment", "drive_file_id":item["id"],
            **{key:item[key] for key in ("link", "export_type", "original_type") if item.get(key)}}


@google_errors("co gmail draft list")
def handle_gmail_draft_attach(draft_id: str, source: str, drive: bool = False,
                              link: bool = False, *, listing: str | None = None, drive_listing: str | None = None):
    if link and not drive:
        console.print("\n❌ [bold red]--link requires --drive.[/bold red]")
        print_tip(f"Retry with: [bold]co gmail draft attach {draft_id} <Drive file # or id> --drive --link[/bold]\n")
        raise typer.Exit(1)

    gmail = _gmail(require_draft_write=True)
    resolved = _draft_id_or_exit(gmail, draft_id, listing)
    if drive:
        from .gdrive_commands import _resolve_file_id

        drive_client = _matching_drive(gmail)
        file_id = _resolve_file_id(source, drive_client, drive_listing)
        if not file_id:
            console.print(f"\n❌ [bold red]No Drive file #{source} in your last listing.[/bold red]")
            print_tip("List Drive files: [bold]co gdrive[/bold]\n")
            raise typer.Exit(1)
        if link:
            item = _draft_call(lambda: drive_client.get_info(file_id), "co gdrive")
            if not item["link"]:
                console.print("\n❌ [bold red]Drive returned no web link for this file.[/bold red]")
                print_tip(f"Attach its bytes: [bold]co gmail draft attach {draft_id} {source} --drive[/bold]\n")
                raise typer.Exit(1)
            updated = _draft_call(
                lambda: gmail._add_managed_draft_link(resolved, item),
                f"co gmail draft attach {draft_id} {source} --drive --link",
            )
        else:
            budget = gmail._draft_attachment_budget(resolved)
            item = _draft_call(
                lambda: drive_client._read_file(file_id, max_bytes=budget),
                f"co gmail draft attach {draft_id} {source} --drive",
            )
            updated = _draft_call(
                lambda: gmail._add_draft_attachment(
                    resolved, item["name"], item["type"], item["data"], source=_drive_source(item)
                ),
                f"co gmail draft attach {draft_id} {source} --drive",
            )
    else:
        updated = _draft_call(
            lambda: gmail.add_draft_attachment(resolved, source),
            f"co gmail draft attach {draft_id} <path that exists>",
        )

    action = "Drive link added" if link else "Attachment staged"
    console.print(f"\n[green]✓ {action}[/green]")
    print_tip(f"Preview it: [bold]co gmail draft preview {updated['id']}[/bold]\n")


@google_errors("co gmail draft list")
def handle_gmail_draft_remove(draft_id: str, attachment: int, *, listing: str | None = None):
    gmail = _gmail(require_draft_write=True)
    resolved = _draft_id_or_exit(gmail, draft_id, listing)
    updated = _draft_call(
        lambda: gmail.remove_draft_attachment(resolved, attachment),
        f"co gmail draft preview {resolved}",
    )
    console.print(f"\n[green]✓ Attachment removed[/green]")
    print_tip(f"Preview it: [bold]co gmail draft preview {updated['id']}[/bold]\n")


@google_errors("co gmail draft list")
def handle_gmail_draft_replace(draft_id: str, attachment: int, source: str,
                               drive: bool = False, link: bool = False, *, listing: str | None = None, drive_listing: str | None = None):
    if link and not drive:
        console.print("Error: --link requires --drive.")
        print_tip("Next: co gmail draft replace --help")
        raise typer.Exit(1)
    gmail = _gmail(require_draft_write=True)
    resolved = _draft_id_or_exit(gmail, draft_id, listing)
    if drive:
        from .gdrive_commands import _resolve_file_id

        drive_client = _matching_drive(gmail)
        file_id = _resolve_file_id(source, drive_client, drive_listing)
        if not file_id:
            console.print(f"\n❌ [bold red]No Drive file #{source} in your last listing.[/bold red]")
            print_tip("List Drive files: [bold]co gdrive[/bold]\n")
            raise typer.Exit(1)
        budget = gmail._draft_attachment_budget(resolved, replacing=attachment) if not link else 0
        item = _draft_call(
            lambda: drive_client.get_info(file_id) if link else drive_client._read_file(file_id, max_bytes=budget),
            f"co gdrive info {file_id}",
        )
        updated = _draft_call(
            lambda: gmail._replace_draft_link(resolved, attachment, item) if link else gmail._replace_draft_attachment(
                resolved, attachment, item["name"], item["type"], item["data"], source=_drive_source(item)
            ),
            f"co gmail draft review {resolved}",
        )
    else:
        updated = _draft_call(
            lambda: gmail.replace_draft_attachment(resolved, attachment, source),
            f"co gmail draft replace {draft_id} {attachment} <path that exists>",
        )
    console.print("\n[green]✓ Attachment replaced[/green]")
    print_tip(f"Preview it: [bold]co gmail draft preview {updated['id']}[/bold]\n")


@google_errors("co gmail draft list")
def handle_gmail_draft_preview(draft_id: str, *, listing: str | None = None):
    gmail = _gmail()
    resolved = _draft_id_or_exit(gmail, draft_id, listing)
    draft = _draft_call(lambda: gmail.get_draft(resolved), "co gmail draft list")
    _print_draft_preview(draft)


def _print_review(review, *, tip: bool = True) -> None:
    manifest = review.manifest
    _print_draft_preview(manifest, tip=False)
    print(f"Account: {manifest['account']}\nFrom: {manifest['from']}")
    print(f"Body SHA-256: {manifest['body_sha256']}")
    print(f"MIME bytes: {manifest['mime_size']} / {manifest['mime_limit']}; encoded bytes: {manifest['encoded_size']}")
    print(f"Attachment limit: {manifest['attachment_limit']} bytes")
    for warning in manifest['warnings']:
        print(f'Warning: {warning}')
    print(f'Review token: {review.token}')
    if tip:
        import shlex
        print_tip(f'Next: co gmail draft send {shlex.quote(manifest["id"])} --confirm {review.token}')


@google_errors("co gmail draft list")
def handle_gmail_draft_review(draft_id: str, *, listing: str | None = None):
    from .gmail_draft_review import prepare_review
    gmail = _gmail()
    resolved = _draft_id_or_exit(gmail, draft_id, listing)
    _print_review(prepare_review(gmail, resolved))


@google_errors("co gmail sent")
def handle_gmail_draft_send(draft_id: str, *, listing: str | None = None, confirm: str | None = None):
    from .gmail_draft_review import prepare_review, send_reviewed, DraftReviewError
    gmail = _gmail()
    resolved = _draft_id_or_exit(gmail, draft_id, listing)
    if confirm is None:
        review = prepare_review(gmail, resolved)
        _print_review(review, tip=False)
        if not console.is_terminal or not sys.stdin.isatty():
            raise DraftReviewError('confirmation_required', 'Not sent. Non-interactive send requires a reviewed --confirm token.',
                                   f'co gmail draft review {resolved}')
        try:
            confirmed = typer.confirm("\nSend exactly this reviewed Gmail message?", default=False)
        except (typer.Abort, KeyboardInterrupt, EOFError):
            confirmed = False
        if not confirmed:
            console.print("\n[yellow]Not sent; the Gmail draft was kept.[/yellow]")
            print_tip(f"Review again: co gmail draft review {resolved}")
            raise typer.Exit(1)
        confirm = review.token
    sent = send_reviewed(gmail, resolved, confirm)
    console.print(f"\n[green]✓ Sent[/green] Gmail message {sent.get('id', '')}")
    print_tip("List sent mail: [bold]co gmail sent[/bold]\n")

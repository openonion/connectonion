"""
Purpose: CLI for `co gmail contact add | list | search`, the Google counterpart of `co outlook contact` (#813)
LLM-Note:
  Dependencies: imports from [json, typer, rich, useful_tools/google_contacts.py, google_errors.py, command_tips.py] | imported by [cli/main.py] | tested by [tests/unit/test_google_contacts_commands.py, tests/e2e/cli/test_cli_gmail_contacts.py]
  Data flow: _contacts() checks the Google record and its scopes → GoogleContacts → table in a terminal, tab-separated rows when piped, or JSON with --json
  State/Effects: list and search only read; add saves one contact, or reports the one already saved with that address
  Integration: same Google sign-in as co gmail; output shape mirrors outlook_commands' contact handlers so agents learn one shape
  Errors: a missing sign-in or scope exits 1 with the reconnect command; provider errors go through google_errors
"""

import json

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .command_tips import print_tip
from .google_errors import google_errors

console = Console()

_READ = {"contacts", "contacts.readonly"}
_WRITE = {"contacts"}


def _contacts(needed: set[str]):
    """The GoogleContacts tool for the selected account, or exit 1 with the reconnect command."""
    from ...environment import load_environment
    load_environment()
    from ...provider_credentials import resolve_provider_credentials
    record = resolve_provider_credentials("google")
    if not (record.get("ACCESS_TOKEN") or record.get("REFRESH_TOKEN")):
        console.print("\n❌ [bold red]Google account not connected[/bold red]")
        print(f"Next: {record.auth_command}")
        raise typer.Exit(1)
    scopes = record.scopes
    if scopes and not scopes.intersection(needed):
        console.print("\n❌ [bold red]Google Contacts permission missing[/bold red]")
        console.print(f"\n[cyan]This needs {' or '.join(sorted(needed))}. Reconnect Google to grant it:[/cyan]")
        print(f"Next: {record.auth_command}")
        raise typer.Exit(1)
    from ...useful_tools.google_contacts import GoogleContacts
    return GoogleContacts()


def _print_contacts(contacts: list, title: str, json_output: bool) -> None:
    """A table in a terminal; name, email, id and source tab-separated when piped; JSON with --json."""
    if json_output:
        print(json.dumps({"contacts": contacts}, ensure_ascii=False, indent=2))
        return
    if not console.is_terminal:
        # Plain print: Rich turns tabs into spaces, which breaks cut -f.
        for contact in contacts:
            print(f"{contact['name']}\t{contact['email']}\t{contact['id']}\t{contact['source']}")
        print_tip('Next: co gmail send <email from this listing> "<subject>" "<message>"')
        return
    table = Table(title=escape(title), show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right")
    table.add_column("Name", max_width=36, no_wrap=True)
    table.add_column("Email", max_width=48, no_wrap=True)
    if any(contact["source"] == "other" for contact in contacts):
        table.add_column("From")
        for index, contact in enumerate(contacts, 1):
            source = "saved" if contact["source"] == "saved" else "wrote to"
            table.add_row(str(index), escape(contact["name"] or "-"), escape(contact["email"] or "-"), source)
    else:
        for index, contact in enumerate(contacts, 1):
            table.add_row(str(index), escape(contact["name"] or "-"), escape(contact["email"] or "-"))
    console.print()
    console.print(table)
    print_tip('Next: co gmail send <email from this listing> "<subject>" "<message>"')


@google_errors("co gmail contact list")
def handle_gmail_contact_add(name: str, email: str, json_output: bool = False):
    """Save a Google contact; an address already saved is reported, not duplicated."""
    contact = _contacts(_WRITE).add_contact(name, email)
    if json_output:
        print(json.dumps(contact, ensure_ascii=False, indent=2))
        return
    if contact["created"]:
        console.print(f"\n[green]✓ Saved contact[/green] [bold]{escape(contact['name'] or name)}[/bold] "
                      f"<[cyan]{escape(contact['email'] or email)}[/cyan]>\n")
    else:
        console.print(f"\n[cyan]Already saved:[/cyan] [bold]{escape(contact['name'] or '-')}[/bold] "
                      f"<[cyan]{escape(contact['email'])}[/cyan]>. Nothing changed.\n")
    print_tip(f"Next: co gmail contact search {email}")


@google_errors("co gmail contact list")
def handle_gmail_contact_list(last: int = 25, json_output: bool = False):
    """List saved Google contacts. Read-only."""
    contacts = _contacts(_READ).list_contacts(max_results=last)
    if not contacts and not json_output:
        console.print("\n[cyan]Google contacts:[/cyan] none saved\n")
        print_tip("Next: co gmail contact search <name or email>  (also finds people you wrote to)")
        return
    _print_contacts(contacts, "👥 Google contacts", json_output)


@google_errors("co gmail contact list")
def handle_gmail_contact_search(query: str, last: int = 25, json_output: bool = False):
    """Search saved contacts, then people you wrote to, by name or email. Read-only."""
    contacts = _contacts(_READ).search_contacts(query, max_results=last)
    if not contacts and not json_output:
        console.print(f"\n[cyan]Contact search:[/cyan] no contacts matching [bold]{escape(query)}[/bold]")
        print_tip(f'Next: co gmail search "{query}"')
        return
    _print_contacts(contacts, f"🔎 Google contacts — {query}", json_output)

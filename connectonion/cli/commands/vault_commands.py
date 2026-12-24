"""co vault: an agent signs in with the owner's password and never sees it. Experimental.

LLM-Note:
  Dependencies: imports from [typer, cli/style.py, cli/typer_groups.py, command_tips.py, vault/entries.py | lazy: browser_agent/client.py (_request, VAULT_VERB)] | imported by [cli/main.py] | tested by [tests/unit/test_vault_commands.py]
  Data flow: find → entries.find() → one line per entry | fill → the browser daemon's vault-fill verb (vault_fill.py), which asks the owner and types → its text
  State/Effects: find reads the REM Keys pages, never the Keychain | fill changes one browser tab, after the owner's yes on this Mac's screen
  Errors: message and Next: on stderr | exit 0 signed in, 1 no or failed, 2 usage, 3 no answer yet
"""

import json
import shlex
import sys

import typer

from .. import style
from ..typer_groups import _OneSuggestion
from .command_tips import mark_next_step_named, print_tip, selected_tip

SHOWN = 20
NOT_ANSWERED = 8  # vault_fill.NOT_ANSWERED

vault_app = typer.Typer(
    cls=_OneSuggestion,
    help="Experimental: sign in to a site with a password saved on the REM Keys page. The owner says yes on this "
         "Mac's screen each time, co fills it in, and the agent never sees it. find is Read-only; fill Changes one "
         "browser tab. macOS only.",
    epilog="Example:  co vault find acme  |  "
           'co vault fill acme-mira -t billing --for "download the December invoice"',
    invoke_without_command=True)


def _fail(message: str, code: int = 1) -> None:
    style.console(stderr=True).print(style.markup(selected_tip(message)), emoji=False, soft_wrap=True)
    if "Next:" in message:
        mark_next_step_named()
    raise typer.Exit(code)


@vault_app.callback()
def _vault(ctx: typer.Context):
    if ctx.invoked_subcommand is None:
        print(ctx.get_help())
        raise typer.Exit()


@vault_app.command("find", epilog="Example:  co vault find acme  |  co vault find acme mira --json")
def find(
    words: list[str] = typer.Argument(None, help="Words in the site, account or name; omitted means every entry"),
    json_output: bool = typer.Option(False, "--json", help="Print every match as JSON"),
):
    """List saved entries by name, account and site, never a password. Read-only."""
    from ...vault import entries, site
    try:
        found = entries.find(" ".join(words or []))
    except entries.VaultError as error:
        _fail(str(error))
    rows = [{"name": e.name, "account": e.account, "site": site.host(e.link)} for e in found]
    if json_output:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    if not rows:
        print("No entry matches." if words else "Nothing is saved on the Keys page yet.")
        print_tip("Next: co vault find" if words else "Next: co rem open")
        return
    _print(rows)


def _print(rows: list) -> None:
    wide = {field: max(len(row[field] or "-") for row in rows[:SHOWN]) for field in ("name", "account")}
    for row in rows[:SHOWN]:
        print(f"{row['name'].ljust(wide['name'])}  {(row['account'] or '-').ljust(wide['account'])}  "
              f"{row['site'] or '(no site saved, fill cannot use it)'}")
    if len(rows) > SHOWN:
        print(f"{len(rows) - SHOWN} more. Add a word to narrow it down.")
    usable = next((row["name"] for row in rows if row["site"]), "<name>")
    print_tip(f'Next: co vault fill {usable} -t <tab> --for "<why>"')


@vault_app.command("fill", epilog='Example:  co vault fill acme-mira -t billing --for "download the December invoice"')
def fill(
    name: str = typer.Argument(..., help="The entry, as co vault find prints it"),
    tab: str = typer.Option(..., "-t", "--tab", help="Your browser tab, open on the site's sign-in page"),
    why: str = typer.Option(..., "--for", help="What you need it for; the owner reads this"),
):
    """Sign in on your browser tab with one entry, after the owner's yes on this Mac's screen. Changes that tab. One yes is one sign-in. Exit code: 0 submitted, 1 no or failed, 2 usage, 3 no answer yet."""
    if sys.platform != "darwin":
        _fail("co vault fill works on a Mac only so far: the passwords are in the macOS Keychain.")
    from ..browser_agent import client, transport
    code, payload = client._request(shlex.join([client.VAULT_VERB, name, why]), tab=tab)
    note, payload = transport.split_note(payload)
    if note:
        print(note, file=sys.stderr)
    if code == 0:
        print(payload)
        print_tip(f"Next: co browser -t {shlex.quote(tab)} get_text")
        return
    _fail(payload, {NOT_ANSWERED: 3, 2: 2}.get(code, 1))

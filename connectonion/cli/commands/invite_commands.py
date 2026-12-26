"""
Purpose: Invite one person at a level: make a one-time code, list the ones nobody used yet, take one back
LLM-Note:
  Dependencies: imports from [typer, rich, network.trust.invites, project] | imported by [cli/main.py via `co trust invite`] | tested by [tests/unit/test_invites.py]
  Data flow: make: invites.mint → the code, printed once | list: invites.waiting | remove: invites.remove
  State/Effects: writes <co_dir>/invites.db; the running Host reads it when a code comes in, so nothing needs a restart
  Errors: exit 1 for a level no invite grants, or a row that is not there
"""

import time

import typer
from rich.console import Console

from ...network.trust import invites
from ...project import project_co_dir
from .trust_commands import _print_targeted_tip

console = Console()

MEANS = {
    "contact": "may use this agent in their own chat",
    "whitelist": "may also have it act in your accounts, such as your mail",
}


def handle_invite(level: str, name: str, days: int, co_dir=None) -> None:
    level = level.strip().lower()
    if level not in invites.LEVELS:
        console.print(f"[red]✗ An invite grants {' or '.join(invites.LEVELS)}, not {level!r}.[/red] "
                      "An admin is added by address: co trust admin add <address>")
        raise typer.Exit(1)
    if days < 1:
        console.print("[red]✗ --days must be 1 or more.[/red]")
        raise typer.Exit(1)
    code = invites.mint(co_dir or project_co_dir(), level, name.strip(), days)
    console.print(code, markup=False)
    console.print(f"{'For ' + name.strip() + '. ' if name.strip() else ''}One person, once, within "
                  f"{days} day{'' if days == 1 else 's'}: {level}, who {MEANS[level]}. It is not shown again.",
                  markup=False, soft_wrap=True)
    _print_targeted_tip("Take it back: co trust invite list", co_dir)


def handle_invite_list(co_dir=None) -> None:
    rows = invites.waiting(co_dir or project_co_dir())
    if not rows:
        console.print("No invite is waiting.")
        _print_targeted_tip("Make one: co trust invite --level contact", co_dir)
        return
    for number, row in enumerate(rows, 1):
        until = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["until"]))
        console.print(f"{number}  {row['level']}  {row['name'] or '(no name)'}  until {until}", markup=False, soft_wrap=True)
    _print_targeted_tip("Take one back: co trust invite remove <row>", co_dir)


def handle_invite_remove(row: int, co_dir=None) -> None:
    rows = invites.waiting(co_dir or project_co_dir())
    if not 1 <= row <= len(rows):
        console.print(f"[red]✗ No invite in row {row}.[/red] `co trust invite list` shows them.")
        raise typer.Exit(1)
    invites.remove(co_dir or project_co_dir(), rows[row - 1]["id"])
    console.print(f"[green]✓[/green] That code no longer lets anyone in: {rows[row - 1]['name'] or rows[row - 1]['level']}")
    _print_targeted_tip("See who came in already: co trust list", co_dir)

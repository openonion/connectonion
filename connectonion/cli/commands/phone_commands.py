"""
Purpose: Pair the owner's phone with an agent, so it can answer what the agent asks
LLM-Note:
  Dependencies: imports from [typer, rich, network.host.phones, network.trust.tools, rem.pairing, terminal_qr] | imported by [cli/main.py via `co trust phone`] | tested by [tests/unit/test_phone_approvals.py]
  Data flow: pair: mint a one-time code → print it as a QR code → wait until the running Host has saved the phone | list: read phones.json | remove: delete one entry
  State/Effects: writes <co_dir>/phones/.state/remote-pair.json (pair) and <co_dir>/phones.json (remove); the Host reads both on every use, so nothing needs a restart
  Errors: exit 1 when no phone scanned the code in time or no phone matches
"""

import time

import typer
from rich.console import Console

from ...network.host import phones
from ...network.trust.tools import get_self_address
from ...project import project_co_dir
from .trust_commands import _print_targeted_tip

console = Console()


def _directory(co_dir):
    return co_dir or project_co_dir()


def pair_link(address: str, code: str) -> str:
    return f"openonion-auth://pair/{address}#{code}"


def handle_phone_pair(co_dir=None, wait: bool = True) -> None:
    from ...rem.pairing import PAIR_TTL, mint
    from ...terminal_qr import terminal_qr

    co_dir = _directory(co_dir)
    address = get_self_address(co_dir)
    if not address:
        console.print("[red]✗ This folder has no agent address yet.[/red] Run `co init` first, or use --global.")
        raise typer.Exit(1)
    before = {phone: entry["paired_at"] for phone, entry in phones.load(co_dir).items()}
    link = pair_link(address, mint(phones.pairing_root(co_dir)))
    print(terminal_qr(link, border=2), end="")
    console.print("Scan this with OpenOnion Auth on your phone. It works once, for "
                  f"{PAIR_TTL // 60} minutes. Keep the agent running.")
    console.print(link, markup=False, soft_wrap=True)
    if not wait:
        return
    deadline = time.monotonic() + PAIR_TTL
    while time.monotonic() < deadline:
        now = phones.load(co_dir)
        new = [entry for phone, entry in now.items() if before.get(phone) != entry["paired_at"]]
        if new:
            console.print(f"[green]✓[/green] Paired: {new[0]['name']}. "
                          f"The phone must show the same code: [bold]{phones.check_code(new[0]['approval_key'])}[/bold]")
            console.print("Not your phone? Remove it with `co trust phone remove`.")
            return
        time.sleep(0.5)
    console.print("No phone scanned the code in time. Run `co trust phone` again for a new one.")
    raise typer.Exit(1)


def handle_phone_list(co_dir=None) -> None:
    paired = phones.load(_directory(co_dir))
    if not paired:
        console.print("No phone is paired.")
        _print_targeted_tip("Pair one: co trust phone", co_dir)
        return
    for number, (address, entry) in enumerate(paired.items(), 1):
        day = time.strftime("%Y-%m-%d", time.localtime(entry["paired_at"]))
        console.print(f"{number}  {entry['name']}  code {phones.check_code(entry['approval_key'])}  "
                      f"paired {day}  {address}", markup=False, soft_wrap=True)
    _print_targeted_tip("Stop one from answering: co trust phone remove <row>", co_dir)


def handle_phone_remove(phone: str, co_dir=None) -> None:
    chosen, co_dir = co_dir, _directory(co_dir)
    paired = phones.load(co_dir)
    addresses = list(paired)
    if phone.isdigit() and 1 <= int(phone) <= len(addresses):
        found = [addresses[int(phone) - 1]]
    else:
        found = [a for a in addresses if len(phone) >= 4 and a.startswith(phone.lower())]
    if len(found) != 1:
        console.print(f"[red]✗ No single phone matches {phone!r}.[/red] `co trust phone list` shows them.")
        raise typer.Exit(1)
    phones.remove(co_dir, found[0])
    console.print(f"[green]✓[/green] Removed: {paired[found[0]]['name']}. It can't see or answer questions any more.")
    _print_targeted_tip("See who is left: co trust phone list", chosen)

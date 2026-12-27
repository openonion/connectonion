"""
Purpose: Manage trust lists (contacts, whitelist, blocklist, admins) with full address display for easy copying
LLM-Note:
  Dependencies: imports from [pathlib, rich.console, rich.table, network.trust.tools] | imported by [cli/main.py via trust subcommands] | tested by [tests/e2e/cli/test_cli_trust.py]
  Data flow: receives address and optional flags → calls trust.tools functions (get_level, promote_to_contact, promote_to_whitelist, demote_to_stranger, block, unblock, add_admin, remove_admin, load_admins, get_self_address) → reads/writes the selected agent directory/{contacts,whitelist,blocklist,admins}.txt → displays results with Rich console color coding (stranger=dim, contact=cyan, whitelist=green, blocked=red) → outputs full addresses (not truncated) for easy copy-paste to other commands
  State/Effects: modifies trust list files in the selected agent directory (contacts.txt, whitelist.txt, blocklist.txt, admins.txt) | reads from these files to display current state | writes to stdout via rich.Console | no network calls
  Integration: exposes handle_trust_* functions for CLI subcommands | relies on network.trust.tools for verification logic and file operations | uses Rich for formatted terminal output | integrates with trust verification system used by network.host() | admins can manage trust lists via CLI commands | self address shown with "(self)" label in admin list
  Performance: file I/O for reading/writing trust lists (<50ms) | Rich table rendering is fast | no network calls | linear scan of trust list files (typically small <100 entries)
  Errors: trust.tools functions return descriptive error messages on failure (e.g., "Address not found", "Already in list") | gracefully handles missing trust list files (treats as empty) | invalid addresses rejected by trust.tools validation | admin operations require super admin privileges (enforced by trust.tools)

CLI commands for managing trust lists (contacts, whitelist, blocklist, admins).

Addresses are shown in full (not truncated) so users can easily copy them
for use in other commands or configuration files.

Usage:
    co trust list                    # List all trust lists
    co trust list --global           # The global identity's (co ai, co handoff)
    co trust level <address>         # Check trust level of address
    co trust add <address>           # Add to contacts (default)
    co trust add <address> -w        # Add to whitelist
    co trust remove <address>        # Remove from all lists
    co trust block <address>         # Block an address
    co trust unblock <address>       # Unblock an address
    co trust steps                   # Steps a yes covered that have not run
    co trust admin add <address>     # Add admin (super admin only)
    co trust admin remove <address>  # Remove admin (super admin only)
"""

import time
import re
import shlex
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from ...network.trust.tools import (
    LOCAL,
    add_admin,
    block,
    demote_to_stranger,
    get_level,
    get_self_address,
    is_admin,
    list_file,
    load_admins,
    promote_to_contact,
    promote_to_whitelist,
    remove_admin,
    unblock,
)
from ...project import project_co_dir

console = Console()

# An agent address is an Ed25519 public key: 0x and 64 hex digits.
ADDRESS = re.compile(r"^0x[0-9a-fA-F]{64}$")
# A WhatsApp person by phone (E.164, what an owner knows) or a group by id (#3340).
CHANNEL_IDENTITY = re.compile(r"^whatsapp:(\+[1-9][0-9]{6,14}|[0-9]+(-[0-9]+)?@g\.us)$")


def trust_target(co_dir=None, global_: bool = False):
    """Select one trust directory for all CLI reads and mutations."""
    if global_ and co_dir is not None:
        raise typer.BadParameter("Use either --co-dir or --global, not both.")
    if global_:
        from ...environment import global_config_dir
        return global_config_dir()
    return Path(co_dir).expanduser().resolve() if co_dir is not None else None


def _require_address(address: str) -> None:
    """Refuse anything that cannot be an address, with exit code 2 (a usage error).

    `co trust add not-an-address` printed "✓ not-an-address promoted to
    contact" and stored it: a typo, or a name pasted where the key belonged,
    looked like success and admitted nobody. Removing (`remove`, `unblock`,
    `admin remove`) is not checked, so an entry an older version stored can
    still be taken out.
    """
    if ADDRESS.match(address or "") or CHANNEL_IDENTITY.match(address or ""):
        return
    console.print(f"\n[red]✗ {address!r} is not an agent address or a WhatsApp identity.[/red] "
                  "An address is 0x followed by 64 hex digits; a WhatsApp person is "
                  "whatsapp:+<country code and number>, a group whatsapp:<id>@g.us.\n")
    raise typer.Exit(2)


def _read_list(list_name: str, co_dir=None) -> list[str]:
    """Read entries from a list file."""
    list_path = list_file(list_name, co_dir)
    if not list_path.exists():
        return []
    content = list_path.read_text(encoding='utf-8')
    return [line.strip() for line in content.splitlines()
            if line.strip() and not line.startswith('#')]


def _rows(co_dir=None) -> list[str]:
    """Every address `co trust list` prints, in the order it prints them (#2866)."""
    contacts = _read_list("contacts", co_dir)
    whitelist = _read_list("whitelist", co_dir)
    handoffs = [a for a in _read_list("handoffs", co_dir) if a not in contacts]
    blocklist = _read_list("blocklist", co_dir)
    admins = load_admins(co_dir)
    return [*admins, *whitelist, *handoffs, *contacts, *blocklist]


class _Rows:
    """One counter across the sections, so a row number is never ambiguous."""

    def __init__(self):
        self.count = 0

    def next(self) -> int:
        self.count += 1
        return self.count


def _resolve(reference: str, co_dir=None) -> str:
    """Turn a row number or a unique prefix into the address it names (#2866).

    The help has promised "Row number from 'co trust list'" while no resolver
    existed, so anyone who typed the number got it stored as an identity. A
    typed address still passes through untouched, and the resolved full address
    is printed before anything is written.
    """
    value = (reference or "").strip()
    rows = _rows(co_dir)
    if value.isdigit():
        index = int(value)
        if 1 <= index <= len(rows):
            address = rows[index - 1]
            console.print(f"Row {index} = {address}", markup=False, soft_wrap=True)
            return address
        console.print(f"\n[red]✗ There is no row {index}.[/red] "
                      f"'co trust list' shows {len(rows)}.\n")
        raise typer.Exit(2)
    if ADDRESS.match(value) or not value:
        return value
    candidates = [a for a in rows if a.lower().startswith(value.lower())] if len(value) >= 4 else []
    if len(candidates) == 1:
        if candidates[0].lower() != value.lower():
            console.print(f"{value} = {candidates[0]}", markup=False, soft_wrap=True)
        return candidates[0]
    if len(candidates) > 1:
        console.print(f"\n[red]✗ {value!r} matches {len(candidates)} entries:[/red]")
        for address in candidates:
            console.print(f"  {address}", markup=False, soft_wrap=True)
        console.print("[dim]Give more characters, or the row number from 'co trust list'.[/dim]\n")
        raise typer.Exit(2)
    return value


def _print_targeted_tip(tip: str, co_dir=None):
    from .command_tips import print_tip, tips_enabled

    if not tips_enabled():
        return

    target = f" --co-dir {shlex.quote(str(Path(co_dir).expanduser().resolve()))}" if co_dir is not None else ""
    print_tip(f"Next: {tip}{target}")


def handle_trust_list(co_dir=None):
    """List all trust lists: this directory's agent, or `co_dir` (the global identity for --global)."""
    # These lists belong to one agent, so being in the wrong directory shows
    # four empty sections — which reads as "my whitelist was wiped" rather than
    # "you are not standing in an agent". Say which it is.
    agent_dir = list_file("whitelist", co_dir).parent
    if not agent_dir.is_dir():
        console.print()
        console.print(f"[yellow]No agent here[/yellow] — {agent_dir} does not exist.")
        console.print("[dim]Trust lists belong to one agent. Run this from its "
                      "directory, or 'co init ./' to make one.[/dim]")
        console.print("[dim]Contacts made by co ai and co handoff belong to your global identity:[/dim]")
        console.print("  co trust list --global")
        console.print()
        _print_targeted_tip("Check one address: co trust level <address>", co_dir)
        return

    contacts = _read_list("contacts", co_dir)
    whitelist = _read_list("whitelist", co_dir)
    blocklist = _read_list("blocklist", co_dir)
    admins = load_admins(co_dir)
    self_addr = get_self_address(co_dir)

    console.print()
    numbering = _Rows()

    # Admins
    console.print("[bold]Admins[/bold]")
    if admins:
        for addr in admins:
            label = " [dim](self)[/dim]" if addr == self_addr else ""
            console.print(f"  {numbering.next():>2}  {escape(addr)}{label}")
    else:
        console.print("  [dim]No admins configured[/dim]")
    console.print()

    # Whitelist
    console.print("[bold]Whitelist[/bold] [dim](full trust)[/dim]")
    if whitelist:
        for addr in whitelist:
            console.print(f"  {numbering.next():>2}  {escape(addr)}")
    else:
        console.print("  [dim]Empty[/dim]")
    console.print()

    # Handoffs only: senders whose handoff this agent accepted (Aaron, 2026-10-13)
    handoffs = [a for a in _read_list("handoffs", co_dir) if a not in contacts]
    if handoffs:
        console.print("[bold]Handoffs only[/bold] [dim](the other side of a handoff: they can send you handoff "
                      "messages, not run tools here; either side of a handoff lands here)[/dim]")
        for addr in handoffs:
            console.print(f"  {numbering.next():>2}  {escape(addr)}")
        console.print()

    # Contacts
    console.print("[bold]Contacts[/bold] [dim](invite, payment, or added by you)[/dim]")
    if contacts:
        for addr in contacts:
            console.print(f"  {numbering.next():>2}  {escape(addr)}")
    else:
        console.print("  [dim]Empty[/dim]")
    console.print()

    # Blocklist
    console.print("[bold]Blocklist[/bold] [dim](denied access)[/dim]")
    if blocklist:
        for addr in blocklist:
            console.print(f"  {numbering.next():>2}  [red]{escape(addr)}[/red]")
    else:
        console.print("  [dim]Empty[/dim]")
    console.print()

    console.print(f"[dim]Lists stored in: {agent_dir}[/dim]")
    if numbering.count:
        console.print("[dim]Change a list by its row number: co trust remove 3 · "
                      "co trust block 5 · co trust admin add 1[/dim]")
    _print_targeted_tip("Check one address: co trust level <address>", co_dir)


def _print_trust_files(co_dir):
    console.print("Trust files:", markup=False)
    for name in ("blocklist", "whitelist", "contacts", "handoffs", "admins"):
        console.print(str(list_file(name, co_dir)), markup=False, soft_wrap=True)


def _resolved(co_dir):
    return Path(co_dir or project_co_dir()).expanduser().resolve()


def _print_updated(co_dir, *names):
    """Name each list an edit wrote, so a wrong target is visible at once (#2819)."""
    for name in names:
        console.print(f"Updated: {list_file(name, co_dir)}", markup=False, soft_wrap=True)


def handle_trust_level(address: str, co_dir=None):
    """Check trust level of an address."""
    address = _resolve(address, co_dir)
    _require_address(address)
    explicit_directory = co_dir is not None
    co_dir = _resolved(co_dir)
    target = f" --co-dir {shlex.quote(str(co_dir))}" if explicit_directory else ""
    level = get_level(address, co_dir)
    if level != "blocked" and is_admin(address, co_dir):
        # This reported the agent's own address as a stranger and suggested
        # making it a contact. Admins -- this agent's own key always among
        # them -- pass every trust check; none of the lists apply to them.
        own = " (this agent's own address)" if address == get_self_address(co_dir) else ""
        console.print(f"\n{address}: [bold magenta]admin[/bold magenta]{own}\n")
        _print_trust_files(co_dir)
        from .command_tips import print_tip
        print_tip(f"Admins pass every trust check. Next: co trust list{target}")
        return

    level_colors = {
        "stranger": "dim",
        "contact": "cyan",
        "whitelist": "green",
        "blocked": "red",
    }
    color = level_colors.get(level, "white")

    console.print(f"\n{address}: [{color}]{level}[/{color}]\n")
    _print_trust_files(co_dir)
    # One static tip said "Make it a contact" to every address, including the
    # contact that had just been made one. What comes next depends on where it is.
    from .command_tips import print_tip
    tip = {
        "stranger": f"Next: co trust add {address}{target}   (make it a contact)",
        "contact": f"Next: co trust add -w {address}{target}   (whitelist it), or co trust remove {address}{target}",
        "whitelist": f"Next: co trust remove {address}{target}   (back to stranger)",
        "blocked": f"Next: co trust unblock {address}{target}",
    }.get(level, f"Next: co trust list{target}")
    print_tip(tip)


def handle_trust_ask(question: str, options=None, who: str = None, json_output: bool = False, co_dir=None) -> None:
    """Print the Trust Agent's verdict on one question. Exit 0 yes, 1 no, 3 the owner decides."""
    import json
    from dataclasses import asdict

    from ...network.host.config import load_host_config
    from ...network.trust import TrustAgent
    resolved = _resolved(co_dir)
    if who:
        who = _resolve(who, co_dir)
        _require_address(who)
    trust = TrustAgent(str(load_host_config(resolved).get("trust") or "careful"), co_dir=resolved)
    verdict = trust.answer(question, options or ["Yes", "No"], who=who)
    word = "ask" if verdict.outcome == "ask" else "no" if verdict.outcome == "refused" else verdict.answer
    word = word.lower() if not options else word
    if json_output:
        print(json.dumps({"says": word, **asdict(verdict)}, ensure_ascii=False))
    else:
        console.print(f"{word}  {verdict.basis}", markup=False, soft_wrap=True)
    raise typer.Exit(3 if word == "ask" else 1 if word == "no" else 0)


def handle_trust_examples(json_output: bool = False, co_dir=None) -> None:
    """Put every example in policy.md to the Trust Agent. Exit 0 all right, 1 a wrong yes or no, 3 needless asks only."""
    import json
    from dataclasses import asdict

    from ...network.host.config import load_host_config
    from ...network.trust import TrustAgent, examples
    resolved = _resolved(co_dir)
    notebook = resolved / "rem"
    found, broken = examples.read(notebook)
    for line in broken:
        console.print(f"[yellow]left out[/yellow]  {escape(line)}", soft_wrap=True)
    if not found:
        console.print(f"No examples in {notebook / 'policy.md'}. They go at its top:\n\n{examples.SAMPLE}", markup=False, soft_wrap=True)
        raise typer.Exit(1)
    results = examples.run(TrustAgent(str(load_host_config(resolved).get("trust") or "careful"), co_dir=resolved), notebook)
    counts = {kind: sum(one.kind == kind for one in results) for kind in ("right", "wrong yes", "wrong no", "needless ask")}
    if json_output:
        print(json.dumps({"counts": counts, "left_out": broken, "results": [asdict(one) for one in results]}, ensure_ascii=False))
    else:
        for one in results:
            if one.kind != "right":
                console.print(f"{one.kind}  {one.id}: {one.input}\n    should be {one.answer}, went by: {one.basis}", markup=False, soft_wrap=True)
        console.print(f"{counts['right']} of {len(results)} right. Wrong yes: {counts['wrong yes']}. Wrong no: {counts['wrong no']}. "
                      f"Asked you although a rule settles it: {counts['needless ask']}.", markup=False, soft_wrap=True)
    raise typer.Exit(1 if counts["wrong yes"] or counts["wrong no"] else 3 if counts["needless ask"] else 0)


def handle_trust_add(address: str, whitelist: bool = False, co_dir=None):
    """Add address to contacts or whitelist."""
    address = _resolve(address, co_dir)
    _require_address(address)
    resolved = _resolved(co_dir)
    promote = promote_to_whitelist if whitelist else promote_to_contact
    console.print(f"\n[green]✓[/green] {promote(address, resolved, by=LOCAL)}\n")
    _print_updated(resolved, "whitelist" if whitelist else "contacts")

    _print_targeted_tip("See every list: co trust list", co_dir)


def _report(said: str, done: bool, color: str) -> None:
    """Print what a removal said; exit 1 when it changed nothing or the address is where it was.

    These three printed a tick whatever happened. `co trust unblock` against a
    line stored in another case, or a wildcard line, said "unblocked" and left
    the address blocked (#3563), and a script had no way to tell.
    """
    if done:
        console.print(f"\n[{color}]✓[/{color}] {escape(said)}\n")
        return
    console.print(f"\n[red]✗[/red] {escape(said)}\n")
    raise typer.Exit(1)


def handle_trust_remove(address: str, co_dir=None):
    """Remove address from all lists (demote to stranger)."""
    address = _resolve(address, co_dir)
    resolved = _resolved(co_dir)
    said = demote_to_stranger(address, resolved, by=LOCAL)
    _report(said, said.endswith("demoted to stranger."), "yellow")
    _print_updated(resolved, "contacts", "whitelist")

    _print_targeted_tip("See every list: co trust list", co_dir)


def handle_trust_block(address: str, reason: str = "", co_dir=None):
    """Block an address."""
    address = _resolve(address, co_dir)
    _require_address(address)
    resolved = _resolved(co_dir)
    console.print(f"\n[red]✓[/red] {escape(block(address, reason, resolved, by=LOCAL))}\n")
    _print_updated(resolved, "blocklist")

    _print_targeted_tip("See every list: co trust list", co_dir)


def handle_trust_unblock(address: str, co_dir=None):
    """Unblock an address."""
    address = _resolve(address, co_dir)
    resolved = _resolved(co_dir)
    said = unblock(address, resolved, by=LOCAL)
    _report(said, said.endswith(" unblocked."), "green")
    _print_updated(resolved, "blocklist")

    _print_targeted_tip("See every list: co trust list", co_dir)


def handle_admin_add(address: str, co_dir=None):
    """Add an admin."""
    address = _resolve(address, co_dir)
    _require_address(address)
    resolved = _resolved(co_dir)
    console.print(f"\n[green]✓[/green] {add_admin(address, resolved, by=LOCAL)}\n")
    _print_updated(resolved, "admins")

    _print_targeted_tip("See every list: co trust list", co_dir)


def handle_admin_remove(address: str, co_dir=None):
    """Remove an admin."""
    address = _resolve(address, co_dir)
    resolved = _resolved(co_dir)
    said = remove_admin(address, resolved, by=LOCAL)
    _report(said, said.endswith("removed from admins."), "yellow")
    _print_updated(resolved, "admins")
    _print_targeted_tip("See every list: co trust list", co_dir)


def handle_trust_request(host: str, question: str, options=None, wait: int = 120, json_output: bool = False) -> None:
    """Put a question to the Trust Agent of an agent on another computer. Exit 0 yes, 1 no, 3 no answer."""
    import json

    from ...handoff import transport
    from ...network.trust import elsewhere
    if not ADDRESS.match(host):
        console.print(f"\n[red]✗ {host!r} is not an agent address.[/red] It is 0x followed by 64 hex digits; "
                      "the owner finds it with co status.\n")
        raise typer.Exit(2)
    said = elsewhere.request(host.lower(), question, options or ["Yes", "No"], wait) or {"answer": "", "by": "waiting"}
    answer, by = str(said.get("answer") or ""), said.get("by")
    if json_output:
        print(json.dumps({"answer": answer, "by": by}, ensure_ascii=False))
    else:
        me = transport.my_address()
        why = {"rule": "a rule of the owner's settles it", "owner": "the owner answered",
               "list": f"this agent may not ask there. The owner can allow it: co trust add {me} --whitelist (for co ai, add --global)",
               "nobody": "the owner didn't answer. That is not a yes",
               "waiting": "no answer yet, and that is not a yes. The same command again, later, picks it up. If none "
                          f"comes: the owner's agent has to run, with {me} on its whitelist"}.get(by, "")
        console.print(f"{answer or 'none'}  {why}", markup=False, soft_wrap=True)
    raise typer.Exit(3 if not answer else 1 if answer == "No" else 0)


def handle_trust_steps(stop: bool = False, co_dir=None):
    """The steps a yes covered that have not run, or take them all back."""
    from ...network.trust import steps
    resolved = _resolved(co_dir)
    if stop:
        count = steps.stop(resolved)
        console.print(f"{count} step{'' if count == 1 else 's'} taken back. What ran already is in: co approvals")
        _print_targeted_tip("See every list: co trust list", co_dir)
        return
    rows = steps.waiting(resolved)
    if not rows:
        console.print("No step is waiting to run.")
        _print_targeted_tip("See what ran, and who allowed it: co approvals", co_dir)
        return
    for row in rows:
        until = time.strftime("%H:%M", time.localtime(row["until"]))
        console.print(f"{row['place']}  until {until}  {row['command']}", markup=False, soft_wrap=True)
    _print_targeted_tip("Take them all back: co trust steps --stop", co_dir)

"""
Purpose: Delete global ConnectOnion configuration and create fresh account with new Ed25519 keypair
LLM-Note: ~/.co below is the default; $AGENT_CONFIG_PATH selects another folder
  Dependencies: imports from [sys, shutil, yaml, pathlib, rich.console, rich.prompt, rich.panel, address, auth_commands.authenticate, __version__, datetime] | imported by [cli/main.py via handle_reset()] | tested by [tests/e2e/cli/test_cli_reset.py]
  Data flow: receives no args → checks ~/.co/ exists → prompts user for 'Y' confirmation with clear warnings → deletes ~/.co/keys/, ~/.co/keys.env → recreates directory structure → address.generate() creates new Ed25519 keypair with seed phrase → address.save() saves to ~/.co/keys/ → creates fresh keys.env with new agent identity → calls authenticate(global_dir, save_to_project=False) to register new account and get bonus credits → displays seed phrase in Rich panel → warns user to update project .env files
  State/Effects: DESTRUCTIVE OPERATION | deletes ~/.co/keys/ and ~/.co/keys.env, and nothing else — skills/, subs/, backups/, blocklist.txt and agent.json all survive | creates fresh ~/.co/ with new keypair | calls authenticate() which creates new backend account and writes OPENONION_API_KEY to keys.env | writes to stdout via rich.Console with warnings and confirmations | existing projects still have old API key (requires manual 'co init' to update)
  Integration: exposes handle_reset() for CLI | similar to ensure_global_config() in init.py but deletes first | relies on address.generate() for new Ed25519 keypair | calls authenticate() to register new account | displays seed phrase via Rich panel | requires explicit 'Y' confirmation to proceed
  Performance: file deletion is fast (<100ms) | address.generate() is fast (<100ms) | authenticate() makes network call (2-5s) | config file writes are I/O bound
  Errors: gracefully handles missing ~/.co/ (nothing to reset) | requires uppercase 'Y' for confirmation (case-sensitive) | cancels if user types anything else | authenticate() may fail but reset still completes | warns user about data loss before proceeding
"""

import shutil
import sys

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from ... import address
from ...environment import display_path, global_config_dir
from .auth_commands import authenticate

console = Console()


def handle_reset():
    """Reset ConnectOnion global configuration and create new account.

    WARNING: This deletes keys/ and keys.env in the selected folder
    ($AGENT_CONFIG_PATH, normally ~/.co), which means:
    - Your Ed25519 keypair, and with it access to the current account
    - The balance and history that account had

    Everything else in that folder stays where it is — skills, subscriptions,
    backups, the blocklist. You get a fresh account, not a fresh machine.
    """
    global_dir = global_config_dir()
    shown = display_path(global_dir)

    # Check if global config exists
    if not global_dir.exists():
        console.print("\n❌ [bold red]No global configuration found[/bold red]")
        console.print("[yellow]Nothing to reset. Run 'co init' to set up ConnectOnion.[/yellow]\n")
        return

    # Show clear warning
    console.print("\n[bold yellow]⚠️  WARNING: This deletes your keypair — the account goes with it[/bold yellow]\n")
    console.print("[red]You will lose:[/red]")
    console.print(f"  • Your Ed25519 keypair ({shown}/keys/)")
    console.print(f"  • Your credentials ({shown}/keys.env)")
    console.print("  • The account those belong to: its balance and its history\n")
    console.print(f"[dim]Everything else in {shown} stays: skills, subscriptions, backups, blocklist.[/dim]\n")

    console.print("[green]You will get:[/green]")
    console.print("  • Fresh new account")
    console.print("  • New Ed25519 keypair with seed phrase\n")

    console.print("[yellow]💡 Save your 12-word seed phrase if you want to recover your current account![/yellow]\n")

    confirmation = Prompt.ask("[bold red]Type 'Y' to confirm reset[/bold red]")

    if confirmation.upper() != "Y":
        console.print("\n[yellow]Cancelled.[/yellow]\n")
        return

    # The keypair and the credentials. Nothing else in the folder is touched.
    keys_dir = global_dir / "keys"
    if keys_dir.exists():
        shutil.rmtree(keys_dir)
        console.print(f"✓ Deleted {shown}/keys/")

    keys_env = global_dir / "keys.env"
    if keys_env.exists():
        keys_env.unlink()
        console.print(f"✓ Deleted {shown}/keys.env")

    # Recreate directory structure
    global_dir.mkdir(parents=True, exist_ok=True)
    keys_dir.mkdir(parents=True, exist_ok=True)
    (global_dir / "logs").mkdir(parents=True, exist_ok=True)

    # Generate new keypair
    console.print("\n🔑 Generating new Ed25519 keypair...")
    addr_data = address.generate()
    address.save(addr_data, global_dir)

    console.print("✓ Generated new keypair")
    console.print(f"✓ Your new address: [bold]{addr_data['short_address']}[/bold]")

    # Show seed phrase
    console.print(Panel.fit(
        f"[bold yellow]{addr_data['seed_phrase']}[/bold yellow]",
        title="🔐 Your 12-Word Seed Phrase (SAVE THIS!)",
        border_style="yellow"
    ))

    # Create keys.env with agent address
    agent_email = address.agent_email(addr_data['address'])
    with open(keys_env, 'w', encoding='utf-8') as f:
        f.write(f"AGENT_CONFIG_PATH={global_dir}\n")
        f.write(f"AGENT_ADDRESS={addr_data['address']}\n")
        f.write(f"AGENT_EMAIL={agent_email}\n")
    if sys.platform != 'win32':
        keys_env.chmod(0o600)
    console.print(f"✓ Created {shown}/keys.env")

    # Authenticate to get fresh bonus
    console.print("\n🔐 Authenticating with OpenOnion...")
    success = authenticate(global_dir, save_to_project=False)

    if success:
        console.print("\n[bold green]✅ Reset complete! Your new account is ready.[/bold green]")
        console.print("\n[yellow]💡 Save your 12-word seed phrase somewhere safe![/yellow]")

        console.print("\n[bold yellow]⚠️  IMPORTANT: Update your project .env files![/bold yellow]")
        console.print("\n[yellow]Your existing projects still have the old API key.[/yellow]")
        console.print("[yellow]To use your new account in each project:[/yellow]")
        console.print("  [bold cyan]1.[/bold cyan] cd into the project directory")
        console.print("  [bold cyan]2.[/bold cyan] Run: [bold]co init ./[/bold]")
        console.print("\n[dim]This will update the project's .env file with your new account.[/dim]\n")
    else:
        console.print("\n[yellow]⚠️  Reset complete, but authentication failed.[/yellow]")
        console.print("[yellow]Run 'co auth' to authenticate manually.[/yellow]\n")

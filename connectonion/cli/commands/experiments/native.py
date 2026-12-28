"""Read-only adapter for the official DingTalk CLI (dws), using its own saved authentication."""

import shutil
import subprocess
from typing import Optional

import typer

from .api import ExperimentError, group

dingtalk_app = group(
    "dingtalk",
    "DingTalk: read your identity and search colleagues through dws.",
    "install and sign in to the official dws CLI; dws selects its own profile",
    "whoami",
)


def run(program: str, args: list[str], *, timeout: int = 30, env: Optional[dict] = None):
    """env replaces the child's whole environment; omitted, it inherits co's."""
    executable = shutil.which(program)
    if not executable:
        raise ExperimentError(f"Install the official {program} CLI before using this experiment.")
    try:
        result = subprocess.run([executable, *args], timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"{program} gave no answer in {timeout} seconds. Try again, or ask for less.") from None
    if result.returncode:
        raise typer.Exit(result.returncode)


@dingtalk_app.command("whoami", epilog="Example: co dingtalk whoami")
def whoami(profile: Optional[str] = typer.Option(None, help="Saved dws profile; omitted uses dws's default")):
    """Read the authenticated DingTalk user's identity through dws. Read-only."""
    args = ["contact", "user", "get-self", "--format", "json"]
    if profile:
        args += ["--profile", profile]
    run("dws", args)


@dingtalk_app.command("people", epilog='Example: co dingtalk people "Alice"')
def people(
    query: str = typer.Argument(..., help="Colleague name/keyword"),
    profile: Optional[str] = typer.Option(None, help="Saved dws profile; omitted uses dws's default"),
):
    """Read colleague matches through dws; does not choose a recipient or send. Read-only."""
    args = ["contact", "user", "search", "--query", query, "--format", "json"]
    if profile:
        args += ["--profile", profile]
    run("dws", args)

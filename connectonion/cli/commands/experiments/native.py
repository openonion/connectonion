"""Services reached through their maker's own CLI, which keeps the sign-in. DingTalk (dws) is here too."""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, group

SIGNED_OUT = re.compile(r"not (yet )?(authenticated|logged in)|authentication (required|failed)|\b401\b|credentials"
                        r"|access token|token .*not valid|references no stack|no n8n url|no api key", re.IGNORECASE)


@dataclass(frozen=True)
class Official:
    """A maker's own program that prints JSON: how to install it, sign in, and which co env settings it reads.

    ask() runs it and returns its answer, or raises with the program's own reason and the command to run next.
    """

    program: str
    sign_in: str
    package: str = ""  # on npm
    installer: str = ""  # when it is not on npm
    settings: tuple = ()

    def ask(self, *words: str, stdin: str = "", seconds: int = 120, lines: bool = False, also: int = 0):
        """also is a second exit code that can come with an answer; lines is for one JSON object a line."""
        from ....environment import load_environment, setting

        load_environment()
        own = {name: value for name in self.settings if (value := setting(name))}
        try:
            ran = subprocess.run([*self._start(), *words], input=stdin, capture_output=True, encoding="utf-8",
                                 errors="replace", timeout=seconds, env={**os.environ, **own})
        except subprocess.TimeoutExpired:
            raise ExperimentError(f"No answer from {self.program} in {seconds} seconds. Next: try it again, or ask for less")
        if ran.returncode == 0 or (ran.returncode == also and ran.stdout.strip()):
            return [json.loads(line) for line in ran.stdout.splitlines() if line.strip()] if lines else json.loads(ran.stdout)
        reason = _reason(ran)
        step = self.sign_in if SIGNED_OUT.search(reason) else f"{self.program} --help"
        raise ExperimentError(f"{self.program} answered: {reason} Next: {step}")

    def _start(self) -> list[str]:
        found, install = shutil.which(self.program), self.installer or f"npm install -g {self.package}"
        if not found:
            raise ExperimentError(f"The official {self.program} program is not on this computer. Next: {install}")
        if not found.lower().endswith((".cmd", ".bat")):
            return [found]
        # On Windows npm installs a .cmd, and cmd.exe would run an & inside a query as a command. Node would not.
        home = Path(found).parent / "node_modules" / self.package
        if not (home / "package.json").is_file():
            raise ExperimentError(f"Cannot run {self.program} safely here. Next: {install}")
        scripts = json.loads((home / "package.json").read_text(encoding="utf-8"))["bin"]
        return [shutil.which("node") or "node", str(home / scripts[self.program])]


def _reason(ran) -> str:
    """What the program said went wrong, from its JSON when it prints that, else from its last words."""
    text = ran.stderr.strip() or ran.stdout.strip() or "nothing at all."
    for output in (ran.stderr, ran.stdout):
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        if not isinstance(answer, dict):
            continue
        error = answer["error"] if isinstance(answer.get("error"), dict) else answer
        text = ". ".join(str(error[name]).rstrip(".") for name in ("summary", "message", "details", "hint") if error.get(name))
        break
    text = re.sub(r"\x1b\[[0-9;]*m", "", text[max(text.rfind("Error: "), 0):])
    text = " ".join(text.replace("\u203a", " ").split())[:500]
    return text if text.endswith(("?", "!")) else text.rstrip(".") + "."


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

"""Any app Zapier connects, through Zapier's own CLI, @zapier/zapier-sdk-cli 0.88.0 or later (#4196).

zapier-sdk owns the login and the API; each command here is one call to it.
Options and fields follow Zapier's published CLI and SDK references.
"""

import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, group, json_file, mutation

zapier_app = group(
    "zapier",
    "Zapier: find and run an action in any app it connects.",
    "npm install -g @zapier/zapier-sdk-cli (0.88.0 or later, Node 20+), then zapier-sdk login with your own Zapier "
    "account; a server sets ZAPIER_CREDENTIALS_CLIENT_ID and ZAPIER_CREDENTIALS_CLIENT_SECRET with co env instead. "
    "A successful run uses 1 Zapier task, reads included and once per page; the other commands use none. "
    "Look for co's own command first (co gmail, co slack, co notion): those use no Zapier tasks",
    'apps "typeform"',
)

READS = {"read", "read_bulk", "search"}  # Any other type, known or new, may change something and needs --yes.
LOOKUP_SECONDS = 120
RUN_SECONDS = 900  # Zapier waits 180 s for the action, and up to 600 s for a person to approve it.

App = typer.Argument(..., help="App slug from apps, e.g. slack")
Type = typer.Argument(..., help="action_type from actions, e.g. search or write")
Action = typer.Argument(..., help="Action key from actions, e.g. channel_message")
Connection = typer.Option(None, help="Account id from connections; needed when the app has a login")
Cursor = typer.Option(None, help="nextCursor from the previous response")


def _program() -> list[str]:
    found = shutil.which("zapier-sdk")
    if not found:
        raise ExperimentError("Zapier's CLI, zapier-sdk, is not installed. Next: npm install -g @zapier/zapier-sdk-cli")
    if not found.lower().endswith((".cmd", ".bat")):
        return [found]
    # On Windows npm installs a .cmd, and cmd.exe would run an & inside the inputs as a command. Node would not.
    script = Path(found).parent / "node_modules/@zapier/zapier-sdk-cli/bin/zapier-sdk.mjs"
    node = shutil.which("node")
    if not node or not script.is_file():
        raise ExperimentError("Cannot run zapier-sdk safely here. Next: npm install -g @zapier/zapier-sdk-cli")
    return [node, str(script)]


def _environment() -> dict:
    from ....environment import load_environment, setting

    load_environment()
    names = ("ZAPIER_CREDENTIALS_CLIENT_ID", "ZAPIER_CREDENTIALS_CLIENT_SECRET")
    return {**os.environ, **{name: value for name in names if (value := setting(name))}}


def _run(args: list[str], seconds: int, capture: bool = True):
    """Zapier's stderr goes straight to ours: it may hold an approval link a person has to open while this waits."""
    streams = {"stdout": subprocess.PIPE} if capture else {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    return subprocess.run([*_program(), *args, "--json"], stdin=subprocess.DEVNULL, timeout=seconds,
                          env=_environment(), encoding="utf-8", **streams)


def _signed_in() -> bool:
    """get-profile is the check Zapier's own guide uses. It costs no task."""
    try:
        return _run(["get-profile"], 30, capture=False).returncode == 0
    except subprocess.TimeoutExpired:
        return True


def _say(line: str) -> None:
    from ..command_tips import mark_next_step_named, selected_tip

    mark_next_step_named()
    print(selected_tip(line), file=sys.stderr)


def _tip(line: str) -> None:
    """The next step after a command that worked, for people who keep tips on."""
    from ..command_tips import success_tips_enabled

    if success_tips_enabled():
        _say(line)


def _call(args: list[str], after_failure: str, seconds: int = LOOKUP_SECONDS) -> str:
    try:
        result = _run(args, seconds)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer from Zapier in {seconds} seconds. Next: {after_failure}")
    if result.returncode:
        sys.stdout.write(result.stdout)
        _say(f"Next: {after_failure if _signed_in() else 'zapier-sdk login'}")
        raise typer.Exit(result.returncode)
    return result.stdout


def _items(output: str) -> tuple:
    """Zapier's answer and the list inside it: the answer itself, or its data."""
    try:
        answer = json.loads(output)
    except ValueError:
        answer = None
    items = answer.get("data") if isinstance(answer, dict) else answer
    if not isinstance(items, list):
        raise ExperimentError("zapier-sdk returned something other than a JSON list. Next: zapier-sdk --version "
                              "(0.88.0 or later is needed)")
    return answer, items


def _page(limit: int, cursor: Optional[str]) -> list[str]:
    """One page and no more: left alone, a run may read every page, and each costs a task."""
    return ["--page-size", str(limit), "--max-items", str(limit), *(["--cursor", cursor] if cursor else [])]


def _account(connection: Optional[str]) -> list[str]:
    return ["--connection", connection] if connection else []


@zapier_app.command("apps", epilog='Example: co zapier apps "typeform"')
def apps(
    search: str = typer.Argument(..., help="App name or keyword"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Page size"),
    cursor: Optional[str] = Cursor,
):
    """Find an app and its slug. Read-only; uses no Zapier task."""
    sys.stdout.write(_call(["list-apps", "--search", search, *_page(limit, cursor)], "co zapier --help"))
    _tip("Next: co zapier actions <slug>")


@zapier_app.command("actions", epilog="Example: co zapier actions slack")
def actions(
    app: str = App,
    limit: int = typer.Option(100, "--limit", "-n", min=1, max=100, help="Page size"),
    cursor: Optional[str] = Cursor,
):
    """List an app's actions, each with an added "effect": reads, or acts (needs --yes). Read-only; uses no Zapier task."""
    answer, items = _items(_call(["list-actions", app, *_page(limit, cursor)], f'co zapier apps "{app}"'))
    for item in items:
        item["effect"] = "reads" if item.get("action_type") in READS else "acts"
    print(json.dumps(answer, ensure_ascii=False))
    _tip(f"Next: co zapier show {app} <action_type> <key>")


@zapier_app.command("show", epilog="Example: co zapier show slack write channel_message --connection 123456")
def show(app: str = App, type: str = Type, action: str = Action, connection: Optional[str] = Connection):
    """Print one action's inputs as JSON Schema. Some fields appear only with --connection. Read-only; uses no Zapier task."""
    sys.stdout.write(_call(["get-action-input-fields-schema", app, type, action, *_account(connection)],
                           f"co zapier actions {app}"))
    _tip(f"Next: co zapier connections {app}")


@zapier_app.command("connections", epilog="Example: co zapier connections slack")
def connections(
    app: str = App,
    limit: int = typer.Option(100, "--limit", "-n", min=1, max=100, help="Page size"),
    cursor: Optional[str] = Cursor,
):
    """List your accounts already connected to an app, with the id that run needs. Read-only; uses no Zapier task."""
    output = _call(["list-connections", app, *_page(limit, cursor)], f'co zapier apps "{app}"')
    sys.stdout.write(output)
    found = _items(output)[1]
    _tip(f"Next: co zapier run {app} <action_type> <key> '<inputs>' --connection <id>" if found
         else f"No connected account. Next: co zapier connect {app}")


@zapier_app.command("connect", epilog="Example: co zapier connect slack")
def connect(app: str = App):
    """Creates a short-lived link where a person signs in to the app; signing in there adds the account to Zapier. Uses no Zapier task."""
    sys.stdout.write(_call(["get-connection-start-url", app], f'co zapier apps "{app}"'))
    _tip(f"Give the link to the person whose account it is. When they have signed in, Next: co zapier connections {app}")


@zapier_app.command("run", epilog="Example: co zapier run slack write channel_message '{\"channel\": \"#general\", "
                                  "\"text\": \"Hi\"}' --connection 123456 --yes")
def run(
    app: str = App,
    type: str = Type,
    action: str = Action,
    inputs: Optional[str] = typer.Argument(None, help="Inputs as a JSON object; see show"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Inputs as a JSON file, or - for stdin"),
    connection: Optional[str] = Connection,
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=100, help="Most results a read returns"),
    cursor: Optional[str] = Cursor,
    key: Optional[str] = typer.Option(None, help="Repeat a run whose result you never saw, without doing it twice"),
    yes: bool = typer.Option(False, help="Run an action that acts; otherwise preview"),
):
    """Runs one action. read, read_bulk and search run at once; every other type shows what it would do and acts only with --yes. Uses 1 Zapier task."""
    body = _inputs(inputs, input_file)
    command = ["run-action", app, type, action, "--inputs", json.dumps(body, ensure_ascii=False), *_account(connection)]
    check = f"co zapier show {app} {type} {action}" if connection else f"co zapier connections {app}"
    if type in READS:
        command += [*_page(limit, cursor), *(["--idempotency-key", key] if key else [])]
        sys.stdout.write(_call(command, check, RUN_SECONDS))
        return
    if not yes:
        target = {"app": app, "action_type": type, "action": action, "connection": connection,
                  **_what_it_does(app, type, action)}
        mutation(False, "Run this in the connected account. co cannot undo it.", body, target)
        return
    key = key or str(uuid.uuid4())
    # Before the call: if this process is killed while waiting, the key is the only way to ask again safely.
    _say(f"No result? Repeat the command with --key {key} within 72 hours and Zapier returns this run, not a second one. "
         "For different inputs, leave --key out.")
    sys.stdout.write(_call([*command, "--idempotency-key", key], check, RUN_SECONDS))


def _what_it_does(app: str, type: str, action: str) -> dict:
    """Zapier's own title and description, so the agent can judge whether to act or ask its user first."""
    answer = json.loads(_call(["get-action", app, type, action], f"co zapier actions {app}"))
    item = answer.get("data", answer)
    return {name: item.get(name) for name in ("title", "description")}


def _inputs(inputs: Optional[str], input_file: Optional[str]) -> dict:
    if inputs and input_file:
        raise typer.BadParameter("Give the inputs once: as an argument or with --input-file.")
    try:
        body = json_file(input_file) if input_file else json.loads(inputs or "{}")
    except json.JSONDecodeError as error:
        raise typer.BadParameter(f"The inputs are not valid JSON: {error}.")
    if not isinstance(body, dict):
        raise typer.BadParameter("The inputs must be a JSON object, for example '{\"text\": \"Hi\"}'.")
    return body

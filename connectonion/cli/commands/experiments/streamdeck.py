"""co streamdeck (#4366): a Stream Deck key that starts an agent and shows how the work is going.

`co` never talks to the device. It writes bindings.json, and a small plugin inside the Stream Deck app (stream_deck/)
reads it, runs the command when the key is pressed, colors the key and writes what it did to state.json.
"""

import json
import os
import time
import zipfile
from pathlib import Path

import typer

from .api import ExperimentError, emit, group, mutation

streamdeck_app = group(
    "streamdeck",
    "Elgato Stream Deck: a key on the desk that starts an agent, and shows working, waiting or done.",
    "co streamdeck plugin co.streamDeckPlugin, open that file once on the computer with the Stream Deck app (7.1 or later, "
    "macOS or Windows), then drag its action Start an agent onto a key. The app must stay open",
    """bind 3 --run "co ai 'Sort my inbox'" --label Inbox""",
    writes="list is Read-only; plugin Creates a file; bind Writes a key's command with --yes; show and unbind change at once.",
)

PLUGIN = Path(__file__).with_name("stream_deck")
INSIDE = "ai.openonion.co.sdPlugin"  # the folder name the Stream Deck app wants: the plugin's own id
STATES = ("working", "waiting", "done", "idle")
KEY = typer.Argument(..., min=1, max=64, help="The key's number: 1 is top left, counting along each row")


def _folder() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "stream-deck"


def _read(name: str, empty):
    path = _folder() / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def _save(bindings: dict) -> None:
    """In one step, because the plugin reads the file whenever it changes. Only its owner may read or change it."""
    _folder().mkdir(parents=True, exist_ok=True, mode=0o700)
    new = _folder() / "bindings.json.new"
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        json.dump(bindings, file, ensure_ascii=False)
    os.replace(new, _folder() / "bindings.json")


def _bound(bindings: dict, key: int) -> dict:
    if str(key) not in bindings:
        raise ExperimentError(f"No command is bound to key {key}. Next: co streamdeck list")
    return bindings[str(key)]


@streamdeck_app.command("plugin", epilog="Example: co streamdeck plugin co.streamDeckPlugin")
def plugin(output: Path = typer.Argument(..., metavar="NEW.streamDeckPlugin", help="Where to put it; no file is replaced")):
    """Creates the plugin file for the Stream Deck app. Opening the file there installs it, once for each computer."""
    output = output.expanduser()
    if output.suffix != ".streamDeckPlugin" or output.exists() or not output.parent.is_dir():
        raise ExperimentError(f"{output} must be a new .streamDeckPlugin file in a folder that exists. Next: give another name")
    _folder().mkdir(parents=True, exist_ok=True, mode=0o700)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as package:
        for file in sorted(PLUGIN.iterdir()):
            package.write(file, f"{INSIDE}/{file.name}")
        package.writestr(f"{INSIDE}/folder.json", json.dumps({"folder": str(_folder())}))
    emit({"written": str(output), "next": "Open the file on this computer and confirm in the Stream Deck app. Then drag "
          "ConnectOnion > Start an agent onto a key: it shows its number, such as co 3."})


@streamdeck_app.command("list", epilog="Example: co streamdeck list")
def list_keys():
    """List the keys: which hold co's action, what each one starts, its state, and how its last run ended. Read-only."""
    bindings = _read("bindings.json", {})
    seen = {str(one["key"]): one for one in _read("state.json", [])}
    keys = [{"key": int(key), "on_the_deck": key in seen, "device": seen.get(key, {}).get("device"),
             "label": bindings.get(key, {}).get("label"), "run": bindings.get(key, {}).get("run"),
             "state": seen.get(key, {}).get("state") or "idle", "last_exit_code": seen.get(key, {}).get("exit"),
             "output": str(_folder() / f"{key}.log")}
            for key in sorted({*bindings, *seen}, key=int)]
    if not keys:
        raise ExperimentError("No key holds co's action yet. Next: co streamdeck plugin co.streamDeckPlugin")
    emit({"keys": keys, "note": "on_the_deck is what the Stream Deck app showed when it last changed a key."})


@streamdeck_app.command("bind", epilog="""Example: co streamdeck bind 3 --run "co ai 'Sort my inbox'" --label Inbox --yes""")
def bind(key: int = KEY,
         run: str = typer.Option(..., "--run", help="The command, as you would type it in this folder"),
         label: str = typer.Option("Agent", "--label", help="Up to 12 characters shown on the key"),
         yes: bool = typer.Option(False, "--yes", help="Apply it; without this, only show what would change")):
    """Writes the command that one key starts. It runs in this folder, as you, each time the key is pressed. Preview without --yes.

    The key turns to working when it is pressed, and to done or failed when the command ends. The command can say more
    with co streamdeck show, and finds its own key's number in CO_KEY. A second press while the command still runs does nothing.
    """
    if not run.strip() or not label.strip() or len(label) > 12:
        raise ExperimentError("Give --run a command, and --label 1 to 12 characters. Next: co streamdeck bind --help")
    bindings = _read("bindings.json", {})
    new = {"run": run, "label": label, "cwd": os.getcwd()}
    note = f"Whoever presses this key runs this command with your rights, without a question. Undo: co streamdeck unbind {key}."
    if str(key) in bindings:
        note += f" It replaces: {bindings[str(key)]['run']}"
    if mutation(yes, "streamdeck.bind", new, target={"key": key}, note=note):
        _save({**bindings, str(key): {**new, "path": os.environ.get("PATH", "")}})
        ready = key in [one["key"] for one in _read("state.json", [])]
        emit({"bound": key, **new, **({} if ready else {"next": f"Key {key} does not hold co's action yet. Drag "
              "ConnectOnion > Start an agent onto it in the Stream Deck app."})})


@streamdeck_app.command("show", epilog="Example: co streamdeck show 3 waiting")
def show(key: int = KEY, state: str = typer.Argument(..., help=f"One of {', '.join(STATES)}")):
    """Changes the picture on a key: working, waiting (for the user), done, or idle. A command that a key started can do this for its own key, number CO_KEY."""
    if state not in STATES:
        raise ExperimentError(f"{state} is not one of {', '.join(STATES)}. Next: co streamdeck show --help")
    bindings = _read("bindings.json", {})
    _bound(bindings, key)["shown"] = {"state": state, "at": time.time()}
    _save(bindings)
    emit({"key": key, "state": state})


@streamdeck_app.command("unbind", epilog="Example: co streamdeck unbind 3")
def unbind(key: int = KEY):
    """Removes a key's command and prints it, so that it can be bound again. The key stays on the deck and starts nothing."""
    bindings = _read("bindings.json", {})
    was = _bound(bindings, key)
    del bindings[str(key)]
    _save(bindings)
    emit({"unbound": key, "was": {name: was[name] for name in ("run", "label", "cwd")}})

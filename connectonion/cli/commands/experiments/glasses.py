"""`co glasses` (#4348): ask your own agent about what you see, and hear the answer.

`pair` writes the app that Mentra's phone app runs. The listening is connectonion/inbox/glasses.py, and main.py adds the inbox
verbs every listener has: listen, receive, reply, consume, done, ls, log and check.
"""

import ipaddress
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse

import typer

from .api import ExperimentError, emit, group

glasses_app = group(
    "glasses",
    "Smart glasses (Mentra Live): press the button, ask about what you see, and your own agent answers in your ear.",
    "co glasses pair writes a small app for your phone; it needs Mentra's phone app and Bun (https://bun.sh). One picture for each "
    "question, never without one. People near you did not agree to be filmed: tell them, and do not use this where cameras are "
    "unwelcome. Mentra's app turns speech into text",
    "consume -- ./answer.sh",
    writes="Starts a listener on this computer, and Writes only ~/.co/inbox and the folder you name. The answer is spoken.")

BUILD = '''const made = await Bun.build({entrypoints: ["./index.js"], outdir: "./dist/background", target: "browser", format: "iife"})
if (!made.success) throw new Error(made.logs.join("\\n"))
'''
MANIFEST = {
    "packageName": "ai.openonion.glasses", "version": "1.0.0", "name": "My agent", "type": "standard",
    "description": "Ask your own agent about what you see", "sdkVersion": "3.5.0", "minHostVersion": "3.5.0",
    "entry": {"background": "background/index.js"},
    "permissions": [{"type": "MICROPHONE", "description": "Hears your question after you press the button"},
                    {"type": "CAMERA", "description": "Takes one picture for each question"}],
    "hardwareRequirements": [{"type": kind, "level": "REQUIRED"} for kind in ("CAMERA", "BUTTON", "MICROPHONE")],
}
PACKAGE = {"name": "my-agent-glasses", "private": True, "type": "module",
           "scripts": {"build": "bun run build.ts", "dev": "mentra-miniapp dev"},
           "dependencies": {"@mentra/miniapp": "3.5.0"}, "devDependencies": {"@mentra/miniapp-cli": "0.1.0-dev.5"}}


def _address(value: str) -> str:
    """https anywhere, or http with this computer's own address inside the home network."""
    parsed = urlparse(value)
    try:
        ip, port = ipaddress.ip_address(parsed.hostname or ""), parsed.port
        at_home = ip.version == 4 and ip.is_private and not ip.is_loopback and not ip.is_unspecified
    except ValueError:
        at_home, port = False, None
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not (
            parsed.scheme == "https" and parsed.hostname or parsed.scheme == "http" and at_home and port):
        raise ExperimentError("--address takes this computer's address and a port at home, such as http://192.168.1.20:8767, or a public "
                              "https address that leads to http://127.0.0.1:8767. Next: co glasses pair --help")
    return value


@glasses_app.command("pair", epilog='Example: co glasses pair --address http://192.168.1.20:8767 --goes-to "my agent, which asks Gemini"')
def pair(
    address: str = typer.Option(..., "--address", help="Where the phone finds this computer: http://192.168.1.20:8767 on the same Wi-Fi, or your public https address"),
    goes_to: str = typer.Option(..., "--goes-to", help="Who gets the question and the picture, named with the model. Spoken before the first picture"),
    folder: Path = typer.Option("glasses-app", "--output", "-o", help="A new folder for the app"),
):
    """Writes the phone app into a new folder, with a fresh secret, and prints how to load it. An app paired earlier stops working."""
    from ....inbox.store import default_home

    _address(address)
    if folder.exists() or not goes_to.strip():
        raise ExperimentError("--goes-to is empty. Next: name your agent and its model" if not folder.exists() else
                              f"{folder} exists already. Next: add --output another-folder")
    token, home = secrets.token_urlsafe(32), default_home("glasses")
    folder.mkdir(parents=True, mode=0o700)
    for source in sorted((Path(__file__).parent / "glasses_app").glob("*.js")):
        (folder / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    settings = "".join(f"export const {name} = {json.dumps(value)}\n" for name, value in
                       (("ADDRESS", address), ("TOKEN", token), ("GOES_TO", goes_to.strip())))
    for name, text in (("settings.js", settings), ("build.ts", BUILD), ("miniapp.json", json.dumps(MANIFEST, indent=2)),
                       ("package.json", json.dumps(PACKAGE, indent=2)), (".gitignore", "node_modules\ndist\nbuild\nsettings.js\n")):
        (folder / name).write_text(text, encoding="utf-8")
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(home / "paired.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump({"token": token, "address": address}, file)
    emit({"app": str(folder), "steps": [
        "co glasses listen --restart  (or start it with co glasses consume -- <your program>)",
        f"cd {folder} && bun install && bun run dev",
        "In Mentra's phone app, on the same Wi-Fi: Settings, Miniapp Developer Settings, Scan Miniapp QR Code. Install it. The phone "
        "keeps the app when you stop bun.",
        "Press the button on the glasses. The first press says who gets the pictures. The next one asks."],
        "note": f"{folder}/settings.js holds the secret: do not share the folder. Anyone who has it can ask your agent."})


@glasses_app.command("status", epilog="Example: co glasses status")
def status():
    """Say whether glasses are paired, the listener runs and questions wait. The same as check. Read-only."""
    from ..listen_commands import handle_check

    handle_check("glasses")

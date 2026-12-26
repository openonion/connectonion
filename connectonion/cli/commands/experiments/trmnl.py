"""TRMNL (#4284): put one note on an e-ink screen through the user's own plugin."""

import re
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, json_file, mutation, own_server, request

trmnl_app = group(
    "trmnl",
    "TRMNL: put one short note on an e-ink screen.",
    "co trmnl layout --output co-note.zip, then on trmnl.com open Plugins > Private Plugin > Import new and pick that "
    "file. Copy the Webhook URL from the new plugin's settings and save it with co env set TRMNL_WEBHOOK_URL <address> "
    "--secret; whoever has that address can write on the screen. The account needs a device with the Developer edition. "
    "TRMNL's own servers for your computer, LaraPaper and trmnlp, work the same way",
    'show "Build failed on main" --title CI --yes',
)

# What TRMNL draws. escape keeps a note such as "a < b" from being read as HTML; layout--start keeps the first line
# on the screen when a font is larger than expected.
LAYOUT = """<div class="layout layout--col layout--start gap">
  {% for line in lines %}<span class="value {% if big %}value--large{% else %}value--small{% endif %}">{{ line | escape }}</span>{% endfor %}
</div>
{% if time != "" %}<div class="title_bar"><span class="title">{{ title | escape }}</span><span class="instance">{{ time }}</span></div>{% endif %}
"""
SETTINGS = """---
name: Note from co
strategy: webhook
refresh_interval: 15
no_screen_padding: 'no'
dark_mode: 'no'
"""
# How much fits on the 800 by 480 screen, in characters per row (a Chinese character counts as two) and rows.
BIG, SMALL = (22, 5), (54, 9)
# Characters drawn in colour. On a black and white screen a green tick vanishes and a red cross stays.
COLOURED = re.compile(".\uFE0F|[\U0001F000-\U0001FAFF\u231A\u231B\u23E9-\u23F3\u2614\u2615\u26A1\u26AA\u26AB\u26D4"
                      "\u2705\u2728\u274C\u274E\u2753-\u2755\u2757\u2795-\u2797\u2B1B\u2B1C\u2B50\u2B55]")
WHEN = ("It replaces the note before it. TRMNL draws it at once, or at the plugin's next refresh when it drew one in the "
        "last 15 minutes; the screen shows it the next time it wakes up.")


def _address() -> str:
    address = own_server("TRMNL_WEBHOOK_URL")
    if not re.fullmatch(r"/api/custom_plugins/[\w-]+|/webhook", urlparse(address).path):
        raise ExperimentError("TRMNL_WEBHOOK_URL is not a plugin's webhook address, which looks like "
                              "https://trmnl.com/api/custom_plugins/<id>. Copy the Webhook URL from the plugin's "
                              "settings page. Next: co env set TRMNL_WEBHOOK_URL <address> --secret")
    return address


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(letter) in "WF" else 1 for letter in text)


def _fits(lines: list, size: tuple) -> bool:
    columns, rows = size
    return sum(max(1, -(-_width(line) // columns)) for line in lines) <= rows


def _note(title: str, lines: list) -> dict:
    """What the layout needs, or an error when the screen could not show all of it."""
    coloured = sorted(set(COLOURED.findall("".join([title, *lines]))))
    if coloured:
        raise ExperimentError("The screen is black and white, and emoji are drawn in colour: a green tick vanishes. "
                              f"Found: {' '.join(coloured)}. Use words, or plain signs such as ✓ ✗ → ★. "
                              "Next: repeat without them")
    if not _fits(lines, SMALL) or _width(title) > 40:
        raise ExperimentError(f"This does not fit on the screen: about {SMALL[1]} rows of {SMALL[0]} characters, and a "
                              "title of 40. A Chinese character counts as two. Next: shorten it")
    return {"title": title, "lines": lines, "big": _fits(lines, BIG), "time": datetime.now().strftime("%d %b %H:%M")}


def _send(note: dict) -> None:
    address = _address()
    try:
        request(address, method="POST", body={"merge_variables": note})
    except httpx.TransportError as error:
        raise ExperimentError(f"No answer from {urlparse(address).hostname} ({type(error).__name__}). Sending the same "
                              "note again is safe: it replaces itself. Next: repeat the command") from None
    except ExperimentError as error:
        raise ExperimentError(_why(error.status) or str(error), status=error.status) from None
    emit({"sent": note, "note": WHEN})


def _why(status: Optional[int]) -> Optional[str]:
    return {
        403: "TRMNL refused: the account has no device with the Developer edition, which private plugins need. "
             "Next: add it on trmnl.com, under the device's settings",
        404: "TRMNL has no plugin at this address; it was deleted, or the address is incomplete. "
             "Next: co env set TRMNL_WEBHOOK_URL <Webhook URL from the plugin's settings> --secret",
        429: "TRMNL takes 12 updates an hour, or 30 with TRMNL+, and this one was over. The screen keeps the note "
             "before it. Next: repeat in 5 minutes",
    }.get(status)


def _from_file(path: str) -> tuple:
    data = json_file(path)
    lines = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(lines, list) or not all(isinstance(one, str) for one in [*lines, data.get("title", "")]):
        raise ExperimentError('--input-file takes {"title": "Today", "lines": ["09:30 dentist", "13:00 lunch"]}. '
                              "Next: co trmnl show --help")
    return data.get("title", ""), lines


@trmnl_app.command("layout", epilog="Example: co trmnl layout --output co-note.zip")
def trmnl_layout(output: Path = typer.Option(..., "--output", "-o", help="The .zip file to write")):
    """Write the plugin that shows the notes, as a file to import on trmnl.com once. Creates that file only."""
    if output.exists() or not output.absolute().parent.is_dir():
        raise ExperimentError(f"{output} exists already, or its folder does not. Next: give another --output")
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("settings.yml", SETTINGS)
        archive.writestr("full.liquid", LAYOUT)
    emit({"written": str(output), "next": "On trmnl.com open Plugins > Private Plugin > Import new and pick this file. "
          "Then: co env set TRMNL_WEBHOOK_URL <the plugin's Webhook URL> --secret"})


@trmnl_app.command("show", epilog='Example: co trmnl show "Build failed on main" --title CI --yes  |  '
                                  "co trmnl show --input-file today.json --yes")
def trmnl_show(
    text: Optional[str] = typer.Argument(None, help="The note; a line break starts a new line"),
    title: str = typer.Option("", help="A few words at the bottom, next to the time"),
    input_file: Optional[str] = typer.Option(None, help='JSON such as {"title": "Today", "lines": ["09:30 dentist"]}; - reads stdin'),
    yes: bool = typer.Option(False, help="Put it on the screen; otherwise preview"),
):
    """Put a note on the screen in place of the last one, with the time it was written. Sends it only with --yes; otherwise previews."""
    if bool(text) == bool(input_file) or (title and input_file):
        raise ExperimentError("Give either the note, with --title if you like, or --input-file. Next: co trmnl show --help")
    title, lines = _from_file(input_file) if input_file else (title, text.splitlines())
    if not any(line.strip() for line in lines):
        raise ExperimentError("The note is empty. Next: co trmnl clear")
    note = _note(title, lines)
    if mutation(yes, "Put a note on the TRMNL screen", note, note="Anyone near the screen can read it. " + WHEN):
        _send(note)


@trmnl_app.command("clear", epilog="Example: co trmnl clear --yes")
def trmnl_clear(yes: bool = typer.Option(False, help="Clear it; otherwise preview")):
    """Take the note off, leaving an empty screen. Changes it only with --yes; otherwise previews."""
    note = {"title": "", "lines": [], "big": False, "time": ""}
    if mutation(yes, "Clear the TRMNL screen", note, note=WHEN):
        _send(note)

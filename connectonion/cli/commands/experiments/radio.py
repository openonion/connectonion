"""Live radio (#4334): find a station in the Radio Browser directory, and play it with the user's own mpv.

The player outlives the command that started it. mpv listens on a socket in co's own folder, so `now` and `stop`
ask mpv itself, and a player that died can never be mistaken for another program.
"""

import json
import random
import shutil
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
import typer

from ...._version import __version__
from .api import ExperimentError, emit, group, request

radio_app = group(
    "radio",
    "Live radio: find a station anywhere in the world and play it on this computer.",
    "searching needs no key. Playing needs mpv, a free player: brew install mpv, or sudo apt install mpv. Most music on "
    "air is protected, so a video that has a station's sound in it can get a copyright claim",
    "search --country Japan --tag jazz",
    writes="play makes sound on this computer at once, until --minutes are over or co radio stop.",
)

DIRECTORY = "all.api.radio-browser.info"
PATIENCE = 9  # seconds a station gets to make a sound
# Nothing from the user's own mpv settings, which could keep a dead player open, and no helper programs.
MPV = ["--no-config", "--vid=no", "--ytdl=no", "--load-scripts=no", "--idle=no", "--input-terminal=no",
       "--msg-level=all=error", "--network-timeout=8"]


def _folder() -> Path:
    from ....environment import global_config_dir

    return global_config_dir()


# -- The directory ------------------------------------------------------------------

def _servers() -> list:
    """The directory's servers in random order, found as its documentation asks: look the name up, then each address."""
    try:
        addresses = {found[4][0] for found in socket.getaddrinfo(DIRECTORY, 443, proto=socket.IPPROTO_TCP)}
    except socket.gaierror:
        raise ExperimentError("The radio directory cannot be found. Next: check the internet connection") from None
    names = {socket.getfqdn(address) for address in addresses}
    names = [name for name in names if name.endswith(".api.radio-browser.info")]
    random.shuffle(names)
    return names or [DIRECTORY]


def _directory(path: str, **params) -> list:
    """One answer from the first server that gives one. Volunteers run them, and now and then one is down."""
    for server in _servers():
        try:
            return request(f"https://{server}/json/{path}", params=params, timeout=10,
                           headers={"User-Agent": f"connectonion/{__version__}"})
        except (httpx.HTTPError, ValueError) as error:  # ExperimentError is a ValueError
            if getattr(error, "status", None) and error.status < 500:
                raise
    raise ExperimentError("None of the radio directory's servers answered. Next: wait a minute and run it again")


def _station(found: dict) -> dict:
    return {
        "id": found["stationuuid"], "name": found["name"].strip(), "country": found["countrycode"] or None,
        "state": found["state"] or None, "language": found["language"] or None, "tags": found["tags"] or None,
        "codec": found["codec"], "kbps": found["bitrate"] or None, "page": found["homepage"] or None,
    }


@radio_app.command("search", epilog='Example: co radio search --country Japan --tag jazz  |  co radio search --state "New South Wales" --tag news')
def search(
    name: Optional[str] = typer.Argument(None, help="Words from the station's name"),
    country: Optional[str] = typer.Option(None, help="Two letters such as JP, or the name in English"),
    state: Optional[str] = typer.Option(None, help="State or region; for a city, try its name here or in the station's name"),
    language: Optional[str] = typer.Option(None, help="Language in English, such as portuguese"),
    tag: Optional[str] = typer.Option(None, help="What it plays, such as jazz, news, talk, ambient or nature"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many stations, most played first"),
):
    """List radio stations that worked when the directory last checked, most played first, with codec, bitrate and web page. Read-only."""
    wanted = {"name": name, "state": state, "language": language and language.lower(), "tag": tag and tag.lower()}
    wanted["countrycode" if country and len(country) == 2 else "country"] = country
    if not any(wanted.values()):
        raise ExperimentError("Say what to look for. Next: co radio search --country Japan --tag jazz")
    found = _directory("stations/search", **wanted, hidebroken="true", order="clickcount", reverse="true", limit=limit + 1)
    emit({"stations": [_station(one) for one in found[:limit]], "more": len(found) > limit})


# -- The player ---------------------------------------------------------------------

def _mpv(*command):
    """Send one command to the player and return its answer. None when no player is running."""
    if not hasattr(socket, "AF_UNIX"):  # Windows, where play refuses to start one
        return None
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
        line.settimeout(3)
        try:
            line.connect(str(_folder() / "radio.sock"))
            line.sendall(json.dumps({"command": command, "request_id": 1}).encode() + b"\n")
            for said in line.makefile(encoding="utf-8"):
                answer = json.loads(said)
                if answer.get("request_id") == 1:  # mpv tells its events in between
                    return answer
        except (FileNotFoundError, ConnectionError):
            pass
    return None


def _need_player() -> str:
    if not hasattr(socket, "AF_UNIX"):
        raise ExperimentError("Playing works on macOS and Linux for now. Next: open the station's page from co radio search")
    player = shutil.which("mpv")
    if not player:
        install = "brew install mpv" if sys.platform == "darwin" else "sudo apt install mpv"
        raise ExperimentError(f"mpv is not installed, and it does the playing. Next: {install}")
    return player


def _quit() -> bool:
    """End the player and wait until it is gone. False when none was running."""
    if not _mpv("quit"):
        return False
    deadline = time.monotonic() + 5
    while _mpv("get_property", "pid") and time.monotonic() < deadline:
        time.sleep(0.1)
    return True


def _start(player: str, url: str, minutes: int) -> None:
    """Start mpv in the background and return once it is making sound."""
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "radio.log"
    with log.open("wb") as said:
        running = subprocess.Popen(
            [player, *MPV, f"--length={minutes * 60}", f"--input-ipc-server={folder / 'radio.sock'}", "--", url],
            stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True)
    deadline = time.monotonic() + PATIENCE
    while running.poll() is None and time.monotonic() < deadline:
        if ((_mpv("get_property", "time-pos") or {}).get("data") or 0) > 0:
            _mpv("playlist-clear")  # a station's address can list several streams, and --minutes counts for each
            return
        time.sleep(0.2)
    running.kill()
    running.wait()
    last = (log.read_text(encoding="utf-8", errors="replace").strip().splitlines() or ["no sound came"])[-1]
    if "audio device" in last:
        raise ExperimentError(f"mpv found no way to play sound on this computer: {last} Next: check the sound output")
    raise ExperimentError(f"The station does not play now: {last} Next: play another one from co radio search")


@radio_app.command("play", epilog="Example: co radio play STATION_ID --minutes 30")
def play(
    station: str = typer.Argument(..., help="Station ID from co radio search"),
    minutes: int = typer.Option(60, min=1, max=1440, help="Stop by itself after this long"),
):
    """Play a station in the background on this computer. Starts at once, in place of the one that was playing, and returns once it can be heard, or says within about ten seconds that it is dead."""
    try:
        station = str(uuid.UUID(station))
    except ValueError:
        raise ExperimentError(f"{station} is not a station ID. Next: co radio search --help") from None
    found = _directory("stations/byuuid", uuids=station)
    if not found:
        raise ExperimentError(f"The directory has no station {station}. Next: co radio search --help")
    about, url = _station(found[0]), found[0]["url_resolved"] or found[0]["url"]
    if not url.startswith(("http://", "https://")):
        raise ExperimentError(f"{about['name']} has no web stream. Next: play another one from co radio search")
    try:
        player = _need_player()
    except ExperimentError as error:
        raise ExperimentError(f"{error}\nOr listen on the station's page: {about['page'] or url}") from None
    _quit()
    _start(player, url, minutes)
    until = datetime.fromtimestamp(time.time() + minutes * 60).astimezone().isoformat(timespec="minutes")
    (_folder() / "radio.json").write_text(json.dumps({"station": about, "until": until}), encoding="utf-8")
    try:
        _directory(f"url/{station}")  # counts one listener, which is how the directory ranks stations
    except ExperimentError:
        typer.echo("It plays. The directory could not be told, so this listener is not counted.", err=True)
    emit({"playing": True, "station": about, "until": until, "stop": "co radio stop"})


@radio_app.command("now", epilog="Example: co radio now")
def now():
    """Tell whether a station is playing, which one, and the song if the station sends it. Read-only."""
    note = _folder() / "radio.json"
    playing = _mpv("get_property", "time-pos") is not None
    song = (_mpv("get_property", "metadata/by-key/icy-title") or {}).get("data") if playing else None
    last = json.loads(note.read_text(encoding="utf-8")) if note.exists() else {}
    emit({"playing": True, **last, "song": song or None} if playing else
         {"playing": False, **({"last": last} if last else {})})


@radio_app.command("stop", epilog="Example: co radio stop")
def stop():
    """Stop the station. Stops only what co radio play started; other players on this computer are left alone."""
    emit({"stopped": _quit()})

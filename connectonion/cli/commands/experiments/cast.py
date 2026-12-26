"""Google Cast (#4341): show a video, a picture or a page on a TV at home, through the open source catt program.

catt serves the file itself and lives as long as the video plays, so `play` leaves it running and writes down
what it put on which TV. `stop` compares that with what the TV shows now.
"""

import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group

cast_app = group(
    "cast",
    "Google Cast: show a video, a picture or a page on a Google TV or Android TV.",
    "install catt, an open source program, with uv tool install catt (or pipx install catt). Nothing goes on the TV. "
    "This way in is not made or supported by Google. The TV and this computer must be on the same network; a guest "
    "network often blocks it",
    "play ./clip.mp4 --to living-room",
    writes="Runs at once, without --yes: it changes only what your own TV shows, and co cast stop ends it.",
)

VIDEO = {".mp4", ".m4v", ".webm", ".mkv", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wav"}
PICTURE = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}
CONVERT = "Next: ffmpeg -i <file> -c:v libx264 -pix_fmt yuv420p -c:a aac clip.mp4"
WAIT = 45  # seconds; catt itself gives a TV 30 to start playing
TO = typer.Option(None, "--to", help="Which TV: its name, part of it, or its address from devices. Not needed with one TV")


# -- catt ----------------------------------------------------------------------------

def _catt() -> str:
    program = shutil.which("catt")
    if not program:
        raise ExperimentError("The catt program is not installed. Next: uv tool install catt (or pipx install catt)")
    return program


def _direct() -> dict:
    """The environment without a proxy for catt: a TV at home is never behind one, and each try would cost seconds."""
    return {**os.environ, "NO_PROXY": "*", "no_proxy": "*"}


def _run(*words: str) -> str:
    done = subprocess.run([_catt(), *words], capture_output=True, text=True, timeout=120, env=_direct())
    if done.returncode:
        raise ExperimentError(f"The TV did not take it. {_reason(done.stderr)} Next: co cast devices")
    return done.stdout


def _reason(output: str) -> str:
    said = next((line for line in output.splitlines() if line.startswith("Error:")), "catt gave no reason")
    return said.rstrip(".") + "."


def _devices() -> list:
    found = json.loads(_run("scan", "-j")).values()
    return [{"name": one["friendly_name"], "address": one["host"], "model": one["model_name"]}
            for one in found if one["port"] == 8009]  # other ports are groups of speakers


def _plain(name: str) -> str:
    return "".join(letter for letter in name.casefold() if letter.isalnum())


def _find(wanted: Optional[str]) -> str:
    """The TV's address. An address is used as given, which saves looking around the network."""
    if wanted and wanted.count(".") == 3 and wanted.replace(".", "").isdigit():
        return wanted
    devices = _devices()
    if not devices:
        raise ExperimentError("No TV answered. It must be on and on the same network as this computer, and guest networks "
                              "often block this. TVs sold in mainland China often come without Google Cast. "
                              "Next: co cast devices")
    found = [one for one in devices if not wanted or _plain(wanted) in _plain(one["name"])]
    found = [one for one in found if wanted and _plain(wanted) == _plain(one["name"])] or found
    if len(found) == 1:
        return found[0]["address"]
    names = "; ".join(f"{one['name']} ({one['address']})" for one in found or devices)
    raise ExperimentError(f"{'More than one TV fits' if found else f'No TV is called {wanted}'}. Give one with --to: "
                          f"{names}. Next: co cast devices")


def _showing(address: str) -> dict:
    """What the TV says it shows now. catt answers {} for a TV it cannot reach."""
    now = json.loads(_run("-d", address, "info", "-j"))
    if not now:
        raise ExperimentError(f"No TV answers at {address}. Is it on? Next: co cast devices")
    return now


def _was_playing(before: dict) -> Optional[dict]:
    if before["display_name"] in (None, "Backdrop"):  # Backdrop is the TV's own idle screen
        return None
    return {"app": before["display_name"], "title": before["media_metadata"].get("title")}


# -- What co put on which TV ----------------------------------------------------------

def _folder() -> Path:
    from ....environment import global_config_dir

    global_config_dir().mkdir(parents=True, exist_ok=True)
    return global_config_dir()


def _records() -> dict:
    path = _folder() / "cast.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _remember(address: str, record: Optional[dict]) -> None:
    records = _records()
    records.pop(address, None)
    if record:
        records[address] = record
    (_folder() / "cast.json").write_text(json.dumps(records), encoding="utf-8")


def _shown(address: str, what: str, before: dict, pid: Optional[int], **more) -> None:
    now = _showing(address)
    _remember(address, {"what": what, "session": now["session_id"], "content": now["content_id"], "pid": pid})
    emit({"showing": what, "on": address, "was_playing": _was_playing(before), **more, "stop": f"co cast stop --to {address}"})


def _end_serving(record: dict) -> None:
    """End catt if it still hands out the file. Its address answering proves that the process is still ours."""
    try:
        httpx.head(record["content"], timeout=5, trust_env=False)
    except (httpx.ConnectError, httpx.ConnectTimeout):  # ended, or this computer is on another network now
        return
    except httpx.HTTPError:
        pass
    os.kill(record["pid"], signal.SIGTERM)


# -- Commands -------------------------------------------------------------------------

@cast_app.command("devices", epilog="Example: co cast devices")
def devices():
    """List the TVs and other Google Cast screens on this network, with name and address. Takes a few seconds. Read-only."""
    found = _devices()
    emit(found)
    if not found:
        typer.echo("None answered. A TV must be on and on this network. TVs sold in mainland China often come without "
                   "Google Cast.", err=True)


def _file(path: Path, kinds: set, hint: str) -> str:
    if not path.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    if path.suffix.lower() not in kinds:
        raise ExperimentError(f"A TV does not take {path.suffix or 'a file without an ending'} here, only "
                              f"{', '.join(sorted(kinds))}. {hint}")
    return str(path.resolve())


def _serve(address: str, path: str, before: dict, picture: bool = False) -> int:
    """Start catt, which serves the file, and return its process ID once the TV plays the file or has the whole picture."""
    if _was_playing(before):  # catt takes the end of the old video for the end of the new one, and stops serving
        _run("-d", address, "stop")
    with open(_folder() / "cast.log", "w+", encoding="utf-8") as log:
        catt = subprocess.Popen([_catt(), "-d", address, "cast", "--force-default", "--no-subs", path],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=_direct())
        deadline = time.monotonic() + WAIT
        while catt.poll() is None and time.monotonic() < deadline:
            now = {} if picture else json.loads(_run("-d", address, "info", "-j"))
            if now.get("content_id") and now["player_state"] in ("PLAYING", "PAUSED"):
                return catt.pid
            time.sleep(0.3)
        if catt.poll() == 0 and (picture or _showing(address)["idle_reason"] == "FINISHED"):
            return catt.pid
        catt.kill()
        log.seek(0)
        raise ExperimentError(f"The TV did not show the file. {_reason(log.read())} {CONVERT}")


@cast_app.command("play", epilog="Example: co cast play ./clip.mp4 --to living-room")
def play(file: Path = typer.Argument(..., help="A video or sound file on this computer"), to: Optional[str] = TO):
    """Play a video or a sound file on a TV. Starts at once and replaces what is on.

    This computer hands the file to the TV and must stay on until it ends. Anyone on the network could fetch it until then.
    """
    path = _file(file, VIDEO, CONVERT)
    address = _find(to)
    before = _showing(address)
    _shown(address, path, before, _serve(address, path, before))


@cast_app.command("show", epilog="Example: co cast show ./chart.png --to living-room")
def show(picture: Path = typer.Argument(..., help="A picture on this computer: .png, .jpg, .gif or .bmp"),
         to: Optional[str] = TO):
    """Show a picture on a TV. Starts at once and replaces what is on. The file is handed over once, then no longer served."""
    path = _file(picture, PICTURE, "Next: save it as .png")
    address = _find(to)
    before = _showing(address)
    _serve(address, path, before, picture=True)
    _shown(address, path, before, None)


@cast_app.command("page", epilog="Example: co cast page http://192.168.1.20:8000/report --to living-room")
def page(url: str = typer.Argument(..., help="The page's address, as the TV can open it"), to: Optional[str] = TO):
    """Open a web page on a TV. Starts at once and replaces what is on.

    The TV opens the address itself, through DashCast, a free app by an outside developer. No sign-in goes with it.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ExperimentError("Give a whole address, such as http://192.168.1.20:8000/report. Next: co cast page --help")
    if parsed.hostname in ("localhost", "0.0.0.0", "::1") or parsed.hostname.startswith("127."):
        raise ExperimentError(f"On the TV, {parsed.hostname} means the TV. Serve the page on 0.0.0.0 and give this "
                              "computer's own address on the network, such as http://192.168.1.20:8000/report")
    try:
        httpx.get(url, timeout=15, trust_env=False)
    except httpx.HTTPError as error:
        raise ExperimentError(f"The page does not open from here ({type(error).__name__}), so a TV cannot open it either. "
                              "A server that listens on 127.0.0.1 only must listen on 0.0.0.0.") from None
    address = _find(to)
    before = _showing(address)
    _run("-d", address, "cast_site", url)
    _shown(address, url, before, None, note="Sent. A TV does not report whether the page drew well.")


@cast_app.command("stop", epilog="Example: co cast stop  |  co cast stop --to living-room --force")
def stop(to: Optional[str] = TO, force: bool = typer.Option(False, "--force", help="Also stop what co did not start")):
    """Stops what co cast put on the TV, and stops serving the file. Leaves anything else playing unless --force is given."""
    records = _records()
    address = next(iter(records)) if not to and len(records) == 1 else _find(to)
    record = records.get(address)
    if record and record["pid"]:
        _end_serving(record)
    now = _showing(address)
    ours = record and (record["session"], record["content"]) == (now["session_id"], now["content_id"])
    if ours or force:
        _run("-d", address, "stop")
    _remember(address, None)
    emit({"stopped": bool(ours or force), "on": address, "now_playing": None if ours or force else _was_playing(now)})
    if not (ours or force):
        typer.echo("The TV no longer shows anything that co put there, so it was left alone. "
                   f"Next, to stop it anyway: co cast stop --to {address} --force", err=True)

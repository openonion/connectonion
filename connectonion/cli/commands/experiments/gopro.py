"""co gopro (#4249): photos, video and files of a GoPro, through GoPro's documented Open GoPro HTTP API."""

import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import httpx
import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group, request

gopro_app = group(
    "gopro",
    "a GoPro (HERO10 or later) on a USB cable: photo, video, files on the card.",
    "connect the camera with a USB-C cable that carries data and switch it on, then co env set GOPRO_SERIAL <serial number> "
    "(camera: Preferences > About > Camera Info; the last three digits are enough). Without that setting, co looks for the "
    "camera's own Wi-Fi network, which this computer must have joined. No account",
    "status",
    writes="Takes photos and records at once, without a preview. It never deletes from the card.",
)
record_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Starts and stops a video.", epilog="Example: co gopro record start")
gopro_app.add_typer(record_app, name="record")

# Status IDs and values from GoPro's OpenAPI file, gopro.github.io/OpenGoPro/http
BUSY, ENCODING, SECONDS, STORAGE = "8", "10", "13", "33"
STORAGES = {0: "ok", 1: "card full", 2: "no card", 3: "card needs formatting", 4: "card busy", 8: "card swapped"}
MODES = {1000: "video", 1001: "photo", 1002: "time lapse"}
VIDEO, PHOTO = 1000, 1001


def _base() -> str:
    """The camera's own address. GoPro builds the one on USB from the last three digits of the serial number."""
    from ....environment import load_environment, setting

    load_environment()
    serial = (setting("GOPRO_SERIAL") or "").strip()
    if not serial:
        return "http://10.5.5.9:8080"
    if not re.fullmatch(r"[A-Za-z0-9]*[0-9]{3}", serial):
        raise ExperimentError("GOPRO_SERIAL must end in three digits. Next: co env set GOPRO_SERIAL <the serial number>")
    return f"http://172.2{serial[-3]}.1{serial[-2:]}.51:8080"


def _unreachable(base: str) -> ExperimentError:
    if base.startswith("http://10."):
        return ExperimentError("No GoPro answered on its Wi-Fi, 10.5.5.9. Next: connect it by USB, switch it on, and run "
                               "co env set GOPRO_SERIAL <its serial number>. Or join the camera's own Wi-Fi network")
    return ExperimentError(f"No GoPro answered on USB at {base[7:-5]}. It cannot be switched on from here. Next: switch it on, "
                           "check that the cable carries data and that GOPRO_SERIAL is this camera's, then co gopro status")


def _ask(path: str, **params):
    base = _base()
    try:
        return request(f"{base}/{path}", params=params, timeout=10)
    except httpx.TransportError:
        raise _unreachable(base) from None
    except ValueError as error:
        if isinstance(error, ExperimentError):
            raise
        raise ExperimentError(f"What answered at {base[7:]} is not a GoPro. Next: check GOPRO_SERIAL") from None


def _state() -> dict:
    answer = _ask("gopro/camera/state")
    if not isinstance(answer, dict) or not isinstance(answer.get("status"), dict):
        raise ExperimentError("The answer is not a GoPro's state. Next: check GOPRO_SERIAL, or update the camera")
    return answer["status"]


def _wait(done, seconds: float, problem: str):
    """What done(state) returns, once it is something."""
    end = time.monotonic() + seconds
    while True:
        if result := done(_state()):
            return result
        if time.monotonic() > end:
            raise ExperimentError(f"{problem} within {seconds:g} seconds. Look at the camera. Next: co gopro status")
        time.sleep(0.5)


def _idle(state: dict) -> bool:
    return not state.get(BUSY) and not state.get(ENCODING)


def _control() -> None:
    """Ask the camera to obey the cable. One that does already may answer with an error, which GoPro's own SDK ignores too."""
    if not _base().startswith("http://10."):
        try:
            _ask("gopro/camera/control/wired_usb", p=1)
        except ExperimentError as error:
            if not error.status:
                raise


def _ready(mode: int) -> None:
    """Take control, check the card and choose the mode."""
    if _state().get(ENCODING):
        raise ExperimentError("The camera is recording already. Next: co gopro record stop")
    _control()
    storage = _state().get(STORAGE)
    if storage not in (0, -1, None):
        raise ExperimentError(f"Nothing can be saved: {STORAGES.get(storage, storage)}. Next: see to the card, then co gopro status")
    _ask("gopro/camera/presets/set_group", id=mode)
    _wait(_idle, 15, "The camera did not get ready")


def _media() -> list:
    """[(row to show, names of the files behind it)] of the card, newest last. A burst or a time lapse of photos is one row."""
    answer = _ask("gopro/media/list")
    try:
        rows = [(_row(folder["d"], one), _members(one)) for folder in answer["media"] for one in folder["fs"]]
    except (KeyError, TypeError, ValueError):
        raise ExperimentError("The camera's list of files has an unknown shape. Next: update the camera's firmware") from None
    return sorted(rows, key=lambda pair: (pair[0]["taken"], pair[0]["name"]))


def _card() -> list:
    return [row for row, _ in _media()]


def _row(folder: str, one: dict) -> dict:
    if not re.fullmatch(r"\w+/\w+\.\w+", f"{folder}/{one['n']}"):
        raise ValueError  # it becomes a file name on this computer
    taken = datetime.fromtimestamp(int(one["cre"]), timezone.utc)
    return {"name": one["n"], "folder": folder, "taken": f"{taken:%Y-%m-%d %H:%M:%S}",
            "pictures" if "g" in one else "bytes": int(one["s"])}


def _members(one: dict) -> list:
    """G0010008.JPG stands for every picture of group 001: from b to l, without the deleted ones in m."""
    name = one["n"]
    if "g" not in one:
        return [name]
    deleted = {int(number) for number in one.get("m", [])}
    return [f"{name[:4]}{n:04}{name[8:]}" for n in range(int(one["b"]), int(one["l"]) + 1) if n not in deleted]


def _copy(folder: str, name: str, target: Path) -> dict:
    """Copy one file under a temporary name first, so that half a file never looks whole."""
    if target.exists():
        raise ExperimentError(f"{target} exists already. Next: give another --output")
    base, part = _base(), target.with_name(target.name + ".part")
    try:
        with httpx.stream("GET", f"{base}/videos/DCIM/{folder}/{name}", timeout=30) as answer, part.open("wb") as file:
            if answer.status_code != 200:
                raise ExperimentError(f"The camera did not give {name} (HTTP {answer.status_code}). Next: co gopro files")
            if int(answer.headers.get("content-length", 0)) > shutil.disk_usage(target.parent).free:
                raise ExperimentError(f"{name} is larger than the space left in {target.parent}. Next: give another --output")
            for piece in answer.iter_bytes(1 << 20):
                file.write(piece)
        part.rename(target)
    except httpx.TransportError:
        raise ExperimentError(f"The camera stopped sending {name}. It is still on the card. Next: check the cable, then "
                              f"co gopro get {name} --output {target.parent}") from None
    except OSError as error:
        raise ExperimentError(f"Cannot write {target}: {error.strerror}. Next: give another --output") from None
    finally:
        part.unlink(missing_ok=True)
    return {"file": str(target), "bytes": target.stat().st_size}


@gopro_app.command("status", epilog="Example: co gopro status")
def status():
    """Show battery, space left, mode, and whether it is recording. Read-only."""
    state = _state()
    storage = state.get(STORAGE)
    emit({"battery_percent": state.get("70"), "mode": MODES.get(state.get("96"), "unknown"),
          "recording": bool(state.get(ENCODING)), "recorded_seconds": state.get(SECONDS) if state.get(ENCODING) else None,
          "storage": STORAGES.get(storage, "unknown"), "free_gb": round((state.get("54") or 0) / 1e6, 1),
          "video_minutes_left": (state.get("35") or 0) // 60, "photos_left": state.get("34"),
          "too_hot": bool(state.get("6")), "too_cold_to_record": bool(state.get("85"))})


@gopro_app.command("photo", epilog="Example: co gopro photo --output shot.jpg")
def photo(output: Path = typer.Option(..., "--output", "-o", help="New file on this computer, such as shot.jpg")):
    """Take one photo now and copy it here; the camera keeps its own and stays in photo mode. Writes a new file."""
    output = output.expanduser().absolute()
    if output.exists() or not output.parent.is_dir():
        raise ExperimentError(f"{output} exists already, or its folder does not. Next: give another --output")
    _ready(PHOTO)
    before = {row["name"] for row in _card()}
    _ask("gopro/camera/shutter/start")
    new = _wait(lambda state: _idle(state) and [row for row in _card() if row["name"] not in before], 60, "No new photo appeared")
    emit({**_copy(new[0]["folder"], new[0]["name"], output), "on_camera": new})


@record_app.command("start", epilog="Example: co gopro record start")
def record_start():
    """Starts a video at once, with the settings last used for video, and returns when the camera is recording. It records sound too, and goes on until record stop, a full card or an empty battery."""
    _ready(VIDEO)
    _ask("gopro/camera/shutter/start")
    _wait(lambda state: state.get(ENCODING), 10, "The camera did not start to record")
    emit({"recording": True, "next": "co gopro record stop"})


@record_app.command("stop", epilog="Example: co gopro record stop")
def record_stop():
    """Stops the video and names its files on the card. A long video is several files, all listed."""
    recording = _state().get(ENCODING)
    _control()
    _ask("gopro/camera/shutter/stop")
    _wait(_idle, 30, "The video did not finish")
    if not recording:
        return emit({"recording": False, "note": "The camera was not recording."})
    try:
        last = _ask("gopro/media/last_captured").get("file", "")
    except ExperimentError as error:  # HERO11 and older, and LIT HERO, cannot say, and the video is safe all the same
        return emit({"recording": False, "files": None, "note": f"The camera did not name the file (HTTP {error.status}). "
                                                                "Next: co gopro files -n 5"})
    # GX010042.MP4 and GX020042.MP4 are chapters of one video
    emit({"recording": False, "files": [row for row in _card() if (row["name"][:2], row["name"][4:]) == (last[:2], last[4:])]})


@gopro_app.command("files", epilog="Example: co gopro files -n 20")
def files(count: int = typer.Option(20, "-n", min=1, help="How many, the newest ones")):
    """List the newest photos and videos on the card, with the time by the camera's own clock. Read-only."""
    rows = _card()
    emit({"files": rows[-count:], "older_not_shown": max(0, len(rows) - count)})


@gopro_app.command("get", epilog="Example: co gopro get GX010042.MP4 --output clips")
def get(names: List[str] = typer.Argument(..., help="Names from co gopro files. A burst's name brings all its pictures"),
        output: Path = typer.Option(..., "--output", "-o", help="An existing folder on this computer")):
    """Copy files from the card to this computer and leave the card as it is. Writes new files and replaces none."""
    folder = output.expanduser().absolute()
    if not folder.is_dir():
        raise ExperimentError(f"{folder} is not a folder. Next: create it, or give another --output")
    card = {row["name"]: (row["folder"], members) for row, members in _media()}
    unknown = [name for name in names if name not in card]
    if unknown:
        raise ExperimentError(f"There is no {', '.join(unknown)} on the card. Next: co gopro files -n 100")
    emit({"saved": [_copy(place, one, folder / one) for place, members in (card[name] for name in names) for one in members]})

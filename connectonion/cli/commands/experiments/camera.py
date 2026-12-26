"""co camera (#4345): settings, photos, video and files of a camera on a USB cable, through the gphoto2 program."""

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group

camera_app = group(
    "camera",
    "a camera on a USB cable (Canon, Nikon, Sony, Panasonic, Fujifilm and others): settings, photos, video, files.",
    "install gphoto2 (macOS: brew install gphoto2, Linux: apt install gphoto2), connect one camera and switch it on. "
    "No sign-in. co sends your pictures nowhere; when an agent opens "
    "one, its model sees the people in it",
    "devices",
    writes="Changes settings, takes photos and records at once, without a preview. It never deletes from the card.",
)
record_app = typer.Typer(cls=_OneSuggestion, no_args_is_help=True, help="Starts and stops a video.", epilog="Example: co camera record start")
camera_app.add_typer(record_app, name="record")

NAMES = {"aperture": ("aperture", "f-number"), "shutter": ("shutterspeed", "shutterspeed2")}  # what brands call them
LISTED = re.compile(r"FILENAME='(.+)/([^/]+)'(?:.*? FILESIZE= *(\d+))?(?:.*? FILEMTIME=(\d+))?")


def _start(*args, **how) -> subprocess.Popen:
    program = shutil.which("gphoto2")
    if not program:
        raise ExperimentError("gphoto2 is missing. Next: brew install gphoto2 (macOS) or apt install gphoto2 (Linux)")
    return subprocess.Popen([program, *args], stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"}, **how)


def _reason(errors: str) -> str:
    """gphoto2's own first reason, without its advice on writing to its mailing list. Empty when nothing went wrong."""
    found = re.search(r"\*\*\* Error \*\*\*\s+(.+)", errors) or re.search(r"\*\*\* Error \(-?\d+: '(.+)'\)", errors)
    return found[1].strip().rstrip(".") if found else ""


def _failed(errors: str) -> ExperimentError:
    if "claim" in errors:
        return ExperimentError("Another program holds the camera. On a Mac, quit Photos, Image Capture and the maker's app, "
                               "then run killall ptpcamerad and this command right after it, because it comes back. On "
                               "Linux, eject the camera in the file manager. Next: co camera devices")
    return ExperimentError(f"gphoto2 or the camera refused: {_reason(errors) or 'no reason given'}. Next: co camera devices")


def _run(*args, folder: Path = None) -> str:
    if _recording():
        raise ExperimentError("The camera is recording, and answers nothing else. Next: co camera record stop")
    process = _start(*args, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    said, errors = process.communicate()
    if process.returncode or _reason(errors):  # it can fail one step, go on with the next and still exit with 0
        raise _failed(errors)
    return said


def _cameras() -> list:
    """(model, port) of each camera on USB. gphoto2 lists mounted cards too, as disk: ports; those are not cameras."""
    rows = [line.rsplit(None, 1) for line in _run("--auto-detect").splitlines()]
    return [(row[0].strip(), row[1]) for row in rows if len(row) == 2 and row[1].startswith("usb:")]


def _port() -> list:
    """gphoto2's options for the one camera there is."""
    found = _cameras()
    if len(found) != 1:
        raise ExperimentError(f"{len(found) or 'No'} cameras found on USB, and one is needed. Next: connect one, switch it "
                              "on, choose PC remote or PTP in its USB menu, then co camera devices")
    return ["--port", found[0][1]]


def _paths(port: list) -> dict:
    """Every setting of this camera, short name to gphoto2's path."""
    return {path.rsplit("/", 1)[-1]: path for path in _run(*port, "--list-config").splitlines() if path[:1] == "/"}


def _read(port: list, name: str, paths: dict, *before) -> dict:
    """One setting, which gphoto2 prints one 'Label: value' line at a time. before are options to run first."""
    path = next((paths[one] for one in NAMES.get(name, (name,)) if one in paths), None)
    if not path:
        raise ExperimentError(f"This camera has no setting {name} in its present mode. Next: co camera get, to list all")
    lines = [line.partition(": ")[::2] for line in _run(*port, *before, "--get-config", path).splitlines()]
    choices, fields = [value.partition(" ")[2] for label, value in lines if label == "Choice"], dict(lines)
    return {"value": fields.get("Current"), "read_only": fields.get("Readonly") == "1", "path": path, "choices": choices}


@camera_app.command("devices", epilog="Example: co camera devices")
def devices():
    """List the cameras on USB: whether each can take a photo or a video from here, battery and space left. Read-only."""
    found = []
    for model, usb in _cameras():
        port = ["--port", usb]
        about, paths = _run(*port, "--abilities", "--storage-info"), _paths(port)
        found.append({"model": model, "photo": bool(re.search(r": Image$", about, re.M)), "video": bool(_video(paths)),
                      "battery": _read(port, "batterylevel", paths)["value"] if "batterylevel" in paths else None,
                      "free_gb": [round(int(free) / 1e6, 1) for free in re.findall(r"^free=(\d+) KB", about, re.M)]})
    emit(found)


@camera_app.command("get", epilog="Example: co camera get iso shutter aperture  |  co camera get")
def get(names: Optional[List[str]] = typer.Argument(None, help="Such as iso shutter aperture whitebalance; without any, "
                                                                "list the names this camera has")):
    """Show settings of the camera, each with its value and the values it accepts now. Read-only."""
    paths = _paths(port := _port())
    emit({name: _read(port, name, paths) for name in names} if names else sorted(paths))


@camera_app.command("set", epilog="Example: co camera set iso 400  |  co camera set shutter 1/100")
def set_(name: str = typer.Argument(..., help="One setting, such as iso, shutter, aperture"),
         value: str = typer.Argument(..., help="One of the choices co camera get shows for it")):
    """Changes one setting on the camera at once, and prints the old value, so you can put it back."""
    if name in ("movie", "movierecordtarget", "opcode"):  # opcode sends any raw command, also one that formats the card
        raise ExperimentError(f"{name} is not for set. Next: co camera record --help")
    paths = _paths(port := _port())
    was = _read(port, name, paths)
    # gphoto2 takes a number it does not know as a place in the list: aperture 5 would be the sixth choice, f/5.6.
    choices = was["choices"] or [value]
    spelled = value if value in choices else f"f/{value}"
    if spelled not in choices:
        raise ExperimentError(f"{name} accepts: {', '.join(choices)}. Next: co camera set {name} <one of these>")
    now = _read(port, name, paths, "--set-config-value", f"{was['path']}={spelled}")
    emit({"setting": name, "was": was["value"], "asked": spelled, "now": now["value"]})


@camera_app.command("photo", epilog="Example: co camera photo --output test.jpg")
def photo(output: Path = typer.Option(..., "--output", "-o", help="New file here; the camera chooses its ending, and "
                                                                  "with RAW and JPEG there are two files")):
    """Take one photo now and copy it here. Writes a new file. Many cameras hold such a photo in their memory only; for a copy on the card too, first run co camera set capturetarget "Memory card" once."""
    folder, name = output.expanduser().absolute().parent, output.stem
    if not folder.is_dir() or any(one.stem == name for one in folder.iterdir()):
        raise ExperimentError(f"{folder} is no folder, or has a file called {name}. Next: give another --output")
    # Without --keep, gphoto2 deletes the photo from the camera after the download.
    pattern = name.replace("%", "%%") + ".%C"
    _run(*_port(), "--capture-image-and-download", "--keep", "--filename", pattern, folder=folder)
    emit({"saved": sorted(str(one) for one in folder.iterdir() if one.stem == name)})


def _files(port: list) -> list:
    """Everything on the card, numbered in the camera's own order."""
    listed = filter(None, map(LISTED.match, _run(*port, "--parsable", "--list-files").splitlines()))
    return [{"number": number, "name": one[2], "folder": one[1], "bytes": int(one[3] or 0),
             "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(int(one[4] or 0)))} for number, one in enumerate(listed, 1)]


@camera_app.command("files", epilog="Example: co camera files  |  co camera files -n 100")
def files(limit: int = typer.Option(20, "--limit", "-n", min=1, help="How many, counted from the end of the card")):
    """List photos and videos on the card, the last ones in card order: number, name, size and time. Read-only."""
    found = _files(_port())
    emit({"files": found[-limit:], "on_card": len(found)})


@camera_app.command("copy", epilog="Example: co camera copy 12-15 --to clips")
def copy(numbers: str = typer.Argument(..., help="Numbers from co camera files: 12 or 12-15"),
         to: Path = typer.Option(..., "--to", help="Folder on this computer; made if it is not there")):
    """Copy files from the card and check each one's size. The card stays as it is. Writes new files."""
    ends, port = re.fullmatch(r"([1-9]\d*)(?:-(\d+))?", numbers), _port()
    found = _files(port)
    chosen = found[int(ends[1]) - 1:int(ends[2] or ends[1])] if ends else []
    if not chosen:
        raise ExperimentError(f"The card has files 1 to {len(found)}; give 12 or 12-15. Next: co camera files")
    to.mkdir(parents=True, exist_ok=True)
    for one in chosen:
        target = to / one["name"]
        if target.exists():
            raise ExperimentError(f"Stopped at number {one['number']}: {target} is already there, and no file is ever "
                                  "replaced. Next: give the numbers after it, or another --to")
        part, source = to / "co-camera.part", f"{one['folder']}/{one['name']}"
        _run(*port, "--get-file", source, "--filename", part.name, "--force-overwrite", folder=to)
        if part.stat().st_size != one["bytes"]:
            raise ExperimentError(f"{target.name} did not arrive whole, so it is not kept. Next: run the same again")
        part.rename(target)
    emit({"copied": [str((to / one["name"]).absolute()) for one in chosen]})


def _log() -> Path:
    from ....environment import global_config_dir
    return global_config_dir() / "camera-recording.log"


def _recording() -> bool:
    """The gphoto2 of a video holds a lock on its log for as long as it lives."""
    if not _log().exists():  # always so on Windows, which has no fcntl
        return False
    import fcntl

    with open(_log()) as log, contextlib.suppress(BlockingIOError):
        fcntl.flock(log, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    return True


def _video(paths: dict) -> tuple:
    """gphoto2's options that start and stop a video on this camera; empty when it has no way to."""
    if "movierecordtarget" in paths:  # Canon EOS
        return ["--set-config", "viewfinder=1", "--set-config", "movierecordtarget=Card"], \
               ["--set-config", "movierecordtarget=None"]
    return (["--set-config", "movie=1"], ["--set-config", "movie=0"]) if "movie" in paths else ()


@record_app.command("start", epilog="Example: co camera record start  |  co camera record start --limit 1800")
def start(limit: int = typer.Option(600, "--limit", min=1, max=21600, help="Seconds until the video ends by itself")):
    """Starts a video on the camera's own card, of everyone in front of it. It ends at --limit or on co camera record stop."""
    if sys.platform == "win32":
        raise ExperimentError("Recording works from macOS and Linux only. Next: press the button on the camera")
    import fcntl
    import pty

    video = _video(_paths(port := _port()))
    if not video:
        raise ExperimentError("gphoto2 has no way to start a video on this camera, or its dial is not on video. "
                              "Next: turn the dial and try again, or press the camera's own button")
    _log().parent.mkdir(parents=True, exist_ok=True)
    terminal, its_end = pty.openpty()  # into a pipe or a file, gphoto2 would hold its words back
    with open(_log(), "w") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        # gphoto2 has to stay: when it exits it switches a Nikon's live view off, which a video needs.
        process = _start(*port, *video[0], f"--wait-event={limit}s", *video[1], "--wait-event=2s", stdout=its_end, stderr=log,
                         start_new_session=True)
        log.write(f"pid {process.pid}\n")
    os.close(its_end)
    with contextlib.suppress(OSError), open(terminal, errors="replace") as words:  # OSError: gphoto2 has ended
        next((line for line in words if "Waiting for" in line), None)  # it says so once it has asked for the video
    errors = _log().read_text(errors="replace")
    if _reason(errors) or process.poll() is not None:  # after a refusal gphoto2 waits all the same, recording nothing
        process.terminate()
        process.wait()
        raise _failed(errors)
    emit({"recording": True, "ends_by_itself_after_seconds": limit, "next": "co camera record stop"})


@record_app.command("stop", epilog="Example: co camera record stop")
def stop():
    """Stops the video that record start began, at once, and leaves it on the card."""
    if not _recording():
        raise ExperimentError("No video started from here is running; it may have reached its --limit. If the camera still "
                              "records, press its button. Next: co camera files -n 3")
    os.kill(int(re.search(r"^pid (\d+)", _log().read_text(errors="replace"), re.M)[1]), signal.SIGUSR2)
    for _ in range(300):  # gphoto2 ends its wait on that signal, then the video, then itself
        if not _recording():
            break
        time.sleep(0.2)
    else:
        raise ExperimentError("gphoto2 is still at it after a minute, so the video may go on. Next: press the camera's "
                              "button or switch it off, then co camera record stop")
    if trouble := _reason(_log().read_text(errors="replace")):
        raise ExperimentError(f"The camera did not confirm: {trouble}. Next: press its button if it still records")
    emit({"stopped": True, "next": "co camera files -n 3"})

"""co screen (#4295): pictures and video of this Mac's screen, or of one window, with macOS's own screencapture.

A recording outlives the command that started it: screen_recorder.py holds screencapture, ends it at its time
limit or on `co screen stop`, and leaves the result in one small JSON file. That file is locked while it records.
"""

import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ISSUES, ExperimentError, emit

LIMIT = 600      # seconds a recording may run when nobody stops it
LONGEST = 7200
SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
WINDOWS = ('ObjC.import("CoreGraphics"); JSON.stringify(ObjC.deepUnwrap(ObjC.castRefToObject('
           "$.CGWindowListCopyWindowInfo(17, 0))))")  # 17: on screen now, without the desktop's own elements

screen_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    help="Experimental: take a picture or a video of this Mac's screen, or of one window. Problems? Write to "
         f"aaron@openonion.ai or open {ISSUES}. Setup: macOS asks once to allow Screen Recording for the app that runs "
         "co, such as Terminal. A screen can show passwords and private messages, and --window keeps to one window. "
         "Files stay on this Mac. For a web page, co browser take_screenshot needs none of this.",
    short_help="Experimental: take a picture or a video of this Mac's screen, or of one window.",
    epilog="Example: co screen shot --window Terminal --output term.png",
)

WINDOW = typer.Option(None, "--window", "-w", help="One window: its id from windows, or words from its app or title")
DISPLAY = typer.Option(None, "--display", "-d", min=1, help="Which display: 1 is the main one, which is the default")


# -- What macOS allows, and what is on the screen -----------------------------------

def _need_mac() -> None:
    if sys.platform != "darwin":
        raise ExperimentError("Screen capture works on macOS only for now. For a picture of a web page: co browser "
                              f"take_screenshot. To ask for your system, open {ISSUES}")


def _need_screen() -> None:
    """Stop here when macOS would refuse the picture, or hand over one with the windows missing."""
    _need_mac()
    import ctypes

    graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    graphics.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
    if not graphics.CGPreflightScreenCaptureAccess():
        graphics.CGRequestScreenCaptureAccess()  # macOS's own question; it also adds the app to the list in Settings
        raise ExperimentError(
            "macOS does not let this app see the screen yet, and only a person can allow it: System Settings > Privacy "
            "& Security > Screen & System Audio Recording, turn on the app that runs co (Terminal, iTerm, your "
            f"editor), then quit and reopen that app. This opens the page: open '{SETTINGS}'. Next: co screen windows")


def _windows() -> list:
    """Ordinary windows on the current desktop, front to back."""
    listed = subprocess.run(["osascript", "-l", "JavaScript", "-e", WINDOWS], capture_output=True, text=True,
                            timeout=20, check=True)
    windows = []
    for one in json.loads(listed.stdout):
        box = one["kCGWindowBounds"]
        # Layer 0 is where apps put windows; the menu bar and Dock are above it. Apps also keep tiny helper windows.
        if one["kCGWindowLayer"] == 0 and one.get("kCGWindowAlpha", 1) > 0 and min(box["Width"], box["Height"]) >= 40:
            windows.append({"id": one["kCGWindowNumber"], "app": one.get("kCGWindowOwnerName", ""),
                            "title": one.get("kCGWindowName", ""), "x": int(box["X"]), "y": int(box["Y"]),
                            "width": int(box["Width"]), "height": int(box["Height"])})
    return windows


def _find_window(wanted: str) -> dict:
    windows = _windows()
    found = [one for one in windows if str(one["id"]) == wanted] or [
        one for one in windows if wanted.casefold() in f"{one['app']}\n{one['title']}".casefold()]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ExperimentError(f"No window on the current desktop matches {wanted}. A minimised window or one on "
                              "another desktop does not count. Next: co screen windows")
    matches = "; ".join(f"{one['id']} {one['app']}: {one['title']}" for one in found)
    raise ExperimentError(f"{len(found)} windows match {wanted}. Give one id: {matches}. Next: co screen windows")


def _new_file(output: Optional[Path], suffixes: tuple) -> Path:
    """Where to save. screencapture reports success when it could not write, and replaces files, so check first."""
    path = (output or Path(datetime.now().strftime("screen-%Y%m%d-%H%M%S") + suffixes[0])).expanduser().absolute()
    if path.suffix.lower() not in suffixes:
        raise ExperimentError(f"--output must end in {' or '.join(suffixes)}. Next: co screen --help")
    if path.exists():
        raise ExperimentError(f"{path} is already there, and no file is ever replaced. Give another --output. "
                              "Next: co screen --help")
    if not os.access(path.parent, os.W_OK):
        raise ExperimentError(f"Cannot write in {path.parent}. Give another --output. Next: co screen --help")
    return path


def _one_place(window, display) -> None:
    if window and display:
        raise ExperimentError("Give --window or --display, not both: a window is found on any display. "
                              "Next: co screen windows")


# -- Pictures -----------------------------------------------------------------------

@screen_app.command("windows", epilog="Example: co screen windows")
def windows():
    """List the windows you can capture, front to back: id, app, title, place and size in points. Read-only."""
    _need_screen()
    emit(_windows())


@screen_app.command("shot", epilog="Example: co screen shot --window Terminal --output term.png  |  co screen shot")
def shot(
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="New .png or .jpg file; by default "
                                          "screen-<time>.png in this folder"),
    window: Optional[str] = WINDOW,
    display: Optional[int] = DISPLAY,
):
    """Take one picture of the screen, or of one window. Writes a new file and prints its path.

    A window comes out whole even when other windows cover it.
    """
    _one_place(window, display)
    path = _new_file(output, (".png", ".jpg", ".jpeg"))
    _need_screen()
    where = ["-o", "-l", str(_find_window(window)["id"])] if window else ["-D", str(display or 1)]
    kind = "png" if path.suffix.lower() == ".png" else "jpg"
    done = subprocess.run(["screencapture", "-x", "-t", kind, *where, str(path)], capture_output=True, text=True,
                          timeout=60)
    if done.returncode or not path.exists():
        raise ExperimentError(f"macOS took no picture: {' '.join(done.stderr.split()) or 'no reason given'}. "
                              "Next: co screen windows")
    # These exact words, alone, are how co ai knows to look at the picture, as it does for co browser.
    print(f"Screenshot saved to: {path}")


# -- Video --------------------------------------------------------------------------

def _state_file() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "screen-recording.json"


def _read_state() -> tuple:
    """(is one recording now, what the recorder last wrote). The recorder holds the lock for as long as it lives."""
    import fcntl

    try:
        with open(_state_file(), encoding="utf-8") as state:
            try:
                fcntl.flock(state, fcntl.LOCK_SH | fcntl.LOCK_NB)
                running = False
            except BlockingIOError:
                running = True
            text = state.read()
    except FileNotFoundError:
        return False, {}
    try:
        return running, json.loads(text)
    except ValueError:  # read in the middle of a write, or before the first one
        return running, {}


def _wait(until, seconds: float) -> dict:
    """The recorder's state once until(running, state) is true, or the last one seen."""
    deadline = time.monotonic() + seconds
    while True:
        running, state = _read_state()
        if until(running, state) or time.monotonic() > deadline:
            return state
        time.sleep(0.1)


def _saved(state: dict) -> dict:
    if state.get("status") != "saved":
        raise ExperimentError(f"The recording was not saved: {state.get('reason', 'the recorder ended early')}. "
                              "Next: co screen record --help")
    return {name: state[name] for name in ("saved", "seconds", "bytes", "ended", "note") if name in state}


def _record_where(window: Optional[str], display: Optional[int]) -> tuple:
    """screencapture's options for the place to record, and what the caller should know about them."""
    if not window:
        return ["-D", str(display or 1)], None
    found = _find_window(window)
    if int(platform.mac_ver()[0].split(".")[0]) >= 26:
        return ["-o", "-l", str(found["id"])], None
    # Before macOS 26, screencapture takes -l for a video, ignores it and records the whole screen.
    box = ",".join(str(found[side]) for side in ("x", "y", "width", "height"))
    return ["-R", box], ("Before macOS 26 a window's video is the part of the screen where the window was at the start. "
                         "Keep it in front and do not move it.")


@screen_app.command("record", epilog="Example: co screen record --window Terminal --output demo.mp4  |  "
                                     "co screen record --seconds 20 --clicks --output demo.mp4")
def record(
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="New .mp4 or .mov file; by default "
                                          "screen-<time>.mp4 in this folder"),
    seconds: Optional[int] = typer.Option(None, "--seconds", min=1, max=LONGEST,
                                          help="Record this long and wait for the file. Without it, record in the "
                                               "background until co screen stop"),
    limit: Optional[int] = typer.Option(None, "--limit", min=1, max=LONGEST,
                                        help=f"Seconds after which a background recording ends by itself. Default: {LIMIT}"),
    window: Optional[str] = WINDOW,
    display: Optional[int] = DISPLAY,
    clicks: bool = typer.Option(False, "--clicks", help="Show where the mouse is clicked"),
    mic: bool = typer.Option(False, "--mic", help="Record the microphone too; not the sound the Mac plays"),
):
    """Record a video of the screen, or of one window. Writes a new file. It always ends: at --seconds, at --limit, or on co screen stop.

    To film your own work, start without --seconds, do the work, then run co screen stop. One recording at a time.
    """
    _one_place(window, display)
    if seconds and limit:
        raise ExperimentError("Give --seconds to wait for the video, or --limit for one in the background, not both. "
                              "Next: co screen record --help")
    path = _new_file(output, (".mp4", ".mov"))
    _need_screen()
    import fcntl  # not on Windows, which _need_screen has just refused

    where, note = _record_where(window, display)
    options = ["-C", *(["-k"] if clicks else []), *(["-g"] if mic else []), *where]

    state_file = _state_file()
    state_file.parent.mkdir(parents=True, exist_ok=True)
    with open(state_file, "a+", encoding="utf-8") as state:
        try:
            fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ExperimentError("A recording is already running. Next: co screen stop") from None
        if _read_text(state).get("status") == "recording":
            raise ExperimentError("The last recording was cut off and may still be running. Next: co screen stop")
        job = {"output": str(path), "limit": seconds or limit or LIMIT, "options": options, "note": note,
               "raw": str(Path(tempfile.mkdtemp(prefix="co-screen-")) / "recording.mov")}
        # The lock belongs to the open file, so the recorder keeps it after this command has gone.
        subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("screen_recorder.py")),
                          str(state.fileno()), json.dumps(job)], pass_fds=[state.fileno()], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    started = _wait(lambda running, now: not running or now.get("status") == "recording", 30)
    if started.get("status") != "recording":
        emit(_saved(started))
        return
    if not seconds:
        emit({"recording": str(path), "ends_by_itself_after_seconds": job["limit"], **({"note": note} if note else {}),
              "next": "Do the work to film, then run co screen stop."})
        return
    try:
        emit(_saved(_wait(lambda running, now: not running, seconds + 120)))
    except KeyboardInterrupt:
        emit(_stop(started))


def _read_text(state) -> dict:
    state.seek(0)
    try:
        return json.loads(state.read())
    except ValueError:
        return {}


def _stop(state: dict) -> dict:
    os.kill(state["pid"], signal.SIGTERM)
    return _saved(_wait(lambda running, now: not running, 120))


@screen_app.command("stop", epilog="Example: co screen stop")
def stop():
    """Stops the recording, saves the video and prints its path. After one that ended by itself, print that one."""
    _need_mac()
    running, state = _read_state()
    if running:
        emit(_stop(state if "pid" in state else _wait(lambda _, now: "pid" in now, 10)))
    elif state.get("status") == "recording":
        emit(_rescue(state))
    elif state:
        emit({**_saved(state), "note": "Nothing was recording. This is the last one, which had already ended."})
    else:
        raise ExperimentError("Nothing is recording. Next: co screen record --help")


def _rescue(state: dict) -> dict:
    """The recorder was killed, and screencapture may have carried on without it. Its raw file's name finds it."""
    raw = Path(state["raw"])
    subprocess.run(["pkill", "-INT", "-f", str(raw)], check=False)
    deadline = time.monotonic() + 10
    while not raw.exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    _state_file().unlink()
    if not raw.exists():
        raise ExperimentError("The last recording was cut off, for example by a restart, and left no video. "
                              "Next: co screen record --help")
    return {"saved": str(raw), "bytes": raw.stat().st_size,
            "note": f"The recorder had been killed, so the video is here and not at {state['output']}."}

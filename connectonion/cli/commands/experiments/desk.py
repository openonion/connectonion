"""co desk (#4397): is somebody at this computer, from how long ago the keyboard or mouse was used and whether the
screen is locked. No camera. Nothing is written down.
"""

import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from typing import Optional

import typer

from .api import ISSUES, ExperimentError, emit, group

desk_app = group(
    "desk",
    "Your desk: notice when you leave this computer and when you are back.",
    "nothing on macOS, Windows and GNOME; apt install xprintidle on another X11 desktop. It asks the system two things: "
    "how many seconds ago the keyboard or mouse was used, never what was typed, and whether the screen is locked. No "
    "camera and no microphone. Nothing is saved: a line is printed and gone, and it runs only while watch runs. For your "
    "own desk, not for watching other people",
    "watch --away 5",
    writes="Read-only, except that watch runs the commands you give it.",
)

LOOK_EVERY = 5  # seconds between two looks


# -- What the system knows ----------------------------------------------------------

def _mac() -> tuple:
    import ctypes
    import plistlib

    graphics = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    graphics.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    graphics.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    # 1 is the state of the hardware, 0xFFFFFFFF any kind of input (CGEventTypes.h).
    idle = graphics.CGEventSourceSecondsSinceLastEventType(1, 0xFFFFFFFF)
    root = plistlib.loads(subprocess.run(["ioreg", "-n", "Root", "-d1", "-a"], capture_output=True, check=True).stdout)
    return idle, any(user.get("CGSSessionScreenIsLocked", False) for user in root.get("IOConsoleUsers", []))


def _windows() -> tuple:
    import ctypes

    class LastInput(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]

    last = LastInput(ctypes.sizeof(LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    idle = ((ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF) / 1000  # the counter restarts after 49 days
    ctypes.windll.user32.OpenInputDesktop.restype = ctypes.c_void_p
    desktop = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0001)  # refused while the lock screen has the keyboard
    if desktop:
        ctypes.windll.user32.CloseDesktop(ctypes.c_void_p(desktop))
    return idle, not desktop


def _said(*command) -> str:
    """What a program answered, or nothing when it is not there or refused."""
    if not shutil.which(command[0]):
        return ""
    done = subprocess.run(command, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def _linux() -> tuple:
    gnome = _said("gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                  "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime")
    answer = re.search(r"uint64 (\d+)", gnome) or re.fullmatch(r"(\d+)", _said("xprintidle"))
    if not answer:
        raise ExperimentError("This desktop does not say when the keyboard was last used. GNOME does, and any X11 desktop "
                              f"with xprintidle. Next: apt install xprintidle, or ask for your desktop at {ISSUES}")
    locked = _said("loginctl", "show-session", os.environ.get("XDG_SESSION_ID", "auto"), "-p", "LockedHint", "--value")
    return int(answer[1]) / 1000, locked == "yes"


def _look() -> tuple:
    """(seconds since the keyboard or mouse was used, is the screen locked)."""
    return {"darwin": _mac, "win32": _windows}.get(sys.platform, _linux)()


# -- Commands -----------------------------------------------------------------------

@desk_app.command("status", epilog="Example: co desk status")
def status():
    """Print how many seconds ago the keyboard or mouse was used, and whether the screen is locked. Read-only.

    Someone who reads a long page or is in a call uses neither, so a few quiet minutes do not prove that nobody is there.
    """
    idle, locked = _look()
    emit({"idle_seconds": round(idle), "locked": locked})


@desk_app.command("watch", epilog="Example: co desk watch --away 5  |  co desk watch --on-back \"co ai 'What got done?'\"")
def watch(
    away: float = typer.Option(5, "--away", min=0.2, max=240, help="Minutes without keyboard or mouse that count as "
                                                                   "gone. A locked screen counts at once"),
    on_away: Optional[str] = typer.Option(None, "--on-away", help="Command to start each time you leave"),
    on_back: Optional[str] = typer.Option(None, "--on-back", help="Command to start each time you are back"),
    hours: float = typer.Option(12, "--hours", min=0.01, max=24, help="Stop watching after this long"),
):
    """Print one JSON line when you leave and one when you are back, until Ctrl-C or --hours are over. Runs --on-away and --on-back in your shell, if given.

    Back means that the screen was unlocked, or that keyboard or mouse were used in two looks five seconds apart: one
    bump against the desk does not count. It cannot tell who came back, so do not show anything private on it.
    """
    gone, until = None, time.monotonic() + hours * 3600
    used, before = 0, None  # how often input was seen while gone, and when the last one was
    was_locked = False
    while time.monotonic() < until:
        idle, locked = _look()
        now = datetime.now()
        last = now - timedelta(seconds=idle)
        if gone is None and (locked or idle >= away * 60):
            gone, used, before = now if locked else last, 0, last
            _tell("away", now, on_away, {"since": gone.isoformat(timespec="seconds"), "locked": locked})
        elif gone is not None and not locked:
            used += last - before > timedelta(seconds=1)
            before = max(last, before)
            if was_locked or used >= 2:
                _tell("back", now, on_back, {"away_minutes": round((now - gone).total_seconds() / 60, 1)})
                gone = None
        was_locked = locked
        time.sleep(LOOK_EVERY)


def _tell(event: str, now: datetime, command: Optional[str], more: dict) -> None:
    emit({"event": event, "time": now.isoformat(timespec="seconds"), **more})
    sys.stdout.flush()
    if command:  # started and left alone: work that goes on while you are gone must not delay noticing that you are back
        subprocess.Popen(command, shell=True, stdin=subprocess.DEVNULL, stdout=sys.stderr)

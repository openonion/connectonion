"""
Purpose: read a directory with a deadline, so a wedged or privacy-prompting folder can never hang a command (#3489)
LLM-Note:
  Dependencies: imports from [os, threading, time, fnmatch, pathlib] | imported by [useful_tools/wechat.py, cli/commands/wechat_commands.py]
  Data flow: listdir_bounded / glob_bounded / walk_bounded -> the names, or BoundedTimeout whose .reason names the folder and the deadline
  State/Effects: read-only | a read that timed out is remembered for STUCK_SECONDS, so a second call returns at once instead of leaving another thread blocked in open(2)
  Integration: the daemon thread is the only way to bound open(2)/readdir, which cannot be cancelled on macOS; the thread is abandoned, never joined
  Errors: BoundedTimeout (an OSError) carries the readable reason that a caller records; the directory's own errors are re-raised unchanged
"""

from __future__ import annotations

import os
import threading
import time
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable

# A healthy readdir is microseconds; 2 s is a thousandfold headroom while still invisible inside a status run.
DEFAULT_TIMEOUT = 2.0
# How long a timed-out read is remembered. Long enough not to leak a stuck thread per call, short enough
# that granting Full Disk Access (or the volume recovering) is noticed without restarting the process.
STUCK_SECONDS = 30.0

_lock = threading.Lock()
_timed_out: dict[str, tuple[float, str]] = {}


class BoundedTimeout(OSError):
    """A directory read did not return before its deadline; .reason says what was being read and where."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def reset() -> None:
    """Forget the recorded timeouts: call after access may have changed (e.g. Full Disk Access granted)."""
    with _lock:
        _timed_out.clear()


def _bounded(what: str, directory: Path, timeout: float, read: Callable[[], Any]) -> Any:
    """`read()`, or BoundedTimeout when it is still running after `timeout` seconds."""
    key = f"{what}:{directory}"
    now = time.monotonic()
    with _lock:
        remembered = _timed_out.get(key)
        if remembered and now - remembered[0] < STUCK_SECONDS:
            raise BoundedTimeout(remembered[1])
        _timed_out.pop(key, None)

    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["value"] = read()
        except BaseException as error:  # re-raised below, in the caller's thread
            result["error"] = error

    worker = threading.Thread(target=run, name="co-dir-read", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        reason = f"{what} timed out after {timeout:g}s and was skipped: {directory}"
        with _lock:
            _timed_out[key] = (time.monotonic(), reason)
        raise BoundedTimeout(reason)
    if "error" in result:
        raise result["error"]
    return result["value"]


def listdir_bounded(directory: str | Path, timeout: float = DEFAULT_TIMEOUT) -> list[Path]:
    """The entries of one directory; BoundedTimeout instead of waiting forever."""
    path = Path(directory)
    entries = _bounded("listing this folder", path, timeout, lambda: list(os.scandir(path)))
    return [Path(entry.path) for entry in entries]


def glob_bounded(directory: str | Path, pattern: str, timeout: float = DEFAULT_TIMEOUT) -> list[Path]:
    """One directory's matches for `pattern`, sorted; BoundedTimeout when the directory will not list."""
    path = Path(directory)

    def read() -> list[Path]:
        # Listed with os.scandir, not Path.glob: on Python 3.13 pathlib binds its own scandir when it
        # is imported, so a test that wedges os.scandir never reached glob and the timeout went untested.
        try:
            names = [entry.name for entry in os.scandir(path)]
        except (FileNotFoundError, NotADirectoryError):
            return []  # no such folder has no matches, as Path.glob answers
        return sorted(path / name for name in names if fnmatchcase(name, pattern))

    return _bounded(f"listing {pattern}", path, timeout, read)


def walk_bounded(directory: str | Path, pattern: str = "*.db", timeout: float = DEFAULT_TIMEOUT) -> list[Path]:
    """A recursive walk, sorted; BoundedTimeout when it does not finish, so capture can report instead of hang."""
    path = Path(directory)
    return _bounded(f"walking this folder for {pattern}", path, timeout, lambda: sorted(path.rglob(pattern)))

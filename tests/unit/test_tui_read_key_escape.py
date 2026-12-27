"""Exercise real terminal reads without letting a blocked reader hang pytest."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

KEYS = Path(__file__).resolve().parents[2] / "connectonion/tui/keys.py"
READER = """
import json, runpy, sys
read_key = runpy.run_path(sys.argv[1])['read_key']
print(json.dumps([read_key() for _ in range(int(sys.argv[2]))]))
"""


def _settings(fd):
    import termios

    settings = termios.tcgetattr(fd)
    # macOS sets PENDIN itself when a terminal leaves raw mode.
    settings[3] &= ~getattr(termios, "PENDIN", 0)
    return settings


@pytest.mark.skipif(os.name != "posix", reason="requires a PTY")
@pytest.mark.parametrize(("data", "expected"), [
    ("\x1b", ["esc"]),
    ("\x1b[A", ["up"]),
    ("\x1b[B", ["down"]),
    ("\x1b[C", ["right"]),
    ("\x1b[D", ["left"]),
    ("\x1bOD", ["left"]),
    ("\x1b[Z", ["shift+tab"]),
    ("\x1b[200~héllo\n[201~!\x1b[201~z", ["paste:héllo\n[201~!", "z"]),
    ("\x1b[200~\x1b[201~", ["paste:"]),
    ("\x1bx", ["esc", "x"]),
    ("\x1b[", ["esc", "["]),
    ("\x1b[2é", ["esc", "[", "2", "é"]),
    ("\x1bOx", ["esc", "O", "x"]),
    # Complete keys without a name must not leak text: pick() acts on digits.
    ("\x1b[Hx", ["esc", "x"]),
    ("\x1b[3~x", ["esc", "x"]),
    ("\x1b[5~x", ["esc", "x"]),
    ("\x1b[24~x", ["esc", "x"]),
    ("\x1b[1;5Cx", ["esc", "x"]),
    ("\x1bOPx", ["esc", "x"]),
    ("\x1b\x1b[A", ["esc", "up"]),
    ("\x1b\x1b[200~a\x1b[201~", ["esc", "paste:a"]),
    ("a中🙂", ["a", "中", "🙂"]),
    ("\x1bé", ["esc", "é"]),
    ((b"\x1b\xc3", b"\xa9"), ["esc", "é"]),
    ((b"\x1b", b"[A"), ["up"]),
    ((b"\x1b", b"q"), ["esc", "q"]),
])
def test_terminal_keys(data, expected):
    import termios

    master, slave = os.openpty()
    try:
        original = _settings(slave)
        command = [sys.executable, "-X", "utf8", "-c", READER, str(KEYS), str(len(expected))]
        with subprocess.Popen(command, stdin=slave, stdout=subprocess.PIPE) as reader:
            try:
                # Wait for raw mode so startup and canonical input don't affect timing.
                deadline = time.monotonic() + 3
                while termios.tcgetattr(slave)[3] & termios.ICANON:
                    assert reader.poll() is None and time.monotonic() < deadline
                    time.sleep(0.001)
                if isinstance(data, tuple):
                    os.write(master, data[0])
                    time.sleep(0.01)
                    data = data[1]
                else:
                    data = data.encode()
                os.write(master, data)
                output, _ = reader.communicate(timeout=0.5)
            finally:
                if reader.poll() is None:
                    reader.kill()
        assert reader.returncode == 0
        assert json.loads(output) == expected
        assert _settings(slave) == original
    finally:
        os.close(master)
        os.close(slave)


@pytest.mark.skipif(os.name != "posix", reason="requires a PTY")
def test_restore_terminal_on_error(monkeypatch):
    keys = runpy.run_path(str(KEYS))
    master, slave = os.openpty()
    try:
        original = _settings(slave)
        with os.fdopen(slave, "r", closefd=False) as stdin:
            monkeypatch.setattr(sys, "stdin", stdin)
            monkeypatch.setattr(keys["select"], "select", Mock(side_effect=OSError("interrupted")))
            with pytest.raises(OSError, match="interrupted"):
                keys["_read_terminal"](0.01)
        assert _settings(slave) == original
        assert os.get_blocking(slave)
    finally:
        os.close(master)
        os.close(slave)


@pytest.mark.parametrize(("data", "expected"), [
    ("\x1b", ["esc"]),
    ("\x1bx", ["esc", "x"]),
    ("\x1b\xe0H", ["esc", "up"]),
])
def test_windows_escape(monkeypatch, data, expected):
    keys = runpy.run_path(str(KEYS))
    read_key = keys["read_key"]
    chars = list(data)
    console = SimpleNamespace(kbhit=lambda: bool(chars), getwch=lambda: chars.pop(0))
    monkeypatch.setitem(sys.modules, "termios", None)
    monkeypatch.setitem(sys.modules, "msvcrt", console)
    monkeypatch.setitem(read_key.__globals__, "os", SimpleNamespace(name="nt"))
    assert [read_key() for _ in expected] == expected

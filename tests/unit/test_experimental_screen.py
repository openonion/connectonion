"""co screen (#4295): pictures and recordings with macOS's screencapture.

The three macOS programs are small stand-ins on PATH that behave as the real ones were seen to on macOS 15 and 26,
and the recorder is the real background process. tests/e2e/cli/test_screen_journey.py runs all of it on a real Mac.
"""

import json
import os
import signal
import sys

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import screen
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.useful_plugins.image_result_formatter import _is_base64_image

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="co screen refuses Windows before it does anything")

runner = CliRunner()

# Saves on SIGINT, says 0 whether or not it could write, and ends at once when its stdin is closed, as on macOS 15.
SCREENCAPTURE = """#!/usr/bin/env python3
import os, pathlib, select, signal, sys
args, target = sys.argv[1:], pathlib.Path(sys.argv[-1])
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
if os.path.exists(os.environ["FAKE_LOG"] + ".refuse"):
    sys.exit("could not create image from display")
if "-v" in args:
    ended = []
    signal.signal(signal.SIGINT, lambda *_: ended.append(1))
    while not ended and not select.select([sys.stdin], [], [], 0.02)[0]:
        pass
target.write_bytes(b"\\x89PNG\\r\\n\\x1a\\n" if target.suffix == ".png" else b"movie")
"""
AVCONVERT = """#!/usr/bin/env python3
import shutil, sys
args = sys.argv
shutil.copy(args[args.index("--source") + 1], args[args.index("--output") + 1])
"""


def window(number, app_name, title, layer=0, **box):
    return {"kCGWindowNumber": number, "kCGWindowOwnerName": app_name, "kCGWindowName": title, "kCGWindowLayer": layer,
            "kCGWindowAlpha": 1, "kCGWindowBounds": {"X": 10, "Y": 20, "Width": 300, "Height": 200, **box}}


ON_SCREEN = [window(1, "Window Server", "Menubar", layer=24), window(35, "Calculator", "Calculator"),
             window(41, "Terminal", "co — zsh"), window(42, "Terminal", "logs"),
             window(50, "Chrome", "", Width=1, Height=1)]


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """This machine as a Mac on macOS 26 that allows screen recording. Returns what screencapture was asked."""
    bin_folder, log = tmp_path / "bin", tmp_path / "asked"
    bin_folder.mkdir()
    listed = json.dumps(ON_SCREEN)
    for name, text in {"screencapture": SCREENCAPTURE, "avconvert": AVCONVERT,
                       "osascript": f"#!/bin/sh\ncat <<'END'\n{listed}\nEND\n"}.items():
        (bin_folder / name).write_text(text, encoding="utf-8")
        (bin_folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(screen, "_need_mac", lambda: None)
    monkeypatch.setattr(screen, "_need_screen", lambda: None)
    monkeypatch.setattr(screen.platform, "mac_ver", lambda: ("26.7.3", ("", "", ""), "arm64"))
    monkeypatch.chdir(tmp_path)
    yield lambda: log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    running, state = screen._read_state()
    if running:
        os.kill(state["pid"], signal.SIGTERM)


def co(*args):
    result = runner.invoke(app, ["screen", *args])
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout.strip()


# -- Pictures -----------------------------------------------------------------------

def test_a_picture_is_named_in_the_words_co_ai_looks_for(mac, tmp_path):
    result = runner.invoke(app, ["screen", "shot", "--output", "now.png"])
    assert result.stdout == f"Screenshot saved to: {tmp_path / 'now.png'}\n"
    assert result.stderr == ""     # one word more, and co ai sees text and no picture
    assert _is_base64_image(result.stdout)[0]
    assert mac() == [f"-x -t png -D 1 {tmp_path / 'now.png'}"]


def test_a_jpg_is_asked_for_as_a_jpg(mac, tmp_path):
    co("shot", "--output", "now.jpg", "--display", "2")
    assert mac() == [f"-x -t jpg -D 2 {tmp_path / 'now.jpg'}"]


def test_one_window_by_app_title_or_id(mac):
    for number, wanted in enumerate(("calculator", "LOGS", "42")):
        co("shot", "--window", wanted, "--output", f"{number}.png")
    assert [line.split()[4:6] for line in mac()] == [["-l", "35"], ["-l", "42"], ["-l", "42"]]


def test_a_window_that_is_not_there_or_not_the_only_one_is_never_guessed(mac):
    assert "2 windows match terminal. Give one id: 41 Terminal: co — zsh; 42 Terminal: logs" in co("shot", "-w", "terminal")
    assert "No window on the current desktop matches Safari" in co("shot", "-w", "Safari")
    assert mac() == []


def test_windows_leaves_out_the_menu_bar_and_helper_windows(mac):
    assert [one["id"] for one in json.loads(co("windows"))] == [35, 41, 42]


def test_nothing_is_replaced_and_a_bad_place_is_refused_first(mac, tmp_path):
    (tmp_path / "mine.png").write_text("mine", encoding="utf-8")
    assert "is already there" in co("shot", "--output", "mine.png")
    assert (tmp_path / "mine.png").read_text(encoding="utf-8") == "mine"
    assert "Cannot write in" in co("shot", "--output", "nowhere/now.png")
    assert "must end in .png or .jpg" in co("shot", "--output", "now.gif")
    assert "must end in .mp4 or .mov" in co("record", "--output", "now.png")
    assert "not both" in co("shot", "--window", "logs", "--display", "1")
    assert mac() == []


def test_a_refused_picture_is_an_error(mac, tmp_path):
    (tmp_path / "asked.refuse").touch()
    assert "macOS took no picture: could not create image from display" in co("shot")


# -- Video --------------------------------------------------------------------------

def test_a_recording_runs_in_the_background_until_stop(mac, tmp_path):
    started = json.loads(co("record", "--window", "Calculator", "--clicks", "--mic", "--output", "demo.mp4"))
    assert started["recording"] == str(tmp_path / "demo.mp4")
    assert started["ends_by_itself_after_seconds"] == screen.LIMIT
    assert "A recording is already running" in co("record", "--output", "second.mp4")
    saved = json.loads(co("stop"))
    assert saved["saved"] == str(tmp_path / "demo.mp4") and saved["seconds"] >= 1
    assert (tmp_path / "demo.mp4").read_bytes() == b"movie"
    assert not (tmp_path / "second.mp4").exists()
    assert len(mac()) == 1 and mac()[0].startswith("-x -v -C -k -g -o -l 35 ")
    assert "had already ended" in json.loads(co("stop"))["note"]


def test_seconds_waits_for_the_finished_file(mac, tmp_path):
    saved = json.loads(co("record", "--seconds", "1", "--output", "demo.mov"))
    assert saved["saved"] == str(tmp_path / "demo.mov") and 1 <= saved["seconds"] < 5
    assert (tmp_path / "demo.mov").exists()


def test_a_background_recording_ends_at_its_limit(mac, tmp_path):
    co("record", "--limit", "2", "--output", "demo.mov")
    screen._wait(lambda running, _: not running, 20)
    assert (tmp_path / "demo.mov").exists()
    assert json.loads(co("stop"))["saved"] == str(tmp_path / "demo.mov")


def test_before_macos_26_a_window_is_recorded_by_its_place(mac, monkeypatch):
    # screencapture 15 takes -l for a video, says nothing, and records the whole screen.
    monkeypatch.setattr(screen.platform, "mac_ver", lambda: ("15.8.3", ("", "", ""), "arm64"))
    started = json.loads(co("record", "--window", "logs", "--output", "demo.mov"))
    assert "Keep it in front" in started["note"]
    co("stop")
    assert "-R 10,20,300,200" in mac()[0] and "-l" not in mac()[0].split()


def test_a_refused_recording_says_why(mac, tmp_path):
    (tmp_path / "asked.refuse").touch()
    assert "macOS recorded nothing (could not create image from display)" in co("record", "--output", "demo.mp4")
    assert "Nothing" not in co("stop")


def test_stop_ends_a_capture_whose_recorder_was_killed(mac, tmp_path, monkeypatch):
    co("record", "--output", "demo.mp4")
    os.kill(screen._read_state()[1]["pid"], signal.SIGKILL)
    screen._wait(lambda running, _: not running, 10)
    assert "cut off" in co("record", "--output", "next.mp4")
    rescued = json.loads(co("stop"))
    assert os.path.exists(rescued["saved"]) and "demo.mp4" in rescued["note"]
    assert "Nothing is recording" in co("stop")


def test_stop_with_nothing_recorded(mac):
    assert co("stop") == "Nothing is recording. Next: co screen record --help"


# -- What stands in the way ---------------------------------------------------------

@pytest.mark.parametrize("args", [["shot"], ["record"], ["windows"], ["stop"]])
def test_other_systems_are_told_so(args, monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "linux")
    assert co(*args).startswith("Screen capture works on macOS only for now.")


def test_missing_permission_names_the_setting(monkeypatch):
    import ctypes

    class Graphics:
        asked = 0

        def __init__(self, path):
            self.CGPreflightScreenCaptureAccess = lambda: False
            self.CGRequestScreenCaptureAccess = lambda: setattr(Graphics, "asked", Graphics.asked + 1)

    monkeypatch.setattr(screen.sys, "platform", "darwin")
    monkeypatch.setattr(ctypes, "CDLL", Graphics)
    said = co("shot")
    assert "System Settings > Privacy & Security > Screen & System Audio Recording" in said and Graphics.asked == 1

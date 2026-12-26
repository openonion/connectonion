"""co nod (#4352): a question in the AirPods, answered with the head.

The Mac app is a stand-in here: a real process that speaks the same lines over the same socket, with a head that moves
as each test says. nod_gesture.py has its own tests, and tests/e2e/cli/test_nod_journey.py builds the real app on a Mac.
"""

import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import nod
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="co nod refuses Windows before it does anything")

runner = CliRunner()

# Sends 50 samples a second. `head` lists what the head does once a question has been said, each item for 0.7 seconds:
# nod, shake, still, silent for no data, or out for the AirPods taken out. `before` is what it does until then.
HELPER = """
import json, math, os, pathlib, select, socket, sys, time
path, mode = sys.argv[1:]
play, log = json.loads(os.environ["FAKE_HEAD"]), pathlib.Path(os.environ["FAKE_LOG"])
link = socket.socket(socket.AF_UNIX)
link.connect(path)
def say(**words):
    link.sendall(json.dumps(words).encode() + b"\\n")
def questions():
    return len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
say(event="hello", available=play.get("available", True), access=play.get("access", "allowed"))
asked, since, start, out = questions(), 0, time.monotonic(), False
moves = [play.get("before", "still")] * 100
try:                                                       # co nod may hang up at any moment
    if play.get("access") == "denied":
        say(event="failed", reason="not authorized", access="denied")
    while not select.select([link], [], [], 0.02)[0]:      # readable means that co nod has hung up
        now = time.monotonic() - start
        if questions() > asked:
            asked, since, moves = questions(), now, play["head"]
        step = int((now - since) / 0.7)
        doing = moves[min(step, len(moves) - 1)] if step < len(moves) or moves[-1] == "silent" else "still"
        if doing == "out" and not out:
            say(event="disconnected")
            out = True
        if doing == "silent" or out:
            continue
        part = 2 * math.pi * ((now - since) / 0.7 % 1)
        say(event="motion", t=now, pitch=0.3 * (math.cos(part) - 1) / 2 if doing == "nod" else 0.0,
            yaw=0.3 * math.sin(2 * part) if doing == "shake" else 0.0)
except OSError:
    pass
"""
SAY = """#!/usr/bin/env python3
import os, sys, time
if sys.argv[1:] == ["-v", "?"]:
    print("Albert              en_US    # Hello!\\nEddy (Chinese (China mainland)) zh_CN    # Hello")
    sys.exit()
asked = "" if sys.argv[0].endswith("afplay") else sys.stdin.buffer.read().decode("utf-8")
time.sleep(float(os.environ.get("FAKE_SPEECH", "0.1")))
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join([os.path.basename(sys.argv[0]), *sys.argv[1:], asked]) + "\\n")
sys.exit(int(os.environ.get("FAKE_SAY_FAILS", "0")))
"""


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac with the app in place. Call it to say what the head does; it returns what was said aloud."""
    bin_folder, log = tmp_path / "bin", tmp_path / "said"
    bin_folder.mkdir()
    for name in ("say", "afplay"):
        (bin_folder / name).write_text(SAY, encoding="utf-8")
        (bin_folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(nod, "_need_mac", lambda: None)
    (nod._app() / "Contents").mkdir(parents=True)
    (nod._app() / "Contents" / "Info.plist").write_bytes((nod.SOURCE / "Info.plist").read_bytes())
    opened = []

    def play(**head):
        monkeypatch.setenv("FAKE_HEAD", json.dumps(head))
        monkeypatch.setattr(nod, "_open", lambda app, path, mode: opened.append(
            subprocess.Popen([sys.executable, "-c", HELPER, path, mode])))
        return lambda: log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    yield play
    for one in opened:
        assert one.wait(5) == 0    # the app always quits when co nod is done


def co(*args):
    result = runner.invoke(app, ["nod", *args])
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout.strip()


def test_a_nod_is_yes_and_the_word_stands_alone(mac):
    said = mac(head=["still", "nod", "still", "nod"])
    result = runner.invoke(app, ["nod", "ask", "Send this email to Maya?"])
    assert (result.stdout, result.stderr) == ("yes\n", "")
    assert said() == ["say -f - Send this email to Maya?"]


def test_a_shake_is_no(mac):
    mac(head=["still", "shake", "still", "shake"])
    assert co("ask", "Send it?") == "no"


def test_a_nod_while_the_question_is_still_being_said_does_not_count(mac, monkeypatch):
    monkeypatch.setenv("FAKE_SPEECH", "2")
    mac(before="nod", head=["still"])
    result = runner.invoke(app, ["nod", "ask", "Send it?", "--seconds", "2"])
    assert result.stdout == "unclear\n"
    assert "no clear nod or shake within 2 seconds" in result.stderr


def test_airpods_taken_out_or_gone_quiet_are_unclear(mac):
    mac(head=["still", "out"])
    result = runner.invoke(app, ["nod", "ask", "Send it?"])
    assert result.stdout == "unclear\n" and "taken out" in result.stderr
    mac(head=["still", "silent"])
    result = runner.invoke(app, ["nod", "ask", "Send it?"])
    assert result.stdout == "unclear\n" and "stopped sending movement" in result.stderr


def test_nothing_is_asked_when_nobody_could_answer(mac):
    said = mac(before="silent", access="denied")
    assert "Motion & Fitness" in co("ask", "Send it?")
    mac(before="silent", available=False)
    assert "cannot read head movement" in co("ask", "Send it?")
    mac(before="out")
    assert "No head movement is arriving (the AirPods were taken out" in co("ask", "Send it?")
    assert said() == []


def test_chinese_gets_a_chinese_voice_unless_one_is_named(mac):
    said = mac(head=["still", "nod", "still", "nod"])
    co("ask", "把这封邮件发给小美吗？")
    mac(head=["still", "nod", "still", "nod"])
    co("ask", "把这封邮件发给小美吗？", "--voice", "Tingting")
    assert said() == ["say -v Eddy (Chinese (China mainland)) -f - 把这封邮件发给小美吗？",
                      "say -v Tingting -f - 把这封邮件发给小美吗？"]


def test_a_recording_can_be_the_question(mac, tmp_path):
    (tmp_path / "question.mp3").write_bytes(b"sound")
    said = mac(head=["still", "nod", "still", "nod"])
    assert co("ask", "--audio", str(tmp_path / "question.mp3")) == "yes"
    assert said() == [f"afplay {tmp_path / 'question.mp3'} "]
    assert "no such file" in co("ask", "--audio", str(tmp_path / "other.mp3"))
    assert "Give the question as text, or" in co("ask", "Send it?", "--audio", str(tmp_path / "question.mp3"))
    assert "Give the question as text, or" in co("ask", " ")


def test_a_question_that_was_never_heard_gets_no_answer(mac, monkeypatch):
    monkeypatch.setenv("FAKE_SAY_FAILS", "1")
    mac(head=["still", "nod", "still", "nod"])
    assert "could not say the question" in co("ask", "Send it?", "--voice", "Nobody")


def test_test_asks_for_both_and_shows_what_it_saw(mac):
    said = mac(head=["still", "nod", "still"])
    seen = json.loads(co("test", "--seconds", "3"))
    assert seen["nod"]["recognised"] and seen["shake"] == {**seen["shake"], "recognised": False, "answer": "yes"}, seen
    assert [swing["degrees"] for swing in seen["nod"]["up_down"]["swings"]] == pytest.approx([17, 17], abs=2)
    assert [line.split("- ")[1] for line in said()] == ["Please nod.", "Now shake your head."]


def test_status(mac):
    mac(head=["still"])
    assert json.loads(co("status")) == {"app": str(nod._app()), "motion_available": True, "access": "allowed",
                                        "airpods_sending": True}
    mac(before="silent", access="undecided")
    assert json.loads(co("status"))["airpods_sending"] is None


def test_without_the_app_or_with_an_old_one_it_names_setup(mac):
    mac(head=["still"])
    plist = nod._app() / "Contents" / "Info.plist"
    plist.write_bytes(plistlib.dumps({"CFBundleVersion": "0"}))
    assert "from another version of co. Next: co nod setup" in co("ask", "Send it?")
    plist.unlink()
    assert "not here yet. Next: co nod setup" in co("status")


def test_setup_unpacks_the_signed_app_when_co_ships_one(mac, tmp_path, monkeypatch):
    zipped = tmp_path / "signed.zip"
    zipped.write_bytes(b"zip")
    ran = []

    def run(*command):
        ran.append(command[0])
        if command[0] == "ditto":
            (Path(command[-1]) / nod.APP / "Contents").mkdir(parents=True)
            (Path(command[-1]) / nod.APP / "Contents" / "new").touch()

    monkeypatch.setattr(nod, "SIGNED", zipped)
    monkeypatch.setattr(nod, "_run", run)
    assert json.loads(co("setup"))["installed"] == str(nod._app())
    assert ran == ["ditto", "codesign"]
    assert [one.name for one in (nod._app() / "Contents").iterdir()] == ["new"]   # the old one is gone


def test_other_systems_are_told_at_once(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert "macOS 14 or later" in co("ask", "Send it?")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(nod.platform, "mac_ver", lambda: ("13.7", ("", "", ""), "arm64"))
    assert "This Mac has macOS 13.7" in co("status")


def test_the_app_says_why_it_reads_motion():
    # Without this text macOS ends the app at the first reading.
    plist = plistlib.loads((nod.SOURCE / "Info.plist").read_bytes())
    assert "nod is yes" in plist["NSMotionUsageDescription"]
    assert plist["CFBundleExecutable"] == "nod" and plist["CFBundleName"] + ".app" == nod.APP

"""co nod (#4352): ask a question out loud and take a nod or a shake of the head as the answer, with AirPods.

macOS gives head movement only to an app, so nod_helper/ holds a small one. This module puts it on the Mac, opens it,
speaks the question, and reads the movement it passes on over a Unix socket. nod_gesture.py says what the movement was.
"""

import json
import platform
import plistlib
import re
import selectors
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import CONTACT, ISSUES, ExperimentError, emit
from .nod_gesture import measure, recognise

SOURCE = Path(__file__).with_name("nod_helper")
SIGNED = SOURCE / "ConnectOnion-Nod.zip"   # made by scripts/sign_nod_helper.sh; without it, setup builds the app here
APP = "ConnectOnion Nod.app"
SILENCE = 1.5       # seconds without movement data that mean the AirPods are out or gone
MOTION_SETTING = "System Settings > Privacy & Security > Motion & Fitness, turn on ConnectOnion Nod"

nod_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    help="Experimental: ask your user a yes or no question in their AirPods, and they answer with a nod or a shake of "
         f"the head. Problems? Write to {CONTACT} or open {ISSUES}. Setup: a Mac with macOS 14 or later, AirPods with "
         "head tracking (Pro, Max, or 3rd generation and later) connected to it, and co nod setup once, which builds a "
         "small Mac app with Apple's free Command Line Tools (xcode-select --install); macOS asks once to allow motion. "
         "Head movement is not saved or sent anywhere.",
    short_help="Experimental: ask a yes or no question in the user's AirPods; they nod or shake their head.",
    epilog='Example: co nod ask "Send this email to Maya?"',
)

SECONDS = typer.Option(8, "--seconds", min=2, max=60, help="How long to wait for the answer once the question has ended")


# -- The Mac app that reads the movement ---------------------------------------------

def _need_mac() -> None:
    if sys.platform != "darwin":
        raise ExperimentError("AirPods give head movement to a Mac only, with macOS 14 or later. "
                              "Next: ask the question in the chat")
    if int(platform.mac_ver()[0].split(".")[0]) < 14:
        raise ExperimentError(f"This Mac has macOS {platform.mac_ver()[0]}, and AirPods head movement needs macOS 14 or "
                              "later. Next: ask the question in the chat")


def _app() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "apps" / APP


def _version(folder: Path):
    plist = folder / "Info.plist"
    return plistlib.loads(plist.read_bytes())["CFBundleVersion"] if plist.exists() else None


def _need_app() -> Path:
    app = _app()
    there = _version(app / "Contents")
    if not there:
        raise ExperimentError("The small Mac app that reads the AirPods is not here yet. Next: co nod setup")
    if there != _version(SOURCE):
        raise ExperimentError("The small Mac app that reads the AirPods is from another version of co. "
                              "Next: co nod setup")
    return app


def _run(*command) -> None:
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True, timeout=300)
    if done.returncode:
        raise ExperimentError(f"{Path(str(command[0])).name} failed: {' '.join((done.stderr or done.stdout).split())[-600:]}. "
                              "Next: co nod setup --help")


def _build(app: Path) -> None:
    """Compile the app from the source in this package and sign it for this Mac only."""
    if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode:
        raise ExperimentError("Building the small Mac app needs Apple's Command Line Tools. Next: xcode-select --install, "
                              "then co nod setup")
    program = app / "Contents" / "MacOS" / "nod"
    program.parent.mkdir(parents=True)
    shutil.copy(SOURCE / "Info.plist", app / "Contents" / "Info.plist")
    _run("xcrun", "swiftc", "-O", "-swift-version", "5", "-target", f"{platform.machine()}-apple-macos14.0",
         SOURCE / "nod.swift", "-o", program)
    _run("codesign", "--force", "--sign", "-", app)


@contextmanager
def _helper(mode: str):
    """The app, opened and talking. It quits when this ends, whatever the reason."""
    app = _need_app()
    folder = Path(tempfile.mkdtemp(prefix="co-nod-"))   # only this user can open it
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    link = None
    try:
        server.bind(str(folder / "s"))
        server.listen(1)
        server.settimeout(20)
        _open(app, str(folder / "s"), mode)
        try:
            link, _ = server.accept()
        except TimeoutError:
            raise ExperimentError("macOS opened ConnectOnion Nod, but it did not answer. It needs a person signed in at "
                                  "this Mac, not only an SSH session. Next: co nod setup") from None
        yield _Listening(link)
    finally:
        if link:
            link.close()
        server.close()
        shutil.rmtree(folder, ignore_errors=True)


def _open(app: Path, path: str, mode: str) -> None:
    # Through `open`, so that macOS asks about ConnectOnion Nod and remembers the answer for it, whatever ran co.
    _run("open", "-n", "-g", app, "--args", path, mode)


class _Listening:
    """What the app has said so far."""

    def __init__(self, link):
        link.setblocking(False)
        self._link, self._rest = link, b""
        self._selector = selectors.DefaultSelector()
        self._selector.register(link, selectors.EVENT_READ)
        self.samples, self.last = [], None
        self.available = self.access = self.lost = None

    def read(self, seconds: float = 0.05) -> None:
        """Take in what arrives within `seconds`."""
        if not self._selector.select(seconds):
            return
        try:
            data = self._link.recv(65536)
        except ConnectionResetError:
            data = b""
        if not data:
            self.lost = self.lost or "ConnectOnion Nod closed"
            time.sleep(seconds)   # a closed link is always ready to read
            return
        *lines, self._rest = (self._rest + data).split(b"\n")
        for line in lines:
            self._take(json.loads(line))

    def _take(self, said: dict) -> None:
        self.access = said.get("access", self.access)
        if said["event"] == "hello":
            self.available = said["available"]
        elif said["event"] == "motion":
            self.samples.append((said["t"], said["pitch"], said["yaw"]))
            self.last, self.lost = time.monotonic(), None
        elif said["event"] == "disconnected":
            self.lost = "the AirPods were taken out or disconnected"
        elif said["event"] == "failed":
            self.lost = f"macOS stopped the movement data: {said['reason']}"

    def gone(self):
        """Why no movement is arriving any more, or None while it is."""
        if self.lost:
            return self.lost
        if self.last and time.monotonic() - self.last > SILENCE:
            return "the AirPods stopped sending movement, so they may be out or in a call"
        return None

    def until(self, ready, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while not ready() and time.monotonic() < deadline:
            self.read()
        return bool(ready())

    def start(self) -> None:
        """Return once movement arrives, or say what a person has to do first."""
        self.until(lambda: self.available is not None or self.lost, 10)
        if self.available is False:
            raise ExperimentError("This Mac cannot read head movement from headphones. Next: ask the question in the chat")
        # The first time, macOS shows a question on the screen, and a person needs a moment to answer it.
        self.until(lambda: self.samples or self.lost or self.access in ("denied", "restricted"),
                   60 if self.access == "undecided" else 6)
        if self.samples:
            return
        if self.access in ("denied", "restricted"):
            raise ExperimentError("macOS does not let ConnectOnion Nod read head movement. A person can allow it: "
                                  f"{MOTION_SETTING}. Next: co nod status")
        reason = f" ({self.lost})" if self.lost else ""
        raise ExperimentError(f"No head movement is arriving{reason}. Put the AirPods in, choose them as this Mac's sound "
                              "output, and answer macOS if it asks about motion. Next: co nod status")


# -- Asking --------------------------------------------------------------------------

def _speaker(question: str, voice: Optional[str], audio: Optional[Path]) -> subprocess.Popen:
    """Start saying the question on the Mac's sound output."""
    if audio:
        return subprocess.Popen(["afplay", str(audio)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    voice = voice or _chinese_voice(question)
    speaking = subprocess.Popen(["say", *(["-v", voice] if voice else []), "-f", "-"], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    speaking.stdin.write(question.encode("utf-8"))
    speaking.stdin.close()
    return speaking


def _chinese_voice(question: str) -> Optional[str]:
    """A Mac set to English skips Chinese words, so Chinese needs a voice of its own."""
    if not re.search(r"[\u4e00-\u9fff]", question) or re.search(r"[\u3040-\u30ff]", question):   # kana is Japanese
        return None
    voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=20).stdout
    found = re.search(r"^(.+?)\s+zh_CN\s", voices, re.MULTILINE)
    return found[1] if found else None


def _ask(heard: _Listening, question: str, seconds: float, voice=None, audio=None) -> tuple:
    """(yes, no or unclear, why it is unclear, the movement after the question)."""
    speaking = _speaker(question, voice, audio)
    try:
        while speaking.poll() is None:
            heard.read()
    finally:
        if speaking.poll() is None:
            speaking.kill()
            speaking.wait()
    if speaking.returncode:
        raise ExperimentError("macOS could not say the question. Check --voice with: say -v '?', or the --audio file. "
                              "Next: co nod ask --help")
    # Only movement after the question counts. One sample stays as the place the head started from.
    start = max(len(heard.samples) - 1, 0)
    deadline = time.monotonic() + seconds
    while True:
        heard.read()
        after = heard.samples[start:]
        answer, gone = recognise(after), heard.gone()
        if answer:
            return answer, None, after
        if gone:
            return "unclear", gone, after
        if time.monotonic() > deadline:
            return "unclear", f"no clear nod or shake within {seconds:g} seconds", after


@nod_app.command("ask", epilog='Example: co nod ask "Send this email to Maya?"  |  co nod ask --audio question.mp3')
def ask(
    question: Optional[str] = typer.Argument(None, help="A question that yes or no answers, said in the Mac's own voice"),
    seconds: int = SECONDS,
    voice: Optional[str] = typer.Option(None, "--voice", help="One of the Mac's voices; say -v '?' lists them. Default: "
                                        "the Mac's own choice, and a Chinese voice for Chinese"),
    audio: Optional[Path] = typer.Option(None, "--audio", help="Play this recording as the question, such as one that co "
                                         "elevenlabs say made in the user's own voice"),
):
    """Says the question and prints one word: yes for a nod, no for a shake, unclear for anything else. Changes nothing.

    Read the word, not the exit code, which is 0 for all three. After unclear nobody has agreed to anything: ask once
    more or ask in the chat. Only movement after the question has ended counts.
    """
    if bool(question and question.strip()) == bool(audio):
        raise ExperimentError("Give the question as text, or a recording of it with --audio. Next: co nod ask --help")
    if audio and not audio.expanduser().is_file():
        raise ExperimentError(f"--audio {audio}: no such file. Next: check the path")
    _need_mac()
    with _helper("listen") as heard:
        heard.start()
        answer, why, _ = _ask(heard, question, seconds, voice, audio and audio.expanduser())
    print(answer)
    if why:
        typer.echo(f"Unclear: {why}.", err=True)


@nod_app.command("test", epilog="Example: co nod test")
def test(seconds: int = SECONDS):
    """Try it: a voice asks for a nod, then for a shake, and this prints what was recognised and how far the head moved. Read-only."""
    _need_mac()
    seen = {}
    with _helper("listen") as heard:
        heard.start()
        for wanted, words in (("yes", "Please nod."), ("no", "Now shake your head.")):
            answer, why, after = _ask(heard, words, seconds)
            seen["nod" if wanted == "yes" else "shake"] = {
                "recognised": answer == wanted, "answer": answer, **({"why": why} if why else {}), **measure(after)}
    emit(seen)


@nod_app.command("status", epilog="Example: co nod status")
def status():
    """Shows whether the small Mac app is here, whether macOS allows motion, and whether AirPods are sending movement. Read-only."""
    _need_mac()
    with _helper("look") as heard:
        heard.until(lambda: heard.available is not None or heard.lost, 10)
        if heard.available and heard.access == "allowed":
            heard.until(lambda: heard.samples or heard.lost, 4)
    emit({"app": str(_app()), "motion_available": heard.available, "access": heard.access,
          "airpods_sending": bool(heard.samples) if heard.access == "allowed" else None})


@nod_app.command("setup", epilog="Example: co nod setup")
def setup():
    """Puts the small Mac app that reads the AirPods in co's own folder. Changes nothing else; run it again after an update.

    When this copy of co has no ready-made app, it is built here from source with Apple's free Command Line Tools.
    """
    _need_mac()
    with tempfile.TemporaryDirectory(prefix="co-nod-") as folder:
        fresh = Path(folder) / APP
        if SIGNED.exists():
            _run("ditto", "-x", "-k", SIGNED, folder)
            _run("codesign", "--verify", "--strict", fresh)
        else:
            _build(fresh)
        place = _app()
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(place, ignore_errors=True)
        shutil.move(fresh, place)
    emit({"installed": str(_app()), "from": "the signed app in co" if SIGNED.exists() else "source, built on this Mac",
          "next": "Put the AirPods in and run co nod test. The first time, macOS asks on the screen to allow motion."})

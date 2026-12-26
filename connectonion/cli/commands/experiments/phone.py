"""A phone from the shell (#4216, #4321): read its screen, tap, type, and watch it live.

agent-device (Callstack, MIT) reads and taps, on real phones and on simulators. The live window is
scrcpy for Android, and Device Hub, part of Xcode 27, for iPhone and Apple Watch.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from enum import Enum
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

INSTALL = "npm install -g agent-device"
NOTE = "This acts on the phone at once, as its owner. A tap can send, buy or delete, and co cannot undo it."
# Lines that only help someone running agent-device by hand.
NOISE = ("Opened: ", "Session state: ", "Page: ", "Snapshot: ", "Collapsed ", "Building Apple runner", "Warning: ios snapshots are slow",
         "Warning: Simulator AX snapshot")

Which = typer.Option(None, "--device", "-d", help="Which one, by its name in devices; needed only when several are connected")
Yes = typer.Option(False, "--yes", help="Do it; otherwise preview")


def _program() -> list[str]:
    found = shutil.which("agent-device")
    if not found:
        raise ExperimentError(f"agent-device is not installed. It needs Node 22.12 or later. Next: {INSTALL}")
    if not found.lower().endswith((".cmd", ".bat")):
        return [found]
    # On Windows npm installs a .cmd, and cmd.exe would run an & inside typed text as a command. Node would not.
    script, node = Path(found).parent / "node_modules/agent-device/bin/agent-device.mjs", shutil.which("node")
    if not node or not script.is_file():
        raise ExperimentError(f"Cannot run agent-device safely here. Next: {INSTALL}")
    return [node, str(script)]


def _environment() -> dict:
    """agent-device stays running between commands, so it gets its own settings and none of co's saved keys."""
    from ....environment import load_environment, process_environment

    load_environment()
    return {**process_environment(), **{name: os.environ[name] for name in os.environ if name.startswith("AGENT_DEVICE_")}}


def _run(command: list[str], seconds: int = 300, text: str = None):
    try:
        return subprocess.run(command, input=text, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=seconds, env=_environment())
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer in {seconds} seconds. The phone may be locked or asleep, and the action may "
                              "still have happened: look at the screen before repeating it.") from None


class Phone:
    """One kind of phone, in co's words and in agent-device's."""

    def __init__(self, name: str, platform: str, missing: str):
        self.name, self.platform, self.missing = name, platform, missing

    def ask(self, *args: str, text: str = None, seconds: int = 300) -> str:
        """One agent-device command."""
        result = _run([*_program(), *args], seconds=seconds, text=text)
        if result.returncode:
            raise self.explain(result.stderr or result.stdout)
        return result.stdout

    def pick(self, device: Optional[str]) -> dict:
        """The one phone to use: the one co is using already, else the real phone that is connected.

        The choice is made here because agent-device, left to choose, takes a simulator over the real phone
        beside it, and starts one if it is off.
        """
        phones = self.held(device)
        if not phones:
            phones = [one for one in self.devices() if not device or device in (one["name"], one["id"])]
            if not device:
                real = [one for one in phones if one["real"]]
                phones = [one for one in real or phones if one["on"]] or real
        if not phones:
            raise ExperimentError(f"{self.nothing()} Next: co {self.name} devices")
        if len(phones) > 1:
            raise ExperimentError(f"Several phones are connected: {', '.join(one['name'] for one in phones)}. "
                                  f"Next: add --device \"{phones[0]['name']}\"")
        return phones[0]

    def choose(self, device: Optional[str]) -> list[str]:
        """The words that send a command to that phone, in a session of co's own."""
        one = self.pick(device)
        words = ["--platform", self.platform, "--session"]
        if "session" in one:
            return [*words, one["session"]]
        return [*words, f"co-{self.name}-" + re.sub(r"[^A-Za-z0-9]+", "-", one["id"]),
                "--serial" if self.platform == "android" else "--udid", one["id"]]

    def held(self, device: Optional[str]) -> list[dict]:
        """The phones co is using now."""
        listed = json.loads(self.ask("session", "list", "--json"))["data"]["sessions"]
        phones = [{"session": one["name"], "name": one["device"], "id": one["id"]}
                  for one in listed if one["name"].startswith(f"co-{self.name}-")]
        return [one for one in phones if not device or device in (one["name"], one["id"])]

    def devices(self) -> list[dict]:
        """Real phones first: a Mac with Xcode lists dozens of simulators that are switched off."""
        listed = json.loads(self.ask("devices", "--platform", self.platform, "--json"))["data"]["devices"]
        return [{"name": one["name"], "id": one["id"], "real": one["kind"] == "device", "on": bool(one.get("booted")),
                 "system": one.get("osVersion")}
                for one in sorted(listed, key=lambda one: (one["kind"] != "device", not one.get("booted")))]

    def nothing(self) -> str:
        """Why no phone was found, as far as this computer can tell."""
        if self.platform == "android" and "unauthorized" in _run(["adb", "devices"], seconds=30).stdout:
            return "The phone is connected but has not allowed this computer. Unlock it and accept \"Allow USB debugging\"."
        return self.missing

    def explain(self, printed: str) -> ExperimentError:
        """agent-device's reason, with the next step as a co command."""
        found = re.search(r"Error \((\w+)\): (.*)", printed)
        code, said = found.groups() if found else ("", printed.strip()[-300:] or "agent-device failed without a message.")
        if code == "DEVICE_NOT_FOUND":
            return ExperimentError(f"{self.nothing()} Next: co {self.name} devices")
        if "adb not found" in said:
            return ExperimentError("adb, Google's tool for reaching an Android phone, is missing. "
                                   "Next: brew install --cask android-platform-tools")
        if "focused=true" in said:
            return ExperimentError(f"No field is in use. Name one with --into. Next: co {self.name} screen")
        if "Selector did not match" in said:
            return ExperimentError(f"Nothing on the screen says exactly that. Next: co {self.name} screen")
        said = re.sub(r"`?(?:agent-device )?snapshot(?: -i)?`?", f"co {self.name} screen", said)
        said = said.replace("Act on one ref with a command that takes refs, such as press:", "use one of these:")
        said = re.sub(r"agent-device apps --platform \w+", f"co {self.name} apps --all", said)
        return ExperimentError(said if "Next:" in said else f"{said} Next: co {self.name} screen")

    def show(self, one: list[str], printed: str = None) -> None:
        """What is on the screen now: one item a line, each with a ref such as @e5."""
        printed = printed or self.ask("snapshot", "-i", *one)
        typer.echo("\n".join(line for line in printed.splitlines() if line.strip() and not line.startswith(NOISE)))

    def act(self, yes: bool, what: str, body: dict, device: Optional[str], *steps: list, text: str = None) -> None:
        """Preview, or take the steps, then print the screen that came of them.

        agent-device can print what changed instead, but it can look too early: a tap that opened a new page
        a moment later came back as nothing changed. A second look at the whole screen does not miss that.
        """
        if mutation(yes, f"{what} on {self.name}", body, target={"device": device} if device else None):
            one = self.choose(device)
            if "--udid" in one:
                # Not in use yet. The first time, Xcode builds a helper app, which outlasts what open would wait for.
                typer.echo("Getting the iPhone ready. The first time takes a few minutes.", err=True)
                self.ask("prepare", "ios-runner", "--timeout", "900000", *one, seconds=960)
            for step in steps:
                self.ask(*step, *one, text=text if "--text-stdin" in step else None)
            self.show(one)


def _target(value: str) -> list[str]:
    """A ref from screen, a point such as 540,1200, or the words on the thing itself."""
    if re.fullmatch(r"@e\d+(-s\d+)?", value):
        return [value]
    if re.fullmatch(r"\d+,\d+", value):
        return value.split(",")
    return [f"text={json.dumps(value, ensure_ascii=False)}"]


def _picture(path: Path, co: str) -> Path:
    target = path.expanduser().resolve()
    if not target.parent.is_dir():
        raise ExperimentError(f"No folder {target.parent}. Next: {co} screenshot ./now.png")
    if target.suffix.lower() != ".png":
        raise ExperimentError(f"{target.name} has to end in .png. Next: {co} screenshot ./now.png")
    return target


class Direction(str, Enum):
    down, up, left, right = "down", "up", "left", "right"


def _group(name: str, description: str, setup: str, example: str, effect: str = (
        "Reading runs at once; anything that touches the phone previews until --yes, and then prints the screen that "
        "came of it.")) -> typer.Typer:
    """The usual experimental group, with help that fits a phone: it prints a screen, not a provider's JSON."""
    from .api import ISSUES

    app = group(name, description, setup, example)
    app.info.help = (f"Experimental: {description} Problems? Write to aaron@openonion.ai or open {ISSUES}. "
                     f"{effect} Setup: {setup}.")
    return app


def _commands(app: typer.Typer, phone: Phone, example_app: str, example_text: str) -> None:
    """The same commands for every phone, so an agent learns them once."""
    co = f"co {phone.name}"

    @app.command("devices", epilog=f"Example: {co} devices")
    def devices():
        """List the phones this computer can reach, and simulators. Read-only."""
        found = phone.devices()
        emit(found)
        if not found:
            typer.echo(phone.nothing(), err=True)

    @app.command("apps", epilog=f"Example: {co} apps")
    def apps(everything: bool = typer.Option(False, "--all", help="Include the apps that came with the phone"),
             device: Optional[str] = Which):
        """List installed apps, with the ID that open takes. Read-only."""
        one = phone.choose(device)
        phone.show(one, phone.ask("apps", *(["--all"] if everything else []), *one))

    @app.command("screen", epilog=f"Example: {co} screen")
    def screen(device: Optional[str] = Which):
        """Print what is on the screen as text, each item with a ref such as @e5 for tap. Read-only."""
        phone.show(phone.choose(device))

    @app.command("screenshot", epilog=f"Example: {co} screenshot ./now.png")
    def screenshot(path: Path = typer.Argument(..., help="Where to save the PNG"), device: Optional[str] = Which):
        """Save a picture of the screen, for what the text leaves out: photos, maps, games. Writes only that file."""
        target = _picture(path, co)
        phone.ask("screenshot", str(target), *phone.choose(device))
        typer.echo(str(target))

    @app.command("open", epilog=f"Example: {co} open {example_app} --yes")
    def open_app(app_or_url: str = typer.Argument(..., metavar="APP_OR_URL", help="App ID from apps, or a link"),
                 device: Optional[str] = Which, yes: bool = Yes):
        """Open an app or a link on the phone only with --yes, then print its first screen. Changes what the phone shows."""
        phone.act(yes, "Open", {"open": app_or_url}, device, ["open", app_or_url, "--no-snapshot"])

    @app.command("tap", epilog=f'Example: {co} tap @e5 --yes  |  {co} tap "{example_text}" --yes  |  {co} tap 540,1200 --yes')
    def tap(target: str = typer.Argument(..., help="A ref from screen (@e5), the exact words on it, or a point (x,y)"),
            hold: bool = typer.Option(False, "--hold", help="Press and hold instead"),
            device: Optional[str] = Which, yes: bool = Yes):
        """Tap one thing only with --yes, then print the new screen. Runs what it hits: it can send, buy or delete."""
        phone.act(yes, "Press and hold" if hold else "Tap", {"target": target, "note": NOTE}, device,
                  ["longpress" if hold else "press", *_target(target), "--settle"])

    @app.command("type", epilog=f'Example: {co} type "coffee" --into @e7 --yes  |  {co} type "coffee" --enter --yes')
    def type_text(text: str = typer.Argument(..., help="What to type; it replaces what the field holds"),
                  into: Optional[str] = typer.Option(None, help="The field: a ref, its words or a point; omitted uses the "
                                                                "one in use"),
                  enter: bool = typer.Option(False, "--enter", help="Then press Enter, which can search, submit or send"),
                  device: Optional[str] = Which, yes: bool = Yes):
        """Fill in one field only with --yes, then print the new screen. Changes that field, in any language."""
        field = _target(into) if into else ["focused=true editable=true"]
        phone.act(yes, "Type", {"text": text, "into": into or "the field in use", "enter": enter}, device,
                  ["fill", *field, "--text-stdin", "--settle"], *([["keyboard", "enter"]] if enter else []), text=text)

    @app.command("swipe", epilog=f"Example: {co} swipe down --yes")
    def swipe(direction: Direction = typer.Argument(..., help="Where to go: down shows what is further down"),
              device: Optional[str] = Which, yes: bool = Yes):
        """Scroll the screen only with --yes, then print what came into view. Changes only what the phone shows."""
        phone.act(yes, "Scroll", {"direction": direction.value}, device, ["scroll", direction.value, "--settle"])

    @app.command("back", epilog=f"Example: {co} back --yes")
    def back(device: Optional[str] = Which, yes: bool = Yes):
        """Go back one step only with --yes, then print the screen. Changes what the phone shows."""
        phone.act(yes, "Go back", {}, device, ["back", "--settle"])

    @app.command("home", epilog=f"Example: {co} home --yes")
    def home(device: Optional[str] = Which, yes: bool = Yes):
        """Go to the home screen only with --yes. Changes what the phone shows; apps keep running."""
        if mutation(yes, f"Go to the home screen on {phone.name}", {}, target={"device": device} if device else None):
            phone.ask("home", *phone.choose(device))
            # No look at the screen here: on an iPhone, looking brings the last opened app back to the front.
            typer.echo(f"On the home screen. Open an app with {co} open.")

    @app.command("close", epilog=f"Example: {co} close")
    def close(device: Optional[str] = Which):
        """Let go of the phone when you are done. The app on it stays open. Changes nothing else on the phone."""
        for one in phone.held(device):
            phone.ask("close", "--session", one["session"])
        typer.echo("Let go of the phone.")


def _live_android(device: Optional[str]) -> None:
    program = shutil.which("scrcpy")
    if not program:
        raise ExperimentError("scrcpy, the live window for Android, is not installed. Next: brew install scrcpy")
    command = [program, "--window-title", "co android live", "--no-audio", "--serial", ANDROID.pick(device)["id"]]
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as said:
        window = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True,
                                  env=_environment())
        time.sleep(2)  # a phone that is missing or refuses shows up at once
        if window.poll() is None:
            return
        said.seek(0)
        errors = [line for line in said.read().splitlines() if "ERROR" in line]
    reason = errors[0].split("ERROR:")[-1].strip() if errors else "it closed at once"
    raise ExperimentError(f"scrcpy could not show the phone: {reason}. Next: co android devices")


def _devicectl(*args: str) -> dict:
    """Xcode's own tool for real Apple devices. Only its JSON file is a stable answer, so read that."""
    if not shutil.which("xcrun"):
        raise ExperimentError("This needs a Mac with Xcode 27. Next: install Xcode from the App Store")
    with tempfile.TemporaryDirectory() as folder:
        answer = Path(folder) / "answer.json"
        result = _run(["xcrun", "devicectl", *args, "--json-output", str(answer)], seconds=120)
        if result.returncode:
            lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
            raise ExperimentError(f"Xcode's devicectl failed: {lines[0] if lines else 'no reason given'} "
                                  "Unlock the device and keep it near this Mac. Next: xcrun devicectl list devices")
        return json.loads(answer.read_text(encoding="utf-8")).get("result", {}) if answer.exists() else {}


def _apple(platform: str, what: str, device: str = None) -> list[dict]:
    """Paired iPhones or watches, as devicectl lists them; with device, the one of that name or ID."""
    found = []
    for one in _devicectl("list", "devices").get("devices", []):
        # Xcode 27 keeps these under properties and is retiring the names older versions use.
        new = one.get("properties", {})
        hardware = new.get("hardware") or one.get("hardwareProperties", {})
        name = new.get("state", {}).get("name") or one.get("deviceProperties", {}).get("name")
        system = new.get("software", {}).get("osVersionNumber", {}).get("stringValue") or \
            one.get("deviceProperties", {}).get("osVersionNumber")
        simulated = "simulated" in (hardware.get("fidelity"), hardware.get("reality"))
        if platform in (hardware.get("osPlatform"), hardware.get("platform")) and not simulated:
            found.append({"name": name, "id": one["identifier"], "udid": hardware.get("udid"),
                          "model": hardware.get("marketingName"), "system": system})
    if device:
        found = [one for one in found if device in (one["name"], one["id"], one["udid"])]
    if not found:
        raise ExperimentError(f"No {what} found{f' called {device}' if device else ''}. Pair it with this Mac in Xcode's "
                              "Device Hub, and unlock it. Next: xcrun devicectl list devices")
    return found


def _one(found: list[dict], co: str) -> dict:
    if len(found) > 1:
        names = ", ".join(str(one["name"]) for one in found)
        raise ExperimentError(f"Several are paired: {names}. Next: {co} --device \"{found[0]['name']}\"")
    return found[0]


def _live_apple(platform: str, what: str, co: str, device: Optional[str]) -> str:
    """Device Hub opens one device's live screen from a link."""
    one = _one(_apple(platform, what, device), f"{co} live")
    if _run(["open", f"devices://device/open?id={one['id']}"], seconds=30).returncode:
        raise ExperimentError("The live window is Device Hub, which comes with Xcode 27. "
                              "Next: update Xcode in the App Store and open it once")
    return one["name"]


ANDROID = Phone("android", "android", "No Android phone found. On the phone, turn on USB debugging in Developer options, "
                                      "connect the cable and allow this computer.")
IPHONE = Phone("iphone", "ios", "No iPhone found. Pair it with this Mac in Xcode's Device Hub, turn on Developer Mode in "
                                "its Privacy & Security settings, and unlock it.")

android_app = _group(
    "android",
    "Android phone: see its screen, tap, type and watch it live.",
    f"turn on USB debugging on the phone and connect it; {INSTALL}, plus adb (brew install --cask "
    "android-platform-tools) and, for live, brew install scrcpy",
    'tap "Continue" --yes',
)
iphone_app = _group(
    "iphone",
    "iPhone: see its screen, tap, type and watch it live, from a Mac.",
    f"pair the iPhone with a Mac that has Xcode and turn on Developer Mode; {INSTALL}; then co env set "
    "AGENT_DEVICE_IOS_TEAM_ID with your Apple team ID, which signs the small helper app Apple requires on the phone",
    'tap "Continue" --yes',
)
watch_app = _group(
    "watch",
    "Apple Watch: take a screenshot and watch it live, from a Mac.",
    "pair the watch with a Mac in Xcode's Device Hub and turn on Developer Mode; live needs Xcode 27 and watchOS 27. "
    "Apple gives no way to tap on a real watch from a command; in the live window a person can",
    "screenshot ./watch.png",
    "It changes nothing on the watch by itself.",
)
_commands(android_app, ANDROID, "com.android.settings", "Network & internet")
_commands(iphone_app, IPHONE, "com.apple.Preferences", "General")


@android_app.command("live", epilog="Example: co android live")
def android_live(device: Optional[str] = Which):
    """Show the phone's screen in a window, live, for the person watching. Changes nothing on the phone by itself."""
    _live_android(device)
    typer.echo("The phone is in a window called co android live. Clicks and keys in it reach the phone.")


@iphone_app.command("live", epilog="Example: co iphone live")
def iphone_live(device: Optional[str] = Which):
    """Show the iPhone's screen in Device Hub, live, for the person watching. Changes nothing on the phone by itself."""
    name = _live_apple("iOS", "iPhone", "co iphone", device)
    typer.echo(f"{name} is opening in Device Hub. Clicks and keys in it reach the phone, and the phone shows this Mac is "
               "in control.")


@watch_app.command("devices", epilog="Example: co watch devices")
def watch_devices():
    """List the Apple Watches paired with this Mac. Read-only."""
    emit(_apple("watchOS", "Apple Watch"))


@watch_app.command("screenshot", epilog="Example: co watch screenshot ./watch.png")
def watch_screenshot(path: Path = typer.Argument(..., help="Where to save the PNG"), device: Optional[str] = Which):
    """Save a picture of the watch's screen. Wake the watch first: asleep, it is slow to answer. Writes only that file."""
    target = _picture(path, "co watch")
    one = _one(_apple("watchOS", "Apple Watch", device), "co watch screenshot ./watch.png")
    _devicectl("device", "capture", "screenshot", "--device", one["id"], "--destination", str(target))
    typer.echo(str(target))


@watch_app.command("live", epilog="Example: co watch live")
def watch_live(device: Optional[str] = Which):
    """Show the watch's screen in Device Hub, live, for the person watching. Changes nothing on the watch by itself."""
    name = _live_apple("watchOS", "Apple Watch", "co watch", device)
    typer.echo(f"{name} is opening in Device Hub. Wake the watch if the picture does not come.")

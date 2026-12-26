"""co lego (#4282): run a Python program on a LEGO hub that has Pybricks firmware, through pybricksdev.

A hub whose Bluetooth connection is lost goes on with its program and cannot be found again until that program ends.
So the command that starts a program also stops it, whatever else happens to that command.
"""

import asyncio
import codecs
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

LEGO = "00001623-1212-efde-1623-785feabcd123"   # LEGO Wireless Protocol: Move, City, Technic, and older SPIKE firmware
SPIKE = "0000fd02-0000-1000-8000-00805f9b34fb"  # LEGO's SPIKE Prime protocol
SCAN = 5  # seconds
BUTTON = "press the button on the hub"
PYBRICKS_SITE = "https://pybricks.com/learn/getting-started/install-pybricks/"

lego_app = group(
    "lego",
    "LEGO robots: send a Python program to a hub over Bluetooth, run it, and read what it prints.",
    "the hub needs Pybricks firmware, which takes the place of LEGO's own. A person installs it once, and can go back, "
    f"with the steps at {PYBRICKS_SITE}. Then run pip install pybricksdev where co is installed. Programs are "
    "written with the pybricks library, docs.pybricks.com. LEGO did not make or approve this",
    "run robot.py --seconds 20",
    writes="run starts the robot and previews until --yes. stop acts at once.",
)

FILE = typer.Argument(..., exists=True, dir_okay=False, help="Your Python program for the hub")


def _pybricksdev():
    os.environ.setdefault("TQDM_DISABLE", "1")  # no progress bar between the program's own lines
    try:
        import pybricksdev.compile as compiler
        import pybricksdev.connections.pybricks as connections
    except ImportError:
        raise ExperimentError("Pybricks' own tools are not installed. Next: pip install 'connectonion[lego]'") from None
    return compiler, connections


def _compile(file: Path) -> int:
    """The size of the compiled program, with the files it imports. The hub's own compiler finds the mistakes."""
    compiler, _ = _pybricksdev()
    try:
        return len(asyncio.run(compiler.compile_multi_file(str(file), 6)))
    except subprocess.CalledProcessError as error:
        said = error.stderr if isinstance(error.stderr, str) else (error.stderr or b"").decode("utf-8", "replace")
        raise ExperimentError(f"{file} does not compile: {said.strip()} Next: fix it, then co lego check {file}") from None


async def _scan() -> list:
    """[(hub as printed, the device to connect to)] for every LEGO hub that is on and waiting."""
    from bleak import BleakScanner
    from pybricksdev.ble.pybricks import PYBRICKS_SERVICE_UUID

    hubs = []
    for device, seen in (await BleakScanner.discover(timeout=SCAN, return_adv=True)).values():
        services = {one.lower() for one in seen.service_uuids}
        firmware = "pybricks" if PYBRICKS_SERVICE_UUID in services else "lego" if services & {LEGO, SPIKE} else None
        if firmware:
            hubs.append(({"name": seen.local_name, "address": device.address, "signal_dbm": seen.rssi,
                          "firmware": firmware}, device))
    return sorted(hubs, key=lambda hub: -hub[0]["signal_dbm"])


def _choose(hubs: list, wanted: Optional[str]):
    """The one hub to run on. Never a guess: the wrong robot would start to move."""
    fits = [hub for hub in hubs if not wanted or wanted.lower() in ((hub[0]["name"] or "").lower(), hub[0]["address"].lower())]
    ready = [hub for hub in fits if hub[0]["firmware"] == "pybricks"]
    if len(ready) == 1:
        return ready[0]
    if ready:
        names = ", ".join(f"{hub['name']} ({hub['address']})" for hub, _ in ready)
        raise ExperimentError(f"{len(ready)} hubs are on: {names}. Next: name one with --hub")
    if fits:
        raise ExperimentError(f"{fits[0][0]['name']} still has LEGO's own firmware, which cannot run Python sent by co. "
                              f"A person changes that once, and can change it back. Next: {PYBRICKS_SITE}")
    raise ExperimentError(f"No {f'hub called {wanted}' if wanted else 'LEGO hub'} was heard. Switch it on, and close "
                          "other apps that are connected to it. Next: co lego hubs")


def _bluetooth(work):
    """Run the coroutine, and say in one line when the radio or the hub fails."""
    from bleak.exc import BleakError

    try:
        return asyncio.run(work)
    except (BleakError, OSError, RuntimeError, TimeoutError) as error:
        raise ExperimentError(f"Bluetooth: {str(error) or type(error).__name__}. If a robot still moves, {BUTTON}. "
                              "Next: check that Bluetooth is on, then co lego hubs") from error


def _running_file() -> Path:
    """Exists, with a fresh time, for as long as a program that co started is running. Removing it stops the program."""
    from ....environment import global_config_dir

    return global_config_dir() / "lego-running"


async def _stop_asked() -> None:
    while _running_file().exists():
        _running_file().touch()
        await asyncio.sleep(0.3)


async def _run(hub, file: Path, seconds: float) -> str:
    """Run the file on a connected hub, and say how it ended. The program never outlives this function."""
    await hub.download(str(file))
    _running_file().parent.mkdir(parents=True, exist_ok=True)
    _running_file().touch()
    program = asyncio.ensure_future(hub.run(None, line_handler=False))  # waits until it ends
    asked = asyncio.ensure_future(_stop_asked())
    try:
        done, _ = await asyncio.wait({program, asked}, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        if program in done:
            program.result()
            return "by itself"
        return "stopped" if asked in done else "time limit"
    finally:
        asked.cancel()
        _running_file().unlink(missing_ok=True)
        if not program.done():
            await hub.stop_user_program()
            await asyncio.wait_for(program, 5)


async def _connect_and_run(file: Path, seconds: float, wanted: Optional[str]) -> dict:
    chosen, device = _choose(await _scan(), wanted)
    hub = _pybricksdev()[1].PybricksHubBLE(device)
    await hub.connect()
    text, printed = codecs.getincrementaldecoder("utf-8")("replace"), []

    def show(data: bytes) -> None:
        printed.append(text.decode(data).replace("\r\n", "\n"))
        print(printed[-1], end="", flush=True)

    hub.stdout_observable.subscribe(show)
    try:
        ended = await _run(hub, file, seconds)
    finally:
        await hub.disconnect()
    failed = re.search(r"^Traceback.*\n(?: .*\n)*(\S.*)", "".join(printed), re.MULTILINE)
    return {"ended": ended, "hub": chosen["name"], **({"error": failed[1].strip()} if failed else {})}


@lego_app.command("hubs", epilog="Example: co lego hubs")
def hubs():
    """List the LEGO hubs that are switched on nearby, and whether each has Pybricks firmware. Read-only."""
    _pybricksdev()
    found = [hub for hub, _ in _bluetooth(_scan())]
    emit({"hubs": found, **({} if found else {"note": "A hub shows up when it is on, close, and not connected to "
                                              "another app or running a program."})})


@lego_app.command("check", epilog="Example: co lego check robot.py")
def check(file: Path = FILE):
    """Compile a program for the hub and name the first mistake, without a hub. Read-only."""
    emit({"file": str(file), "compiles": True, "bytes": _compile(file)})


@lego_app.command("run", epilog="Example: co lego run robot.py --seconds 20  |  co lego run robot.py --seconds 20 --yes")
def run(file: Path = FILE,
        seconds: float = typer.Option(30, min=1, max=3600, help="Stop the program after this long"),
        hub: Optional[str] = typer.Option(None, "--hub", help="Name or address from hubs, when more than one is on"),
        yes: bool = typer.Option(False, "--yes", help="Start the robot; without it, only show the plan")):
    """Send a program to the hub and run it. Starts only with --yes. Prints what the program prints, then one JSON line on how it ended.

    When this command ends, for any reason it can still handle, the program and the motors stop.
    """
    plan = {"file": str(file), "bytes": _compile(file), "stops_after_seconds": seconds}
    if not mutation(yes, "run on the hub", plan, note="Motors may start at once, so the robot needs room. Stop it with "
                    "co lego stop, or with the button on the hub."):
        return
    if _running_file().exists() and time.time() - _running_file().stat().st_mtime < 3:
        raise ExperimentError("A program is running already. Next: co lego stop")
    # A caller that runs out of patience sends SIGTERM. Treat it as Ctrl-C, so that the motors are stopped too.
    signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    emit(_bluetooth(_connect_and_run(file, seconds, hub)))


@lego_app.command("stop", epilog="Example: co lego stop")
def stop():
    """Stops the program that co lego run started, from any terminal, and its motors with it."""
    running = _running_file()
    if not running.exists() or time.time() - running.stat().st_mtime > 3:
        raise ExperimentError("No co lego run is under way on this computer. If the robot still moves, its connection was "
                              f"lost, and it cannot be reached by radio until its program ends. Next: {BUTTON}")
    running.unlink()
    emit({"stopping": True, "note": "The motors stop within a second. The co lego run command prints how it ended."})

"""Minecraft (#4277): build on the user's own Java Edition server, over the RCON it already has.

RCON answers in words and cannot say which block stands where. So before a build, the server itself copies the
place into empty space in the End, and undo copies it back, chests and their contents included.
"""

import json
import math
import re
import time
from contextlib import contextmanager
from itertools import product

import typer

from .api import ExperimentError, emit, group, key, mutation, text_file
from .minecraft_rcon import Rcon

minecraft_app = group(
    "minecraft",
    "Minecraft: look at your own Java Edition server, build on it and undo the build.",
    "in the server's server.properties set enable-rcon=true and an rcon.password, and restart it. Then "
    "co env set MINECRAFT_RCON localhost:25575 and co env set MINECRAFT_RCON_PASSWORD <password> --secret. Building "
    "needs Minecraft 1.21.5 or later. Single-player games and Bedrock Edition have no RCON",
    "build castle.txt --at 100,64,100",
)

LONGEST = 128  # blocks along each side of a build
PART = 16      # the server gets boxes of at most 16x16x16, so it keeps ticking between them
SPARE = (480, 0, 0)  # empty space in the End, between its main island and the outer ones
WORLD, END = "minecraft:overworld", "minecraft:the_end"
LINE = re.compile(r"((?:-?\d{1,4}\s+){3}(?:(?:-?\d{1,4}\s+){3})?)([a-z][a-z0-9_.:/-]*(?:\[[a-z0-9_=,]+\])?)")
READS = re.compile(r"(list|seed|help|version|locate|data get|time query|tick query|forceload query)\b")


def _boxes(low, high):
    """The parts of a box, as (corner, opposite corner)."""
    for start in product(*(range(low[i], high[i] + 1, PART) for i in range(3))):
        yield start, tuple(min(start[i] + PART - 1, high[i]) for i in range(3))


def _size(low, high) -> list:
    return [high[i] - low[i] + 1 for i in range(3)]


def _at(*corners) -> str:
    return " ".join(str(number) for corner in corners for number in corner)


def _plan(path: str, at: str) -> list:
    """The file's lines as (corner, opposite corner, block), moved to where the build stands."""
    if not re.fullmatch(r"-?\d+,-?\d+,-?\d+", at):
        raise ExperimentError(f"--at {at} is not a place. Give x,y,z in whole blocks, such as 100,64,100 (F3 shows yours)")
    base, plan = [int(part) for part in at.split(",")], []
    for number, line in enumerate(text_file(path).splitlines(), 1):
        line = line.split("#")[0].strip()
        found = LINE.fullmatch(line)
        if found:
            spots = [int(place) + base[i % 3] for i, place in enumerate(found[1].split())]
            plan.append((tuple(map(min, spots[:3], spots[-3:])), tuple(map(max, spots[:3], spots[-3:])), found[2]))
        elif line:
            raise ExperimentError(f"{path} line {number} is not a block. Write x y z block, or x y z x2 y2 z2 block for a "
                                  "whole box, such as 0 0 0 6 4 0 stone_bricks. Next: co minecraft build --help")
    if not plan:
        raise ExperimentError(f"{path} has no blocks in it. Next: co minecraft build --help")
    return plan


def _need_loaded(server: Rcon, low, high) -> None:
    if not _loaded(server, WORLD, low, high):
        area = _at((low[0], low[2]), (high[0], high[2]))
        raise ExperimentError("Nobody is near that place, so the server has not loaded it. Stand there, or run this and "
                              f"repeat: co minecraft run \"forceload add {area}\" --yes (forceload remove ends it)")


def _loaded(server: Rcon, world: str, low, high) -> bool:
    corners = {(x, low[1], z) for a, b in _boxes(low, high) for x in (a[0], b[0]) for z in (a[2], b[2])}
    return all(server.tell(f"execute in {world} if loaded {_at(one)}", "Test") == "Test passed" for one in corners)


def _count(server: Rcon, world: str, low, high) -> int:
    """How many blocks in a box are not air: the server compares each part with itself, skipping air."""
    answers = [server.tell(f"execute in {world} if blocks {_at(*part, part[0])} masked", "Test passed")
               for part in _boxes(low, high)]
    return sum(int(re.search(r"\d+", answer)[0]) for answer in answers)


def _copy(server: Rcon, low, high, corner, world: str, other: str) -> None:
    """Copy a box to a corner in another world. strict wakes no block, so sand and water stay as they are."""
    for one, two in _boxes(low, high):
        there = [corner[i] + one[i] - low[i] for i in range(3)]
        server.tell(f"clone from {world} {_at(one, two)} to {other} {_at(there)} strict", "Successfully", "No blocks")


@contextmanager
def _spare(server: Rcon, low, high):
    """The place in the End where the ground under the latest build is kept, loaded while it is used."""
    top = [corner + side - 1 for corner, side in zip(SPARE, _size(low, high))]
    chunks = f"{SPARE[0]} {SPARE[2]} {top[0]} {top[2]}"
    server.tell(f"execute in {END} run forceload add {chunks}", "Marked", "No chunks")
    for _ in range(60):
        if _loaded(server, END, SPARE, top):
            break
        time.sleep(0.5)
    try:
        yield SPARE, top
    finally:
        server.tell(f"execute in {END} run forceload remove {chunks}", "Unmarked", "No chunks")


def _latest(address: str, *change):
    """The build that undo would take back on this server, after saving a change to it."""
    from ....environment import global_config_dir

    path = global_config_dir() / "minecraft-builds.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if change:
        saved[address] = change[0]
        path.write_text(json.dumps(saved), encoding="utf-8")
    return saved.get(address)


@minecraft_app.command("status", epilog="Example: co minecraft status")
def status():
    """Show who is playing, the server's version and the time of day in its world. Read-only."""
    server = Rcon()
    most, players = re.search(r"max(?: of)? (\d+) players online:(.*)", server.tell("list", "There are")).groups()
    version = server.ask("version")  # since 1.21.6; RCON joins the lines of an answer without a break
    number = re.search(r"\bid = (.+?)\s*name = ", version)
    clock = server.ask("time query daytime")
    if not re.search(r"\d", clock):  # 26.1 gave the question a new name
        clock = server.tell("time query minecraft:day", "The time", "Timeline")
    ticks = int(re.findall(r"\d+", clock)[-1]) % 24000
    emit({"players": players.strip().split(", ") if players.strip() else [], "most": int(most),
          "version": number[1] if number else None if version.endswith("<--[HERE]") else version[:80],
          "time_of_day": f"{(ticks // 1000 + 6) % 24:02}:{ticks % 1000 * 60 // 1000:02}"})


@minecraft_app.command("run", epilog='Example: co minecraft run "time query day"  |  co minecraft run "time set day" --yes')
def run(command: str = typer.Argument(..., help='One server command, in quotes, such as "time set day" or "give Sam bread 5"'),
        yes: bool = typer.Option(False, help="Run a command that can change something; otherwise preview")):
    """Send one server command and print its answer. Runs commands that only read, such as list or seed, at once; every other one previews until --yes."""
    command = command.strip().removeprefix("/")
    if not command or "\n" in command or len(command.encode()) > 1400:
        raise ExperimentError("Give one command of at most 1400 bytes on one line. Next: co minecraft run --help")
    note = "It runs with the owner's rights: even stop, ban or kill act at once. co minecraft undo covers builds only"
    if not READS.match(command) and not mutation(yes, "Run a Minecraft server command", {"command": command}, note=note):
        return
    answer = Rcon().ask(command)
    if answer.endswith("<--[HERE]"):
        raise ExperimentError(f"Minecraft did not understand it: {answer[:400]}\nNext: co minecraft run \"help\"")
    emit({"command": command, "answer": answer})


@minecraft_app.command("build", epilog="Example: co minecraft build castle.txt --at 100,64,100 --yes")
def build(file: str = typer.Argument(..., help="Text file, one line each: x y z block, or x y z x2 y2 z2 block to fill a box; "
                                               "x is east, y is up, z is south, # starts a comment; - reads stdin"),
          at: str = typer.Option(..., help="Where 0 0 0 of the file goes: x,y,z in the overworld"),
          yes: bool = typer.Option(False, help="Build it; otherwise preview")):
    """Place the blocks in a file. Changes the world with --yes, after copying what stands there so co minecraft undo can bring it back. The preview shows the size, the blocks, and how many blocks are there now."""
    plan, server = _plan(file, at), Rcon()
    # One block more on every side: a build also changes its neighbours, such as grass that dies under a floor.
    low = [min(one[i] for one, _, _ in plan) - 1 for i in range(3)]
    high = [max(two[i] for _, two, _ in plan) + 1 for i in range(3)]
    size = [side - 2 for side in _size(low, high)]
    if max(size) > LONGEST:
        raise ExperimentError(f"The build is {size[0]}x{size[1]}x{size[2]}, and {LONGEST} a side is the most. "
                              "Next: split the file and build it in turns")
    _need_loaded(server, low, high)
    blocks = {}
    for one, two, block in plan:
        if block not in blocks:
            server.tell(f"execute in {WORLD} if block {_at(one)} {block}", "Test")
        blocks[block] = blocks.get(block, 0) + math.prod(_size(one, two))
    body = {"size": size, "from": [n + 1 for n in low], "to": [n - 1 for n in high], "blocks": blocks,
            "standing_there_now": _count(server, WORLD, low, high)}
    note = ("Players see this at once, and one standing inside can be walled in. co minecraft undo brings the old blocks "
            "back, chests included. It knows the latest build only, so after this one the build before it stays")
    if mutation(yes, "Build on a Minecraft server", body, target={"server": server.address}, note=note):
        _build(server, file, low, high, plan)
        emit({"built": file, **body, "undo": "co minecraft undo --yes"})


def _build(server: Rcon, file: str, low, high, plan: list) -> None:
    with _spare(server, low, high) as spare:
        _latest(server.address, None)
        _copy(server, low, high, SPARE, WORLD, END)
        kept = _count(server, END, *spare)
    _latest(server.address, {"file": file, "low": low, "high": high, "kept": kept})
    try:
        for one, two, block in plan:
            for part in _boxes(one, two):
                server.tell(f"execute in {WORLD} run fill {_at(*part)} {block}", "Successfully", "No blocks")
    except ExperimentError as error:
        raise ExperimentError(f"{error}\nThe build stopped halfway. To bring the place back: co minecraft undo --yes") from None


@minecraft_app.command("undo", epilog="Example: co minecraft undo --yes")
def undo(yes: bool = typer.Option(False, help="Bring the blocks back; otherwise preview")):
    """Bring back what stood where the latest build is. Changes the world with --yes, once, for that build only."""
    address = key("MINECRAFT_RCON")
    last = _latest(address)
    if not last:
        raise ExperimentError(f"There is no build to undo on {address}. Next: co minecraft build --help")
    if not mutation(yes, "Undo the latest Minecraft build", last, target={"server": address},
                    note="Anything placed inside this box since the build goes away too. This cannot be undone"):
        return
    server = Rcon()
    low, high = last["low"], last["high"]
    _need_loaded(server, low, high)
    with _spare(server, low, high) as spare:
        if _count(server, END, *spare) != last["kept"]:
            raise ExperimentError("The old blocks kept in the End are gone or changed, perhaps because the world was reset. "
                                  "Nothing was changed. Next: co minecraft status")
        _copy(server, *spare, low, END, WORLD)
    _latest(address, None)
    emit({"undone": last["file"], "from": low, "to": high})

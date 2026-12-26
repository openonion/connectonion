"""Reachy Mini (#4272): move, see and speak with the small desk robot, or with its maker's simulator.

Everything but the camera goes through the HTTP API of the robot's own service, which is the same for both. That
service answers 200 to a move it then drops or cannot finish, so each command reads the robot afterwards."""

import math
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, json_file, mutation, own_server, request

reachy_app = group(
    "reachy",
    "Move, see and speak with a Reachy Mini robot, or with its simulator.",
    "pip install reachy-mini, with its mujoco extra for the simulator, and start the robot's service with "
    "reachy-mini-daemon, or the simulator with reachy-mini-daemon --sim. A wireless robot runs the service itself: "
    "co env set REACHY_URL http://reachy-mini.local:8000",
    "look --left 20 --up 10 --yes",
    writes="look, play, say and rest preview until --yes; stop acts at once.",
)

HERE = "http://localhost:8000"
LIMITS = {"left": 180, "up": 40, "tilt": 40}  # degrees, the maker's safety limits for the head
ANTENNA_REST = 10  # degrees outwards: straight up they shake, says the maker
OFF_TARGET = 5  # degrees; a head that arrived can stand up to 4 away
NOTE = "The robot moves in the real world, for the time shown. To stop it: co reachy stop"
YES = typer.Option(False, "--yes", help="Do it; otherwise preview")
SECONDS = typer.Option(1.0, "--seconds", "-s", min=0.3, max=20, help="How long the move takes; more is gentler")


def _url() -> str:
    from ....environment import load_environment, setting

    load_environment()
    return own_server("REACHY_URL") if setting("REACHY_URL") else HERE


def _robot(path: str, **kwargs):
    url = _url()
    try:
        return request(f"{url}/api/{path}", **kwargs)
    except (httpx.ConnectError, httpx.TimeoutException):
        raise ExperimentError(f"No Reachy Mini service answers at {url}. Next: start it with reachy-mini-daemon, or its "
                              "simulator with reachy-mini-daemon --sim; for a wireless robot, co env set REACHY_URL "
                              "http://reachy-mini.local:8000") from None


def _state() -> dict:
    """Where the robot is, in degrees. left, up and tilt are the words the commands take."""
    now = _robot("state/full")
    head, (right, left) = now["head_pose"], now["antennas_position"]
    return {
        "left": round(math.degrees(head["yaw"])),
        "up": round(-math.degrees(head["pitch"])),
        "tilt": round(math.degrees(head["roll"])),
        "body_left": round(math.degrees(now["body_yaw"])),
        "antennas": [round(math.degrees(left)), round(-math.degrees(right))],
        "motors": now["control_mode"],
    }


def _target(step: dict) -> dict:
    """The service's own words for one step: radians, with up and outwards the other way round."""
    head = {"yaw": step.get("left", 0), "pitch": -step.get("up", 0), "roll": step.get("tilt", 0)}
    target = {"head_pose": {name: math.radians(value) for name, value in head.items()}, "duration": step["seconds"]}
    if "antennas" in step:
        left, right = step["antennas"]
        target["antennas"] = [math.radians(-right), math.radians(left)]
    return target


def _camera_and_sound() -> None:
    """The service starts without them when GStreamer is incomplete, and then accepts a sound it never plays."""
    if not _robot("media/status")["available"]:
        raise ExperimentError("The robot's service runs without camera and sound. Next: read its log for GStreamer errors; "
                              "the guide is https://huggingface.co/docs/reachy_mini/main/SDK/gstreamer-installation")


def _ready() -> None:
    if _robot("move/running"):
        raise ExperimentError("The robot is still moving, and it would drop a second move. "
                              "Next: wait for it, or co reachy stop")
    motors = _robot("motors/status")["mode"]
    if motors != "enabled":
        raise ExperimentError(f"The robot's motors are {motors}, so it cannot move. Next: co reachy rest --yes, which "
                              "turns them on and lifts the head")


def _go(target: dict) -> None:
    """One move, until the service no longer lists it. One that ends early was stopped, or dropped for another."""
    start = time.monotonic()
    move = _robot("move/goto", method="POST", body=target)
    while move in _robot("move/running"):
        if time.monotonic() - start > target["duration"] + 5:
            raise ExperimentError("The robot is still busy with this move 5 seconds after it should have ended. "
                                  "Next: co reachy stop")
        time.sleep(0.05)
    if time.monotonic() - start < target["duration"] * 0.9:
        raise ExperimentError("The move ended early: it was stopped, or another program is moving the robot. "
                              "Nothing more was sent. Next: co reachy state")


def _arrived(step: dict) -> None:
    """Print where the robot is once it stands still, and say so when that is not where it was sent."""
    before, now, end = None, _state(), time.monotonic() + 4
    while now != before and time.monotonic() < end:  # the head trails its last target by a second or so
        time.sleep(0.4)
        before, now = now, _state()
    off = [name for name in LIMITS if abs(now[name] - step.get(name, 0)) > OFF_TARGET]
    note = {"note": f"It stopped short of the {' and '.join(off)} you asked for. The service gives no error when the "
                    "head cannot reach a pose or something holds it."} if off else {}
    emit({"arrived": not off, "asked": {name: step.get(name, 0) for name in LIMITS}, "now": now, **note})


def _within(value, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def _check(number: int, step) -> dict:
    """One step of a play file with its seconds filled in, or an error that names the step."""
    fine = isinstance(step, dict) and bool(step) and not set(step) - {*LIMITS, "antennas", "seconds"}
    fine = fine and all(_within(step.get(name, 0), -limit, limit) for name, limit in LIMITS.items())
    ears = step.get("antennas", [0, 0]) if fine else None
    fine = fine and isinstance(ears, list) and len(ears) == 2 and all(_within(one, -180, 180) for one in ears)
    if not fine or not _within(step.get("seconds", 1), 0.3, 20):
        raise ExperimentError(f"Step {number} is not right. A step is an object with some of left (-180 to 180), up and "
                              "tilt (-40 to 40), antennas ([left, right], degrees outwards) and seconds (0.3 to 20). "
                              "Next: fix the file; the robot has not moved")
    return {"seconds": 1, **step}


@reachy_app.command("state", epilog="Example: co reachy state")
def state():
    """Print where the head, body and antennas are, in degrees, and whether the motors are on. Read-only."""
    emit(_state())


@reachy_app.command("look", epilog="Example: co reachy look --left 20 --up 10 --yes  |  co reachy look --left -45 --yes")
def look(
    left: float = typer.Option(0, "--left", min=-180, max=180, help="Degrees to the robot's own left; negative is right"),
    up: float = typer.Option(0, "--up", min=-40, max=40, help="Degrees up; negative is down"),
    tilt: float = typer.Option(0, "--tilt", min=-40, max=40, help="Degrees the head leans to its right shoulder"),
    seconds: float = SECONDS, yes: bool = YES,
):
    """Turn the head to a direction counted from straight ahead, wait, and print where it ended. Runs it with --yes.

    What you leave out is 0, so look alone faces forward. The body turns along when the head goes far.
    """
    step = {"left": left, "up": up, "tilt": tilt, "seconds": seconds}
    if mutation(yes, "Turn the robot's head", step, note=NOTE):
        _ready()
        _go(_target(step))
        _arrived(step)


@reachy_app.command("play", epilog="Example: co reachy play nod.json --yes  |  echo '[{\"up\": -15, \"seconds\": 0.5}, "
                                   "{\"up\": 0}]' | co reachy play - --yes")
def play(path: str = typer.Argument(..., help="JSON list of steps, or - for stdin"), yes: bool = YES):
    """Make a gesture: a JSON list of head positions, one after another. Runs it with --yes.

    Each step takes left, up and tilt as in look, antennas as left then right in degrees outwards, and seconds.
    """
    steps = json_file(path)
    if not isinstance(steps, list) or not 1 <= len(steps) <= 200:
        raise ExperimentError(f"{path} must hold a JSON list of 1 to 200 steps. Next: co reachy play --help")
    steps = [_check(number, step) for number, step in enumerate(steps, 1)]
    if mutation(yes, f"Play {len(steps)} moves, {sum(step['seconds'] for step in steps):g} seconds", steps, note=NOTE):
        _ready()
        for step in steps:
            _go(_target(step))
        _arrived(steps[-1])


@reachy_app.command("rest", epilog="Example: co reachy rest --yes")
def rest(yes: bool = YES):
    """Turn the motors on if needed and bring head, body and antennas back to the normal position. Runs it with --yes."""
    step = {"antennas": [ANTENNA_REST, ANTENNA_REST], "seconds": 2}
    if mutation(yes, "Go back to the normal position", step, note=NOTE):
        if _robot("motors/status")["mode"] != "enabled":
            _robot("motors/set_mode/enabled", method="POST")
        _ready()
        _go({**_target(step), "body_yaw": 0})
        _arrived(step)


@reachy_app.command("say", epilog="Example: co reachy say hello.wav --yes")
def say(path: Path = typer.Argument(..., help="A sound file: wav, mp3, ogg, opus, flac, m4a or aac"), yes: bool = YES):
    """Play a sound file on the robot's speaker; it goes on while you use other commands. Uploads and plays it with --yes."""
    if not path.is_file():
        raise ExperimentError(f"{path}: no such file. Next: make the speech first, for example with co elevenlabs say")
    if mutation(yes, "Play a sound on the robot's speaker", {"file": path.name},
                note="People near the robot hear it. To stop it: co reachy stop"):
        _camera_and_sound()
        with path.open("rb") as sound:
            _robot("media/sounds/upload", method="POST", files={"file": (path.name, sound)})
        _robot("media/play_sound", method="POST", body={"file": path.name})
        emit({"playing": path.name, "stop": "co reachy stop"})


def _stop_moves() -> int:
    """End every move until none has come for 0.3 seconds: a play whose step was nearly over still sends its next one."""
    stopped, quiet, end = 0, 0, time.monotonic() + 5
    while quiet < 3 and time.monotonic() < end:
        moves = _robot("move/running")
        for move in moves:
            try:
                _robot("move/stop", method="POST", body=move)
            except ExperimentError as error:
                if error.status != 500:  # its answer for a move that ended by itself just before
                    raise
        stopped, quiet = stopped + len(moves), 0 if moves else quiet + 1
        time.sleep(0.1)
    if quiet < 3:
        raise ExperimentError("New moves kept coming for 5 seconds, so another program is moving the robot. "
                              "Next: end that program, or switch the robot off")
    return stopped


@reachy_app.command("stop", epilog="Example: co reachy stop")
def stop():
    """Stops the move, the rest of a play, and the sound, at once. The head stays about where it is, motors on."""
    try:
        stopped = _stop_moves()
    finally:
        _robot("media/stop_sound", method="POST")
    emit({"stopped_moves": stopped, "now": _state()})


def _frame():
    """One picture from the robot's camera through the maker's Python package, as rows of blue, green, red."""
    import logging
    import sys

    try:
        from reachy_mini import ReachyMini
    except ImportError:
        raise ExperimentError("Pictures need the maker's Python package, in the Python that runs co. Next: "
                              f"{sys.executable} -m pip install reachy-mini") from None
    logging.disable(logging.ERROR)  # it reports as errors the robot's sound cards that this computer lacks
    where = urlparse(_url())
    mode = "localhost_only" if where.hostname in ("localhost", "127.0.0.1") else "network"
    with ReachyMini(host=where.hostname, port=where.port or 8000, connection_mode=mode) as robot:
        end, seen = time.monotonic() + 10, 0
        while time.monotonic() < end:
            frame = robot.media.get_frame()
            seen += frame is not None
            if seen == 3:  # the first can still hold parts of an older picture
                return frame
            time.sleep(0.1)
    raise ExperimentError("The robot's camera sent no picture for 10 seconds. A simulator started with --headless has no "
                          "camera. Next: start it again without --headless (on a server: xvfb-run reachy-mini-daemon --sim)")


@reachy_app.command("photo", epilog="Example: co reachy photo --output now.png")
def photo(output: Path = typer.Option(..., "--output", "-o", help="New .png or .jpg file")):
    """Take one picture through the robot's camera. Writes a new file and prints its path and size."""
    path = output.expanduser().absolute()
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg") or path.exists() or not path.parent.is_dir():
        raise ExperimentError(f"{path}: --output must be a new .png or .jpg file in a folder that exists. "
                              "Next: co reachy photo --output now.png")
    _camera_and_sound()
    from PIL import Image

    picture = Image.fromarray(_frame()[:, :, ::-1])
    picture.save(path)
    emit({"picture": str(path), "width": picture.width, "height": picture.height})

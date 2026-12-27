"""co ros (#4201): let an agent look at a ROS 2 robot, and move it.

ROS 2 is not a dependency. ros_side.py does the talking, in the Python that the user's own ROS 2 runs on: on this
computer, in a container or on the robot. This file starts it, tells it every half second "still here", and
prints what it answers. When this side goes away in any way, ros_side.py stops the robot.
"""

import base64
import io
import json
import math
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import typer
import yaml

from ...typer_groups import _OneSuggestion
from .api import ISSUES, ExperimentError, emit

MOST = 100       # items of one list that read prints
LONGEST = 60     # seconds one drive may last
WHERE = ("If ROS 2 runs in a container: co env set ROS_SHELL 'docker exec -i <container> /ros_entrypoint.sh'. "
         "On the robot: co env set ROS_SHELL 'ssh <robot> source /opt/ros/<distro>/setup.bash &&'")

ros_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    help="Experimental: read a ROS 2 robot's sensors, see through its camera, move it and stop it. Problems? Write "
         f"to aaron@openonion.ai or open {ISSUES}. goal and drive preview until --yes, then move the robot only while "
         "the command runs. stop works at once, and is not an emergency stop: the button on the robot is. Setup: a "
         f"shell where ros2 works. {WHERE}.",
    short_help="Experimental: read a ROS 2 robot's sensors, see through its camera, move it and stop it.",
    epilog="Example: co ros topics  |  co ros stop",
)

TIMEOUT = typer.Option(5.0, "--timeout", min=0.5, max=600, help="Seconds to wait for a message")


# -- Talking to the robot side --------------------------------------------------------

def _python() -> list:
    """The command that runs the Python ROS 2 uses."""
    from ....environment import load_environment, setting

    load_environment()
    if shell := setting("ROS_SHELL"):
        return [*shlex.split(shell), "python3"]
    ros2 = shutil.which("ros2")
    if not ros2:
        loaded = sorted(Path("/opt/ros").glob("*/setup.bash"))
        hint = f"{WHERE}. Next: co ros --help"
        if loaded:
            hint = f"This computer has it, not loaded. Next: source {loaded[-1]}"
        raise ExperimentError(f"There is no ros2 command in this shell. {hint}")
    first = Path(ros2).read_bytes()[:300].splitlines()[0]
    # co often lives in its own environment, whose Python cannot load ROS. The ros2 script names the one that can.
    return shlex.split(first[2:].decode()) if first.startswith(b"#!") else ["python"]


def _command(request: dict) -> list:
    source = Path(__file__).with_name("ros_side.py").read_text(encoding="utf-8")
    start = _python()
    if not shutil.which(start[0]):
        raise ExperimentError(f"There is no {start[0]} on this computer, which ROS_SHELL starts with. "
                              "Next: co env get ROS_SHELL")
    program = [*start, "-c", source, json.dumps(request)]
    if Path(start[0]).stem != "ssh":
        return program
    return [*start[:-1], shlex.join(program[len(start) - 1:])]  # ssh hands the far shell one line of text


def _beat(stdin, done: threading.Event) -> None:
    """Tell the robot side "still here". Closing stdin tells it to stop, and so does silence."""
    try:
        while not done.wait(0.5):
            stdin.write(b".")
        stdin.close()
    except OSError:  # it has already finished
        pass


@contextmanager
def _signals_set(done: threading.Event):
    """Ctrl-C and a kill set done instead of ending co, so that it stays to hear that the robot stopped."""
    names = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
    before = {name: signal.signal(name, lambda *_: done.set()) for name in names}
    try:
        yield
    finally:
        for name, handler in before.items():
            signal.signal(name, handler)


def _ask(do: str, patience: float = 0, **request):
    """Run one command on the robot side and return its answer. Interrupted, it stops the robot first."""
    command = _command({"do": do, **request})
    done, printed = threading.Event(), []
    with tempfile.TemporaryFile() as errors, _signals_set(done):
        # A session of its own: Ctrl-C must reach co, not cut the line to the robot.
        side = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                start_new_session=True, bufsize=0)
        threading.Thread(target=_beat, args=(side.stdin, done), daemon=True).start()
        reader = threading.Thread(target=lambda: printed.append(side.stdout.read()), daemon=True)
        reader.start()
        overdue = threading.Timer(patience + 30, side.kill)  # silent for too long: its beats end with it
        overdue.start()
        told = False
        while reader.is_alive():
            reader.join(0.2)
            if done.is_set() and not told:
                told = True
                typer.echo("Stopping.", err=True)
        side.wait()
        done.set()
        overdue.cancel()
        errors.seek(0)
        said = errors.read().decode("utf-8", "replace").split("\n")
    return _answer(printed[0].decode("utf-8", "replace"), said)


def _answer(printed: str, said: list):
    for line in reversed(printed.splitlines()):  # a login shell may print its own lines first
        if line.startswith('{"co_ros"'):
            out = json.loads(line)["co_ros"]
            if "error" in out:
                raise ExperimentError(f"{out['error']} Next: {out['next']}")
            return out["answer"]
    reason = next((line.strip() for line in reversed(said) if line.strip()), "it said nothing")
    raise ExperimentError(f"The ROS 2 side gave no answer: {reason[:300]}. If the robot may be moving, run co ros "
                          "stop. If ROS_SHELL is set, check it: co env get ROS_SHELL. Next: co ros --help")


def _name(value: str) -> str:
    return "/" + value.strip("/")


# -- Looking --------------------------------------------------------------------------

@ros_app.command("topics", epilog="Example: co ros topics")
def topics():
    """List the robot's topics: name, message type, and how many publish and listen. Read-only.

    One without a publisher has nothing to read. A cmd_vel topic with a listener is what drive needs.
    """
    emit(_ask("topics"))


@ros_app.command("read", epilog="Example: co ros read /odom --field pose.pose.position")
def read(
    topic: str = typer.Argument(..., help="Topic from co ros topics, such as /odom"),
    field: Optional[str] = typer.Option(None, "--field", help="One part of the message, such as pose.pose.position "
                                                              "or ranges.0"),
    full: bool = typer.Option(False, "--full", help=f"Print every item of a long list, not the first {MOST}"),
    timeout: float = TIMEOUT,
):
    """Print the next message on a topic as JSON. Read-only."""
    emit(_ask("read", timeout, topic=_name(topic), field=field, most=0 if full else MOST, timeout=timeout))


@ros_app.command("look", epilog="Example: co ros look /camera/image_raw --output view.png")
def look(
    topic: str = typer.Argument(..., help="Camera topic: its type in co ros topics is Image or CompressedImage"),
    output: Path = typer.Option(..., "--output", "-o", help="New .png or .jpg file"),
    timeout: float = TIMEOUT,
):
    """Creates a file with the camera's next picture and prints its path. Does not move the robot."""
    path = output.expanduser().absolute()
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise ExperimentError("--output must end in .png or .jpg. Next: co ros look --help")
    if path.exists():
        raise ExperimentError(f"{path} is already there and stays as it is. Give another --output. "
                              "Next: co ros look --help")
    _picture(_ask("look", timeout, topic=_name(topic), timeout=timeout), topic).save(path)
    # These exact words, alone, are how co ai knows to look at the picture.
    print(f"Screenshot saved to: {path}")


def _picture(sent: dict, topic: str):
    from PIL import Image

    data = base64.b64decode(sent["data"])
    if data.startswith((b"\xff\xd8", b"\x89PNG")):  # a CompressedImage; some hold depth, or a stream of video
        return Image.open(io.BytesIO(data)).convert("RGB")
    order = {"rgb8": ("RGB", "RGB"), "bgr8": ("RGB", "BGR"), "8UC3": ("RGB", "BGR"), "rgba8": ("RGB", "RGBX"),
             "bgra8": ("RGB", "BGRX"), "mono8": ("L", "L"), "8UC1": ("L", "L")}.get(sent.get("encoding"))
    if not order:
        raise ExperimentError(f"{topic} sends {sent.get('encoding') or sent.get('format')}, which is not a plain "
                              "picture: it may be depth. Pick the camera's colour topic. Next: co ros topics")
    return Image.frombytes(order[0], (sent["width"], sent["height"]), data, "raw", order[1], sent["step"], 1)


# -- Moving ---------------------------------------------------------------------------

@ros_app.command("actions", epilog="Example: co ros actions")
def actions():
    """List what the robot can be asked to do: each action's name, type and an empty goal to fill in. Read-only."""
    emit(_ask("actions"))


@ros_app.command("goal", epilog="Example: co ros goal /turtle1/rotate_absolute '{theta: 1.57}' --yes")
def goal(
    action: str = typer.Argument(..., help="Action from co ros actions"),
    fields: str = typer.Argument(..., metavar="GOAL", help="The goal's fields as JSON or YAML"),
    limit: float = typer.Option(60.0, "--limit", min=1, max=3600, help="Cancel the goal when it is not done after this "
                                                                       "many seconds"),
    yes: bool = typer.Option(False, "--yes", help="Send the goal, which moves the robot; otherwise preview"),
):
    """Sends the robot a goal only with --yes, and waits until it is done. Moves the robot.

    However the command ends, by Ctrl-C, a kill or a lost connection, the goal is cancelled. To end it from another
    terminal, use co ros stop.
    """
    try:
        filled = yaml.safe_load(fields)
    except yaml.YAMLError:
        filled = None
    if not isinstance(filled, dict):
        raise ExperimentError("The goal must be fields such as '{theta: 1.57}'. Next: co ros actions")
    sent = _ask("goal", limit + 20, action=_name(action), goal=filled, limit=limit, yes=yes, most=MOST)
    if not yes:
        emit({"preview": "Send the robot this goal", **sent, "cancelled_after_seconds": limit,
              "note": "The robot moves. Nothing here checks what is around it; a sensor or camera topic may show it. "
                      "Ctrl-C or co ros stop cancels the goal.",
              "next": "Repeat the same command with --yes to send it."})
        return
    emit(sent)
    if sent["status"] != "succeeded":
        help_with = {"still moving": "The robot did not confirm the cancel. Next: co ros stop",
                     "cancelled": "The robot is wherever it had got to. Next: co ros topics"}
        typer.echo("The goal was not reached. "
                   + help_with.get(sent["status"], "The robot's log may say why. Next: co ros read /rosout"), err=True)
        raise typer.Exit(1)


@ros_app.command("drive", epilog="Example: co ros drive /cmd_vel --seconds 2 --forward 0.2 --yes")
def drive(
    topic: str = typer.Argument(..., help="Speed topic from co ros topics, usually /cmd_vel"),
    seconds: float = typer.Option(..., "--seconds", min=0.1, max=LONGEST, help="How long to move"),
    forward: float = typer.Option(0.0, "--forward", help="Metres a second; negative is backward"),
    left: float = typer.Option(0.0, "--left", help="Metres a second sideways, for a robot that can; negative is right"),
    up: float = typer.Option(0.0, "--up", help="Metres a second upward, for a robot that flies; negative is down"),
    turn: float = typer.Option(0.0, "--turn", help="Radians a second; positive turns left. 1.57 is a quarter turn "
                                                           "each second"),
    yes: bool = typer.Option(False, "--yes", help="Move the robot; otherwise preview"),
):
    """Sends a steady speed only with --yes, for a set time, then zero speed. Moves the robot.

    It ends early, with zero speed, on Ctrl-C, a kill, a lost connection or co ros stop. For a place to go, use goal.
    """
    wanted = {"forward": forward, "left": left, "up": up, "turn": turn}
    if not any(wanted.values()) or not all(math.isfinite(value) for value in wanted.values()):
        raise ExperimentError("Give at least one speed other than zero, such as --forward 0.2. "
                              "Next: co ros drive --help")
    sent = _ask("drive", seconds + 20, topic=_name(topic), seconds=seconds, speed=wanted, yes=yes)
    if yes:
        emit(sent)
        return
    others = sent.pop("other_publishers")
    note = ("The robot moves by itself for that time, and does not avoid anything. The distance is what the speed "
            "gives on paper. Ctrl-C or co ros stop ends it early.")
    if others:
        note += f" {others} other program(s) can also send speeds on this topic, and may pull against this one."
    emit({"preview": "Move the robot", **sent, "seconds": seconds,
          "speed": {name: value for name, value in wanted.items() if value},
          "metres": round(seconds * math.hypot(forward, left, up), 2),
          "turn_degrees": round(math.degrees(turn * seconds)),
          "note": note, "next": "Repeat the same command with --yes to move it."})


@ros_app.command("stop", epilog="Example: co ros stop")
def stop():
    """Stops the robot at once: cancels every goal, and sends zero speed to every cmd_vel topic.

    The robot hears it after one to three seconds. It reaches every robot this ROS 2 can see, not only yours. Not an
    emergency stop: it needs the network and the robot's software, so keep a person near the robot's own button.
    """
    sent = _ask("stop")
    emit(sent)
    if still := sent["would_not_cancel"] + sent["did_not_answer"]:
        raise ExperimentError(f"{', '.join(still)} did not confirm the cancel, so a goal may still be running. Use the "
                              "robot's own stop button if it still moves. Next: co ros stop")
    if not sent["goals_cancelled"] and not sent["zero_speed_sent_to"]:
        raise ExperimentError("The robot has no action and no cmd_vel topic, so there was nothing to stop. "
                              "Next: co ros topics")

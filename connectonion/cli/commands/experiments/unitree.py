"""co unitree (#4248): read a Unitree Go2 robot dog, let it stand and walk, and stop it.

Unitree's SDK needs an older Python than co, so unitree_side.py does the talking in the Python the user installed the
SDK in. This file starts it and prints what it answers. When this side goes away, that one stops the robot.
"""

import json
import math
import subprocess
from pathlib import Path

import typer

from .api import ExperimentError, emit, group, mutation

SDK = "git+https://github.com/unitreerobotics/unitree_sdk2_python"
SETUP = (f"uv venv --python 3.10 ~/unitree && uv pip install --python ~/unitree/bin/python {SDK}, then co env set "
         "UNITREE_PYTHON <full path of ~/unitree/bin/python>")
LONGEST = 10  # seconds one walk may last

unitree_app = group(
    "unitree",
    "Unitree: read a Go2 robot dog, let it stand and walk, and stop it.",
    f"{SETUP}, and UNITREE_NETWORK to the network interface with the robot's cable, such as eth0. This is Unitree's "
    "SDK for the Go2 EDU; a robot seller says that the Air and the Pro do not accept it",
    "state --sim",
    writes="stand and walk preview until --yes, then move a heavy robot that does not look where it goes. stop needs "
           "no --yes, and is not an emergency stop: the robot's own remote is.",
)
SIM = typer.Option(False, "--sim", help="Talk to Unitree's MuJoCo simulator on this computer instead of a robot. It "
                                        "answers state; standing and walking need a walking service, which it lacks")


def _stop_file() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "unitree-stop"


def _ask(do: str, sim: bool, **request) -> dict:
    """Run one request on the robot side and return its answer. Ctrl-C lets it stop the robot first."""
    from ....environment import load_environment, setting

    load_environment()
    python = setting("UNITREE_PYTHON")
    if not python or not Path(python).expanduser().is_file():
        raise ExperimentError(f"UNITREE_PYTHON must be the Python that has Unitree's SDK. Next: {SETUP}")
    asked = json.dumps({"do": do, "sim": sim, "network": setting("UNITREE_NETWORK") or None, **request})
    side = subprocess.Popen([str(Path(python).expanduser()), str(Path(__file__).with_name("unitree_side.py")), asked],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True)  # a session of its own: Ctrl-C reaches co, which then closes stdin
    try:
        printed = side.stdout.read()
    except KeyboardInterrupt:
        typer.echo("Stopping the robot.", err=True)
        side.stdin.close()
        printed = side.stdout.read()
    line = next((line for line in reversed(printed.decode("utf-8", "replace").splitlines())
                 if line.startswith('{"co_unitree"')), None)
    if not line:
        raise ExperimentError("The Unitree SDK ended without an answer. If the robot may be moving, run co unitree stop. "
                              "Next: co unitree state")
    answer = json.loads(line)["co_unitree"]
    if "error" in answer:
        raise ExperimentError(f"{answer['error']} Next: {answer['next']}")
    return answer["answer"]


@unitree_app.command("state", epilog="Example: co unitree state")
def unitree_state(sim: bool = SIM):
    """Read the robot's battery, mode, tilt, speed in metres a second and position in metres. Read-only."""
    emit(_ask("state", sim))


@unitree_app.command("stand", epilog="Example: co unitree stand --yes")
def unitree_stand(sim: bool = SIM, yes: bool = typer.Option(False, help="Stand up; otherwise preview")):
    """Let the robot stand up and balance. Starts its motors only with --yes; otherwise previews."""
    if mutation(yes, "Let the robot stand up", {"calls": ["StandUp", "BalanceStand"]},
                None if yes else _ask("state", sim),
                note="The robot gets up at once. It needs flat ground and a metre free around it."):
        emit(_ask("stand", sim))


@unitree_app.command("walk", epilog="Example: co unitree walk --forward 0.3 --seconds 2 --yes")
def unitree_walk(
    seconds: float = typer.Option(..., min=0.1, max=LONGEST, help="How long to walk"),
    forward: float = typer.Option(0.0, min=-0.5, max=1.0, help="Metres a second; negative is backward"),
    left: float = typer.Option(0.0, min=-0.4, max=0.4, help="Metres a second sideways; negative is right"),
    turn: float = typer.Option(0.0, min=-1.5, max=1.5, help="Radians a second; positive turns left. 1.57 is a quarter turn"),
    sim: bool = SIM,
    yes: bool = typer.Option(False, help="Walk; otherwise preview"),
):
    """Walk at a steady speed for a set time. Starts only with --yes; otherwise previews with the battery and tilt. Stops when the time is up, on Ctrl-C, when co is killed, and on co unitree stop."""
    speed = [forward, left, turn]
    if not any(speed) or not all(map(math.isfinite, [*speed, seconds])):
        raise ExperimentError("Give a speed other than zero. Next: co unitree walk --forward 0.3 --seconds 2")
    plan = {"forward": forward, "left": left, "turn": turn, "seconds": seconds,
            "metres": round(math.hypot(forward, left) * seconds, 2), "turn_degrees": round(math.degrees(turn * seconds))}
    if mutation(yes, "Let the robot walk" + (" in the simulator" if sim else ""), plan, None if yes else _ask("state", sim),
                note="The robot weighs about 15 kg and walks without looking: it does not avoid people, stairs or walls. "
                     "co unitree stop ends it from any terminal. So does the robot's own remote."):
        emit(_ask("walk", sim, speed=speed, seconds=seconds, stop_file=str(_stop_file())))


@unitree_app.command("stop", epilog="Example: co unitree stop")
def unitree_stop(sim: bool = SIM):
    """Stops a walk, also one that another terminal or computer started. Needs no --yes, and reaches the robot in a second or two. The robot stays standing."""
    _stop_file().parent.mkdir(parents=True, exist_ok=True)
    _stop_file().touch()  # a walk on this computer looks at it ten times a second; the call below needs a second more
    emit(_ask("stop", sim))

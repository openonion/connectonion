"""co mujoco: an agent works on a robot in the MuJoCo physics simulator, one small command at a time. Experimental.

LLM-Note:
  Dependencies: imports from [typer, json, cli/typer_groups.py, command_tips.py | lazy: mujoco_sim/*] | imported by [cli/main.py] | tested by [tests/unit/test_mujoco_commands.py, tests/e2e/cli/test_mujoco_journey.py]
  Data flow: every command reads one .sim file → does one thing → prints one JSON object, and names the next command on stderr
  State/Effects: load, step, run, reset and rewind write the .sim; look, frames and film write a picture; state writes nothing. No daemon, no network
  Errors: words on stderr that end on what to do | exit 1 refused or failed and nothing saved, 2 usage
"""

import json
import re
from pathlib import Path

import typer

from ..typer_groups import _OneSuggestion
from .command_tips import mark_next_step_named, say_next, selected_tip

LONGEST = 600   # simulated seconds in one command
SIM = typer.Argument(..., metavar="SIM", help="The simulation file that co mujoco load made")
VIEW = typer.Option("corner", "--from", help="corner, front, back, left, right, top, or a camera of the robot file")
SIZE = typer.Option("640x480", "--size", help="Width x height in pixels")
FRAME_SIZE = typer.Option("400x300", "--size", help="Width x height of one frame, in pixels")
START = typer.Option(0, "--start", min=0, help="First simulated second")
END = typer.Option(None, "--end", min=0, help="Last simulated second. Default: now")

mujoco_app = typer.Typer(
    cls=_OneSuggestion,
    help="Experimental: work on a robot in the MuJoCo physics simulator. One simulation is one .sim file, and time in "
         "it moves only when you say so. load, step, run, reset and rewind Write that file; look, frames and film Write "
         "a picture; state is Read-only. Prints JSON. Needs pip install 'connectonion[mujoco]'.",
    epilog="Example:  co mujoco load robot.xml walk.sim  |  co mujoco run walk.sim gait.py --for 5  |  "
           "Workflow:  load  →  run or step  →  frames or look  →  reset or rewind  →  again  |  Back: co --help",
    no_args_is_help=True)


def _answer(work, next_step) -> None:
    """Print what `work` returns with the command to run next, or its refusal."""
    from ...mujoco_sim import SimulationError
    try:
        found = work()
    except (SimulationError, OSError) as error:   # OSError: a full disk, or a folder that can't be written
        message = selected_tip(str(error))
        typer.echo(message, err=True)
        if "Next: co " in message:
            mark_next_step_named()
        raise typer.Exit(1) from None
    typer.echo("{\n  " + ",\n  ".join(f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
                                      for key, value in found.items()) + "\n}")
    say_next(next_step(found) if callable(next_step) else next_step)


def _seconds(value: float) -> float:
    if not 0 < value <= LONGEST:
        raise typer.BadParameter(f"must be more than 0 and at most {LONGEST} seconds")
    return value


def _size(value: str) -> tuple:
    found = re.fullmatch(r"(\d{2,4})x(\d{2,4})", value)
    if not found or not all(64 <= int(side) <= 4096 for side in found.groups()):
        raise typer.BadParameter("--size is width x height, each from 64 to 4096, such as 960x720")
    return int(found.group(1)), int(found.group(2))


def _q(path) -> str:
    from ...mujoco_sim.simulation import quoted
    return quoted(path)


def _brief(simulation) -> dict:
    """Where the robot is, without what a command that just moved it need not repeat."""
    from ...mujoco_sim.state import Describer
    whole = Describer(simulation).describe(simulation.now())
    return {name: whole[name] for name in ("time", "base", "joints", "controls", "touching") if name in whole}


@mujoco_app.command("load", epilog="Example:  co mujoco load robot.xml walk.sim  |  "
                                   "co mujoco load go2/scene.xml go2.sim --pose home  |  Back: co mujoco --help")
def load(
    robot: Path = typer.Argument(..., metavar="ROBOT", help="A MuJoCo .xml or a .urdf file. For a robot that stands on "
                                 "a floor, use its scene file"),
    sim: Path = typer.Argument(..., metavar="SIM", help="The simulation file to make, such as walk.sim"),
    pose: str = typer.Option("", "--pose", help="A pose saved in the robot file (a <key>). Default: home, if it has one"),
):
    """Start a simulation of a robot, and print what the robot is made of. Writes SIM and never replaces one.

    The answer names every joint and control, with each control's range and what it asks for, such as "position of
    left_knee": use those names in step and in a controller. To try two ideas from the same moment, copy the file.
    """
    def work():
        from ...mujoco_sim.simulation import create, names
        from ...mujoco_sim.state import Describer
        simulation = create(robot, sim, pose)
        simulation.save()
        model, whole = simulation.model, Describer(simulation).describe(simulation.now())
        return {"sim": str(sim), "mass_kg": round(float(model.body_mass.sum()), 3),
                "timestep": float(model.opt.timestep), "pose": simulation.key or None, "poses": names(model, "key"),
                "cameras": names(model, "cam"), "bodies": names(model, "body")[1:],
                **{name: whole[name] for name in ("base", "joints", "controls", "control_ranges", "control_means",
                                                    "touching")
                   if name in whole},
                "sensors": list(whole["sensors"]), "sites": list(whole["sites"])}
    _answer(work, f"co mujoco look {_q(sim)}")


@mujoco_app.command("state", epilog="Example:  co mujoco state walk.sim  |  Back: co mujoco --help")
def state(sim: Path = SIM):
    """Print where the robot is now: base, joints, controls with ranges, contacts, sensors and sites. Read-only.

    A controller's control(state) gets this same object, so read it before you write one. Metres, seconds, radians
    and newtons; tilt and heading are degrees from how the robot file draws it. x is forward, y is left, z is up.
    """
    def work():
        from ...mujoco_sim.simulation import read
        from ...mujoco_sim.state import Describer
        simulation = read(sim)
        return Describer(simulation).describe(simulation.now())
    _answer(work, f"co mujoco step {_q(sim)} --for 0.5")


@mujoco_app.command("step", epilog="Example:  co mujoco step walk.sim --for 0.5 left_knee=0.4 right_knee=-0.2  |  "
                                   "co mujoco step walk.sim --for 2  |  Back: co mujoco --help")
def step(
    sim: Path = SIM,
    controls: list[str] = typer.Argument(None, metavar="[CONTROL=VALUE]...", help="Controls to set, by the names load "
                                         "printed. The others keep their value"),
    seconds: float = typer.Option(..., "--for", callback=_seconds, help="Simulated seconds that pass"),
):
    """Set controls, hold them, and let time pass. Writes SIM.

    What a control asks for is in control_means: a position to hold, a speed or a force. A value outside its range is
    refused. To react while time passes, write a controller and use run.
    """
    def work():
        from ...mujoco_sim import SimulationError
        from ...mujoco_sim.simulation import read
        simulation = read(sim)
        limited = simulation.hold(_pairs(controls or []))
        if limited:
            said = "; ".join(f"{name} takes {low:g} to {high:g}, not {value:g}"
                             for name, (value, low, high) in limited.items())
            raise SimulationError(f"{said}. Nothing was saved.")
        simulation.advance(max(1, round(seconds / simulation.model.opt.timestep)))
        simulation.save()
        return _brief(simulation)
    _answer(work, f"co mujoco look {_q(sim)}")


def _pairs(words: list) -> dict:
    from ...mujoco_sim import SimulationError
    pairs = {}
    for word in words:
        name, equals, value = word.rpartition("=")
        if not equals or not name:
            raise SimulationError(f"{word!r} is not CONTROL=VALUE, such as left_knee=0.4.")
        pairs[name] = value
    return pairs


@mujoco_app.command("run", epilog="Example:  co mujoco run walk.sim gait.py --for 5  |  "
                                  "co mujoco run walk.sim gait.py --for 5 --rate 100  |  Back: co mujoco --help")
def run(
    sim: Path = SIM,
    controller: Path = typer.Argument(..., metavar="CONTROLLER", help="A Python file with def control(state)"),
    seconds: float = typer.Option(..., "--for", callback=_seconds, help="Simulated seconds that pass"),
    rate: float = typer.Option(50, "--rate", min=1, max=2000, help="Calls of control(state) per simulated second"),
):
    """Let your own Python function drive the robot, and print how it went. Runs CONTROLLER; Writes SIM.

    CONTROLLER is a file with one function. It gets what co mujoco state prints and returns the controls to change,
    or None to stop:

        def control(state): return {"left_knee": 0.4 - 0.1 * state["joint_speeds"]["left_knee"]}

    It starts from where SIM is now, so reset first for a fair comparison. A value outside a control's range is
    limited, and the answer says how often. When the function fails, nothing is saved.
    """
    def work():
        from ...mujoco_sim import controller as driver
        from ...mujoco_sim.simulation import read
        control = driver.load(controller)
        simulation = read(sim)
        summary = driver.run(simulation, control, seconds, rate)
        simulation.save()
        return {**summary, "state": _brief(simulation)}
    _answer(work, lambda found: f"co mujoco frames {_q(sim)} --start {found['from']:g}")


@mujoco_app.command("reset", epilog="Example:  co mujoco reset walk.sim  |  co mujoco reset walk.sim --pose home  |  "
                                    "Back: co mujoco --help")
def reset(sim: Path = SIM, pose: str = typer.Option("", "--pose", help="Start from this pose of the robot file")):
    """Start again from zero, with the robot file as it is now. Writes SIM and drops what happened in it.

    Use it before each run that you want to compare, and after you edit the robot. It starts from the same pose as
    before unless you name another one. To go back only a little, use rewind.
    """
    def work():
        from ...mujoco_sim.simulation import restart
        simulation = restart(sim, pose)
        simulation.save()
        return _brief(simulation)
    _answer(work, f"co mujoco step {_q(sim)} --for 0.5")


@mujoco_app.command("rewind", epilog="Example:  co mujoco rewind walk.sim 1.2  |  Back: co mujoco --help")
def rewind(
    sim: Path = SIM,
    moment: float = typer.Argument(..., metavar="SECOND", min=0, help="The simulated second to go back to"),
):
    """Go back to an earlier moment, to try something else from there. Writes SIM and drops what came after.

    It lands on the last kept frame at or before SECOND, and prints that time. Frames are kept 30 times a second for
    the last two minutes. To keep both futures, copy SIM first.
    """
    def work():
        from ...mujoco_sim.simulation import read
        simulation = read(sim)
        simulation.rewind(moment)
        simulation.save()
        return _brief(simulation)
    _answer(work, f"co mujoco look {_q(sim)}")


@mujoco_app.command("look", epilog="Example:  co mujoco look walk.sim  |  "
                                   "co mujoco look walk.sim --from left --out before.png  |  Back: co mujoco --help")
def look(sim: Path = SIM, view: str = VIEW, size: str = SIZE,
         out: Path = typer.Option(None, "--out", help="The .png to write. Default: next to SIM, with the time in its name")):
    """Draw the robot as it is now. Writes one .png; open it to see the robot. SIM doesn't change.

    Look before you trust the numbers: a robot can stand still at the right height and be upside down.
    """
    width, height = _size(size)

    def work():
        from ...mujoco_sim import picture
        from ...mujoco_sim.simulation import read
        simulation = read(sim)
        target = _picture(out or sim.with_name(f"{sim.stem}-{simulation.time:.2f}s-{view}.png"), (".png",))
        picture.look(simulation, view, width, height, target)
        return {"picture": str(target), "time": round(simulation.time, 4), "from": view}
    _answer(work, f"co mujoco state {_q(sim)}")


@mujoco_app.command("frames", epilog="Example:  co mujoco frames walk.sim  |  "
                                     "co mujoco frames walk.sim --start 1 --end 1.6 --from left  |  Back: co mujoco --help")
def frames(sim: Path = SIM, view: str = VIEW, size: str = FRAME_SIZE, start: float = START, end: float = END,
           count: int = typer.Option(8, "--count", min=1, max=24, help="How many frames, spread evenly"),
           out: Path = typer.Option(None, "--out", help="The .png to write. Default: next to SIM")):
    """Draw what already happened as one sheet of frames, for you to read. Writes one .png; SIM doesn't change.

    Every frame says its time, how far forward the robot is and how much it leans. Find the moment it went wrong, then
    draw that moment closer with --start and --end.
    """
    width, height = _size(size)

    def work():
        from ...mujoco_sim import picture
        from ...mujoco_sim.simulation import read
        simulation = read(sim)
        target = _picture(out or sim.with_name(f"{sim.stem}-frames.png"), (".png",))
        times = picture.frames(simulation, view, width, height, target, start, _until(end, simulation), count)
        return {"picture": str(target), "times": times}
    _answer(work, lambda found: f"co mujoco rewind {_q(sim)} {found['times'][len(found['times']) // 2]:g}")


@mujoco_app.command("film", epilog="Example:  co mujoco film walk.sim walk.gif  |  "
                                   "co mujoco film walk.sim walk.mp4 --from left --size 1280x720  |  "
                                   "Back: co mujoco --help")
def film(sim: Path = SIM,
         out: Path = typer.Argument(..., metavar="FILM", help="The .gif to write, or .mp4, which needs ffmpeg"),
         view: str = VIEW, size: str = FRAME_SIZE, start: float = START, end: float = END):
    """Make a film of what already happened, to show a person. Writes FILM; SIM doesn't change.

    It plays as fast as the simulation went. To see for yourself what happened, use frames.
    """
    width, height = _size(size)

    def work():
        from ...mujoco_sim import picture
        from ...mujoco_sim.simulation import read
        simulation = read(sim)
        target = _picture(out, (".gif", ".mp4"))
        first, last = picture.film(simulation, view, width, height, target, start, _until(end, simulation))
        return {"film": str(target), "from": first, "to": last}
    _answer(work, f"co mujoco reset {_q(sim)}")


def _until(end, simulation) -> float:
    return simulation.time if end is None else end


def _picture(path: Path, kinds: tuple) -> Path:
    from ...mujoco_sim import SimulationError
    if path.suffix.lower() not in kinds:
        raise SimulationError(f"{path}: the name must end in {' or '.join(kinds)}.")
    if not path.parent.is_dir():
        raise SimulationError(f"{path.parent}: no such folder.")
    return path

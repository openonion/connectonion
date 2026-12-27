"""
Purpose: Drive a simulated robot with a function the agent wrote, and sum up how it went
LLM-Note:
  Dependencies: imports from [importlib, traceback, mujoco_sim/simulation.py, state.py] | imported by [cli/commands/mujoco_commands.py] | tested by [tests/unit/test_mujoco_controller.py]
  Data flow: load(file) → its control(state) function → run() calls it at a fixed rate → controls held in between → Tally → summary
  State/Effects: runs the user's own Python file in this process; its print() goes to stderr, because stdout is the answer
  Errors: SimulationError with the file and line when the controller fails
"""

import contextlib
import importlib.util
import sys
import traceback
from pathlib import Path

from . import SimulationError
from .state import Describer

FALLEN = 60   # degrees; the summary names the moment, the agent decides what it means
FORM = "def control(state): return {\"<control>\": <number>}"


def load(path: Path):
    """The control function in a Python file."""
    if not path.is_file():
        raise SimulationError(f"{path}: no such controller. It is a Python file with {FORM}")
    path = path.resolve()
    spec = importlib.util.spec_from_file_location("co_mujoco_controller", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))   # so that it can import a file next to it
    with contextlib.redirect_stdout(sys.stderr):
        try:
            spec.loader.exec_module(module)
        except Exception as error:
            raise SimulationError(_where(error, path)) from None
    if not callable(getattr(module, "control", None)):
        raise SimulationError(f"{path} has no control function. Write: {FORM}")
    return lambda state: _call(module.control, state, path)


def _call(control, state, path):
    with contextlib.redirect_stdout(sys.stderr):
        try:
            wanted = control(state)
        except Exception as error:
            raise SimulationError(f"At {state['time']:.3f} s {_where(error, path)} Nothing was saved.") from None
    if wanted is not None and not isinstance(wanted, dict):
        raise SimulationError(f"control(state) must return a dict such as {{\"<control>\": 0.3}}, or None to stop. "
                              f"It returned {type(wanted).__name__}. Nothing was saved.")
    return wanted


def _where(error, path) -> str:
    lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__) if Path(frame.filename) == path]
    line = getattr(error, "lineno", None) if isinstance(error, SyntaxError) else (lines[-1] if lines else None)
    return f"{path.name}{f', line {line}' if line else ''}: {type(error).__name__}: {error}."


def run(simulation, control, seconds: float, rate: float) -> dict:
    """Call control(state) `rate` times a simulated second for this long, or until it returns None."""
    step = simulation.model.opt.timestep
    held = max(1, round(1 / rate / step))
    describer, tally = Describer(simulation), Tally()
    left, stopped = max(1, round(seconds / step)), False
    while left > 0:
        state = describer.describe(simulation.now())
        wanted = control(state)
        if wanted is None:
            stopped = True
            break
        tally.add(state, simulation.hold(wanted))
        simulation.advance(min(held, left))
        left -= held
    summary = tally.summary(describer.describe(simulation.now()), stopped)
    return {**summary, "control_rate": round(1 / (held * step), 2)}   # the robot's time step rounds the one asked for


class Tally:
    """What one agent needs to judge a run without watching it."""

    def __init__(self):
        self.states, self.limited = [], {}

    def add(self, state: dict, limited: dict) -> None:
        self.states.append(state)
        for name, (value, low, high) in limited.items():
            count, furthest = self.limited.get(name, (0, value))
            beyond = max(value, furthest) if value > high else min(value, furthest)
            self.limited[name] = (count + 1, beyond)

    def summary(self, last: dict, stopped: bool = False) -> dict:
        states = [*self.states, last]
        first, seconds = states[0], last["time"] - states[0]["time"]
        found = {"from": first["time"], "to": last["time"]}
        if stopped:
            found["stopped_by_controller"] = True
        if "base" in last:
            found.update(self._travel(states, seconds))
        ground = self._ground(states)
        if ground:
            found["share_of_time_touching"] = ground
        if self.limited:
            found["asked_out_of_range"] = {
                name: {"furthest": round(value, 4), "share_of_time": round(count / len(self.states), 2)}
                for name, (count, value) in self.limited.items()}
        return found

    def _travel(self, states, seconds) -> dict:
        poses = [(state["time"], state["base"]) for state in states]
        moved = [round(b - a, 4) for a, b in zip(poses[0][1]["position"], poses[-1][1]["position"])]
        leaning = max(poses, key=lambda pose: pose[1]["tilt_degrees"])
        lowest = min(poses, key=lambda pose: pose[1]["position"][2])
        found = {"moved": moved,
                 "average_speed": round((moved[0] ** 2 + moved[1] ** 2) ** 0.5 / seconds, 4) if seconds else 0.0,
                 "most_tilt": {"degrees": leaning[1]["tilt_degrees"], "at": leaning[0]},
                 "lowest_height": {"metres": lowest[1]["position"][2], "at": lowest[0]}}
        fallen = next((time for time, base in poses if base["tilt_degrees"] > FALLEN), None)
        if fallen is not None:
            found["tilt_passed_60_degrees_at"] = fallen
        return found

    def _ground(self, states) -> dict:
        counts = {}
        for state in states:
            for name in {f"{pair['body']} on {pair['on']}" for pair in state["touching"]}:
                counts[name] = counts.get(name, 0) + 1
        most = sorted(counts.items(), key=lambda item: -item[1])[:8]
        return {name: round(count / len(states), 2) for name, count in most}

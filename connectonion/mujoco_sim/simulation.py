"""
Purpose: Keep one MuJoCo simulation in one .sim file, and move its time forward
LLM-Note:
  Dependencies: imports from [json, hashlib, os, numpy, mujoco (extra)] | imported by [mujoco_sim/state.py, controller.py, picture.py, cli/commands/mujoco_commands.py] | tested by [tests/unit/test_mujoco_simulation.py]
  Data flow: create(model file) or read(.sim) → Simulation (model + MuJoCo's own state vector + past frames) → advance() → save()
  State/Effects: save() replaces the .sim in one step, and refuses when another command changed it meanwhile
  Integration: the .sim holds numbers and the robot file's path, never the robot itself; loading it runs no code
  Errors: SimulationError; a failed command leaves the .sim as it was

A simulation is a file and not a background process, so that a command needs nothing but its arguments: two agents
can't touch each other's robot by accident, `cp walk.sim try2.sim` tries something else from the same moment, and there
is nothing to stop or clean up.
"""

import hashlib
import json
import math
import os
import re
import sys
import zipfile
from pathlib import Path

from . import SimulationError

FORMAT = 1
FRAMES_PER_SECOND = 30
MAX_FRAMES = 120 * FRAMES_PER_SECOND   # the last two minutes, for frames, film and rewind
MISSING = ("MuJoCo is not installed here. Run: pip install 'connectonion[mujoco]'  "
           "(installed with uv: uv tool install --reinstall 'connectonion[mujoco]')")


def _can_load(*libraries) -> bool:
    import ctypes
    for name in libraries:
        try:
            ctypes.CDLL(name)
            return True
        except OSError:
            continue
    return False


def engine():
    """The mujoco module. On Linux it picks a way to draw without a screen, which has to happen before the import."""
    if sys.platform.startswith("linux") and not os.environ.get("MUJOCO_GL") and "mujoco" not in sys.modules:
        if _can_load("libEGL.so.1", "libEGL.so"):
            os.environ["MUJOCO_GL"] = "egl"
        elif _can_load("libOSMesa.so.8", "libOSMesa.so.6", "libOSMesa.so"):
            os.environ["MUJOCO_GL"] = "osmesa"
    try:
        import mujoco
    except (ImportError, OSError, RuntimeError) as error:   # a missing library, or a MUJOCO_GL it doesn't know
        if getattr(error, "name", None) == "mujoco":
            raise SimulationError(MISSING) from None
        raise SimulationError(f"MuJoCo is installed but doesn't load: {error}") from None
    mujoco.set_mju_user_warning(_warn)
    return mujoco


def _warn(words: str) -> None:
    """MuJoCo's own warnings, on stderr. By itself it writes them to a MUJOCO_LOG.TXT wherever you happen to be."""
    if "Nan, Inf or huge value" not in words:   # advance() says that one better
        print(f"MuJoCo: {words.strip()}", file=sys.stderr)


def _compile(path: Path):
    """The model in a robot file (MJCF .xml, or URDF), and a fingerprint of it with everything it includes."""
    mujoco = engine()
    import numpy
    if not path.is_file():
        raise SimulationError(
            f"{path}: no such robot file. It is a MuJoCo .xml or a .urdf. Ready-made robots: "
            "git clone --depth 1 https://github.com/google-deepmind/mujoco_menagerie, "
            "then load a scene.xml from one of its folders.")
    try:
        model = mujoco.MjModel.from_xml_path(str(path))
    except (ValueError, mujoco.FatalError) as error:
        raise SimulationError(f"MuJoCo can't read {path}: {str(error).strip()}") from None
    compiled = numpy.empty(mujoco.mj_sizeModel(model), numpy.uint8)
    mujoco.mj_saveModel(model, None, compiled)
    # Off, or MuJoCo answers a simulation that blew up by quietly starting it again from zero.
    model.opt.disableflags |= mujoco.mjtDisableBit.mjDSBL_AUTORESET
    return model, hashlib.sha256(compiled.tobytes()).hexdigest()


def names(model, kind: str) -> list:
    """Every body, joint, actuator, site, sensor, key or camera by name; the ones without a name get kind and number."""
    count = {"body": model.nbody, "joint": model.njnt, "actuator": model.nu, "site": model.nsite,
             "sensor": model.nsensor, "key": model.nkey, "cam": model.ncam}[kind]
    return [getattr(model, kind)(index).name or f"{kind}{index}" for index in range(count)]


class Simulation:
    """A model, MuJoCo's full state vector for it, and the frames that led there."""

    def __init__(self, path, robot, fingerprint, model, key):
        mujoco = engine()
        self.path, self.robot, self.fingerprint, self.model, self.key = path, robot, fingerprint, model, key
        self.data = mujoco.MjData(model)
        self.frames = []          # (time, state vector), oldest first
        self._seen = None         # the .sim file as it was read, to notice another writer
        self._start()

    def _start(self):
        mujoco = engine()
        if self.key:
            mujoco.mj_resetDataKeyframe(self.model, self.data, names(self.model, "key").index(self.key))
        else:
            mujoco.mj_resetData(self.model, self.data)
        self.frames = [self.vector()]

    @property
    def time(self) -> float:
        return float(self.data.time)

    def vector(self):
        import numpy
        mujoco = engine()
        whole = mujoco.mjtState.mjSTATE_INTEGRATION
        vector = numpy.empty(mujoco.mj_stateSize(self.model, whole))
        mujoco.mj_getState(self.model, self.data, vector, whole)
        return vector

    def set_vector(self, vector, data=None):
        mujoco = engine()
        mujoco.mj_setState(self.model, self.data if data is None else data, vector, mujoco.mjtState.mjSTATE_INTEGRATION)

    def at(self, vector):
        """A copy of the world at one moment, with everything MuJoCo derives from it worked out.

        A copy, because working it out also nudges the solver's starting point: reading must not change what
        happens next.
        """
        mujoco = engine()
        copy = mujoco.MjData(self.model)
        self.set_vector(vector, copy)
        mujoco.mj_forward(self.model, copy)
        return copy

    def now(self):
        return self.at(self.vector())

    def hold(self, controls: dict) -> dict:
        """Set these controls until something sets them again. Returns those that were out of range, with their range."""
        known, limited = names(self.model, "actuator"), {}
        for name, value in controls.items():
            if name not in known:
                raise SimulationError(f"{name!r} is not a control of this robot. {self._controls(name, known)}")
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise SimulationError(f"{name} must be a number, not {value!r}.") from None
            if not math.isfinite(value):
                raise SimulationError(f"{name} must be a finite number, not {value}.")
            index = known.index(name)
            if self.model.actuator_ctrllimited[index]:
                low, high = (float(edge) for edge in self.model.actuator_ctrlrange[index])
                if not low <= value <= high:
                    limited[name] = (value, low, high)
                    value = min(max(value, low), high)
            self.data.ctrl[index] = value
        return limited

    def _controls(self, name, known) -> str:
        import difflib
        if not known:
            return "It has none: add an <actuator> to the robot file."
        close = difflib.get_close_matches(name, known, 3)
        return f"Did you mean {', '.join(close)}?" if close else f"It has {', '.join(known)}."

    def advance(self, steps: int) -> None:
        """Let this many of the robot's own time steps pass."""
        mujoco = engine()
        broken = [mujoco.mjtWarning.mjWARN_BADQPOS, mujoco.mjtWarning.mjWARN_BADQVEL, mujoco.mjtWarning.mjWARN_BADQACC]
        for _ in range(steps):
            before = self.time
            mujoco.mj_step(self.model, self.data)
            if any(self.data.warning[kind].number for kind in broken):
                raise SimulationError(
                    f"The simulation blew up at {before:.3f} s: a position, speed or acceleration became infinite. "
                    f"Nothing was saved. Usual causes: a control that is too strong, bodies that start inside each "
                    f"other, or a timestep that is too long (this robot's is {self.model.opt.timestep:g} s).")
            if _frame(self.time) > _frame(self._frame_time(self.frames[-1])):
                self.frames.append(self.vector())
        del self.frames[:-MAX_FRAMES]

    def _frame_time(self, vector) -> float:
        return float(vector[0])   # mjSTATE_TIME is the first element

    def times(self) -> list:
        return [self._frame_time(vector) for vector in self.frames]

    def reset(self) -> None:
        self.data = engine().MjData(self.model)
        self._start()

    def rewind(self, moment: float) -> None:
        """Back to the last kept frame at or before this time; what came after it is dropped."""
        times = self.times()
        kept = [index for index, time in enumerate(times) if time <= moment + 1e-9]
        if not kept or moment > self.time + 1e-9:
            raise SimulationError(f"{moment:g} s isn't in this simulation. It has {times[0]:.2f} to {self.time:.2f} s.")
        del self.frames[kept[-1] + 1:]
        self.data = engine().MjData(self.model)
        self.set_vector(self.frames[-1])

    def save(self) -> None:
        """Replace the file in one step, so that a reader or a crash never meets half of it."""
        import numpy
        if self._seen != _stamp(self.path):
            raise SimulationError(f"Another command changed {self.path} while this one ran, so nothing was saved. "
                                  "Work on your own copy when two of you use one simulation.")
        about = {"format": FORMAT, "robot": str(self.robot), "fingerprint": self.fingerprint, "key": self.key}
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        try:
            with open(temporary, "wb") as file:
                numpy.savez_compressed(file, about=numpy.array(json.dumps(about)), state=self.vector(),
                                       frames=numpy.array(self.frames))
            os.replace(temporary, self.path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        self._seen = _stamp(self.path)


def _frame(time: float) -> int:
    """Which thirtieth of a second a time falls in, so that a film keeps the simulation's own speed."""
    return math.floor(time * FRAMES_PER_SECOND + 1e-6)


def _stamp(path: Path):
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return found.st_mtime_ns, found.st_size, found.st_ino


def create(robot: Path, path: Path, key: str = "") -> Simulation:
    """Start a simulation of a robot file. A pose named "home" is where it starts, when the file has one."""
    if path.exists():
        raise SimulationError(f"{path} exists already, and starting over would lose it. "
                              f"Next: co mujoco reset {quoted(path)}")
    if not path.parent.is_dir():
        raise SimulationError(f"{path.parent}: no such folder.")
    robot = robot.expanduser().resolve()
    model, fingerprint = _compile(robot)
    return Simulation(path, robot, fingerprint, model, _pose(model, key))


def _pose(model, key: str) -> str:
    poses = names(model, "key")
    if key and key not in poses:
        raise SimulationError(f"This robot has no pose {key!r}. " +
                              (f"It has {', '.join(poses)}." if poses else "Its file has no <keyframe>."))
    return key or ("home" if "home" in poses else "")


def _stored(path: Path) -> tuple:
    import numpy
    if not path.is_file():
        raise SimulationError(f"{path}: no such simulation. Next: co mujoco load <robot.xml> {quoted(path)}")
    try:
        with numpy.load(path, allow_pickle=False) as saved:
            about, state, frames = json.loads(str(saved["about"])), saved["state"], list(saved["frames"])
        if about["format"] != FORMAT:
            raise SimulationError(f"{path} was written by another version of co.")
        return about, state, frames
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile, EOFError):
        raise SimulationError(f"{path} is not a simulation made by co mujoco load.") from None


def read(path: Path) -> Simulation:
    """The simulation in a .sim file, exactly as the last command left it."""
    engine()
    stamp = _stamp(path)
    about, state, frames = _stored(path)
    model, fingerprint = _compile(Path(about["robot"]))
    if fingerprint != about["fingerprint"]:
        raise SimulationError(f"{about['robot']} (or MuJoCo itself) changed since this simulation started, so its past "
                              f"no longer fits. Next: co mujoco reset {quoted(path)}")
    simulation = Simulation(path, Path(about["robot"]), fingerprint, model, about["key"])
    simulation.set_vector(state)
    simulation.frames, simulation._seen = frames, stamp
    return simulation


def restart(path: Path, key: str = "") -> Simulation:
    """The same simulation from the beginning, with the robot file as it is now."""
    engine()
    stamp = _stamp(path)
    about, _, _ = _stored(path)
    model, fingerprint = _compile(Path(about["robot"]))
    poses = names(model, "key")
    key = key or (about["key"] if about["key"] in poses else "")
    simulation = Simulation(path, Path(about["robot"]), fingerprint, model, _pose(model, key))
    simulation._seen = stamp
    return simulation


def quoted(path) -> str:
    """A path as it has to be typed; a double-quoted one works in every shell co runs in."""
    return str(path) if re.fullmatch(r"[\w./\\:~+-]+", str(path)) else f'"{path}"'

"""co drone (#4221): fly a Crazyflie, a small indoor drone, through one short plan that ends in a landing.

The whole plan, landing included, goes into the drone's own memory before it takes off. A Crazyflie that is sent one
move at a time hovers after the last one it heard, so a program that dies leaves it in the air.
"""

import contextlib
import logging
import math
import queue
import re
import signal
import threading
import time

import typer

from .api import ExperimentError, emit, group, mutation

LOWEST, HIGHEST, FARTHEST = 20, 100, 150  # cm: height while moving, and distance from the start
SPEED, LONGEST, MOST = 25, 60, 20         # cm a second on average, seconds in the air, moves (its memory holds 31)
ENOUGH, LOW = 3.7, 3                      # volts at rest (full is 4.2); pm.state when the drone finds its battery low
WAYS = {"up": (0, 0, 1), "down": (0, 0, -1), "forward": (1, 0, 0), "back": (-1, 0, 0),
        "left": (0, 1, 0), "right": (0, -1, 0), "hover": (0, 0, 0)}
FACTORY = "radio://0/80/2M/E7E7E7E7E7"  # the address of a new Crazyflie
PLACE = ("stateEstimate.x", "stateEstimate.y", "stateEstimate.z")
UNSURE = ("kalman.varPX", "kalman.varPY", "kalman.varPZ")
NOTE = ("The drone flies through a real room with open propellers and sees nothing in its way. People, pets and cables "
        "must be clear of the path. co drone land brings it down early; co drone stop cuts the motors, and it falls.")

drone_app = group(
    "drone",
    "fly a Crazyflie, a small indoor drone, through one short plan.",
    "pip install cflib (Bitcraze's own library), plug in the Crazyradio, put the drone on the floor and switch it on. It "
    f"needs a Flow deck or another positioning system. If it is not at {FACTORY}, co env set DRONE_URI <address>",
    'fly "up 50, forward 50, land"',
    writes="Flies only with --yes. land and stop work at once, from any terminal.",
)


def _plan(text: str) -> list:
    """[(seconds, (x, y, z) in cm)] for each move, landing included, or an error naming the move that breaks a limit."""
    moves = [" ".join(move.lower().split()) for move in text.split(",") if move.strip()]
    if moves[-1:] == ["land"]:
        moves.pop()
    if not moves or not moves[0].startswith("up ") or len(moves) > MOST:
        raise ExperimentError(f'A plan starts with "up" and holds {MOST} moves at most. '
                              'Next: co drone fly "up 50, forward 50, land"')
    path = []
    for move in moves:
        path.append(_move(move, path[-1][1] if path else (0, 0, 0)))
    here = path[-1][1]
    path.append((max(2, here[2] / SPEED), (here[0], here[1], 0)))
    if sum(seconds for seconds, _ in path) > LONGEST:
        raise ExperimentError(f"The plan takes over {LONGEST} seconds in the air. Next: use fewer or shorter moves")
    return path


def _move(move: str, here: tuple) -> tuple:
    found = re.fullmatch(rf"({'|'.join(WAYS)}) (\d{{1,3}})", move)
    if not found:
        raise ExperimentError(f'"{move}" is not a move. Use up, down, forward, back, left or right with centimetres, '
                              'or hover with seconds; land comes last. Next: co drone fly "up 50, hover 3, land"')
    word, amount = found[1], int(found[2])
    x, y, z = there = tuple(at + way * amount for at, way in zip(here, WAYS[word]))
    if not LOWEST <= z <= HIGHEST or math.hypot(x, y) > FARTHEST:
        raise ExperimentError(f'"{move}" leads to {z} cm high and {math.hypot(x, y):.0f} cm from the start. The limits '
                              f"are {LOWEST} to {HIGHEST} cm high and {FARTHEST} cm away. Next: change that move")
    return max(1, amount if word == "hover" else amount / SPEED), there


def _pieces(path: list) -> list:
    """[(seconds, x, y, z)] as the drone stores a move: per axis, eight numbers of a curve in metres that starts and
    ends at rest. One more move aims below the floor, so that the motors idle there."""
    here, pieces = (0, 0, 0), []
    for seconds, there in [*path, (2, (*path[-1][1][:2], -20))]:
        curve = [(35, 4), (-84, 5), (70, 6), (-20, 7)]
        pieces.append((seconds, *([start / 100, 0, 0, 0, *((end - start) / 100 * part / seconds**power
                                                          for part, power in curve)] for start, end in zip(here, there))))
        here = there
    return pieces


def _files():
    from ....environment import global_config_dir

    folder = global_config_dir() / "drone"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@contextlib.contextmanager
def _link():
    """(cf, readings): the drone, and a queue that gets its battery and place 20 times a second."""
    try:
        import cflib.crtp
        from cflib.crazyflie import Crazyflie
        from cflib.crazyflie.log import LogConfig

        from ....environment import load_environment, setting
    except ImportError:
        raise ExperimentError("Bitcraze's library is not installed. Next: pip install 'connectonion[drone]'") from None
    load_environment()
    uri = setting("DRONE_URI") or FACTORY
    logging.getLogger("cflib").setLevel(logging.CRITICAL)
    cflib.crtp.init_drivers()
    cf, answered, why, readings = Crazyflie(rw_cache=str(_files())), threading.Event(), [], queue.Queue()
    # Its close_link() also sends "no thrust", and a drone in the air would drop.
    cf.commander.send_setpoint = lambda *_: None
    cf.connected.add_callback(lambda _: answered.set())
    cf.connection_failed.add_callback(lambda _, reason: (why.append(reason), answered.set()))
    log = LogConfig(name="co", period_in_ms=50)
    for name in ("pm.vbat", *PLACE, *UNSURE):
        log.add_variable(name, "float" if name in UNSURE else "FP16")
    log.add_variable("pm.state", "int8_t")
    log.data_received_cb.add_callback(lambda _, reading, __: readings.put(reading))
    try:
        cf.open_link(uri)
        if not answered.wait(20) or why:
            raise ExperimentError(f"The drone at {uri} does not answer. Is it on, is the radio in, and does no other "
                                  "program use it? cfclient shows your drone's address. Next: co env set DRONE_URI "
                                  + FACTORY)
        cf.log.add_config(log)
        log.start()
        yield cf, readings
    except queue.Empty:
        raise ExperimentError("The connection broke. A drone in the air has the whole plan: it finishes, lands, and "
                              "its propellers keep turning slowly until co drone land. Next: co drone land") from None
    finally:
        cf.close_link()


def _ready(cf, readings) -> float:
    """Refuse a drone that is not fit to fly, and return its battery in volts."""
    drone = cf.supervisor
    if drone.is_flying or not (drone.can_fly or drone.can_be_armed):  # old firmware answers neither
        raise ExperimentError(f"The drone is not ready to take off. Its states: {drone.read_state_list()}. Put it flat "
                              "on the floor, switch it off and on, and update old firmware. Next: co drone status")
    battery = readings.get(timeout=2)
    if battery["pm.vbat"] < ENOUGH or battery["pm.state"]:
        raise ExperimentError(f"The battery is at {battery['pm.vbat']:.2f} volts, or on the charger. A flight needs "
                              f"{ENOUGH} and no cable. Next: charge it")
    cf.param.set_value("kalman.resetEstimation", "1")
    recent = []
    for _ in range(300):  # Bitcraze's own test: how unsure it is of its place holds still, here for two seconds
        now = readings.get(timeout=2)
        recent = [*recent[-39:], [now[axis] for axis in UNSURE]]
        if len(recent) == 40 and all(min(axis) > 0 and max(axis) - min(axis) < 0.001 for axis in zip(*recent)):
            return round(battery["pm.vbat"], 2)
    raise ExperimentError("The drone does not know where it is, so it would drift. It needs a Flow deck over a floor "
                          "with some pattern, or another positioning system. Next: co drone status")


def _told(word: str) -> bool:
    """Leave an order for the command that is flying, which holds the only radio. False when nobody takes it."""
    (_files() / word).touch()
    ends = time.monotonic() + 0.5
    while (_files() / word).exists() and time.monotonic() < ends:
        time.sleep(0.05)
    return _order() is None


def _order():
    word = next((word for word in ("stop", "land") if (_files() / word).exists()), None)
    if word:
        (_files() / word).unlink(missing_ok=True)
    return word


def _watch(readings, path: list, start: dict):
    """Follow the flight to its landing, or return early with the reason to end it."""
    began, climbed = time.monotonic(), path[0][0] + 1
    while (so_far := time.monotonic() - began) < sum(seconds for seconds, _ in path) + 1:
        now = readings.get(timeout=1)
        x, y, z = (100 * (now[axis] - start[axis]) for axis in PLACE)
        if word := _order():
            return word
        if z > max(there[2] for _, there in path) + 30 or math.hypot(x, y) > FARTHEST + 50:
            return "it left its path"
        if climbed < so_far < climbed + 0.5 and z < path[0][1][2] / 2:
            return "it did not climb"
        if now["pm.state"] == LOW:
            return "its battery is low"
    return None


def _fly(cf, readings, path: list) -> None:
    from cflib.crazyflie.mem import MemoryElement, Poly4D

    _order()  # forget one that was left behind; from here on, each one counts
    memory = cf.mem.get_mems(MemoryElement.TYPE_TRAJ)[0]
    memory.trajectory = [Poly4D(seconds, *(Poly4D.Poly(axis) for axis in axes)) for seconds, *axes in _pieces(path)]
    if not memory.write_data_sync():
        raise ExperimentError("The plan did not reach the drone, which stays on the ground. Next: run it again")
    cf.high_level_commander.define_trajectory(1, 0, len(memory.trajectory))
    if not cf.supervisor.is_armed:
        cf.supervisor.send_arming_request(True)
        time.sleep(1.5)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # a kill lands it, as Ctrl-C does
    readings.queue.clear()
    start = readings.get(timeout=1)
    cf.commander.send_notify_setpoint_stop()  # another program's last order would outrank the plan
    try:
        cf.high_level_commander.start_trajectory(1, relative_position=True, relative_yaw=True)
        early = _watch(readings, path, start)
    except KeyboardInterrupt:
        early = "land"
    if early and early != "stop":
        ends = time.monotonic() + _land(cf, readings, start[PLACE[2]]) + 0.5
        while early != "stop" and time.monotonic() < ends:
            time.sleep(0.05)
            early = _order() or early
    if early == "stop":
        cf.supervisor.send_emergency_stop()
    cf.high_level_commander.stop()
    time.sleep(0.5)
    if cf.supervisor.is_locked or cf.supervisor.is_tumbled or cf.supervisor.is_crashed:
        raise ExperimentError("The motors are off and the drone fell or tipped over. Look at it, and switch it off and "
                              "on before the next flight. Next: co drone status")
    emit({"landed": True, "early_because": {"land": "told to"}.get(early, early)})


def _land(cf, readings, floor: float = 0.0) -> float:
    """Down from here, in the seconds returned, then motors off. The drone does this alone once told."""
    readings.queue.clear()
    height = readings.get(timeout=2)[PLACE[2]] - floor
    seconds = max(2, height * 100 / SPEED)
    if height < 0.05:
        cf.high_level_commander.stop()
    else:
        cf.high_level_commander.land(floor, seconds)
    return seconds


@drone_app.command("status", epilog="Example: co drone status")
def drone_status():
    """Print the drone's battery, height and state, such as flying, tumbled or locked. Read-only."""
    with _link() as (cf, readings):
        now = readings.get(timeout=2)
        emit({"drone": cf.link_uri, "battery_volts": round(now["pm.vbat"], 2), "enough_to_fly": now["pm.vbat"] >= ENOUGH,
              "height_cm": round(now[PLACE[2]] * 100), "states": cf.supervisor.read_state_list()})


@drone_app.command("fly", epilog='Example: co drone fly "up 50, forward 50, hover 3, land"  |  the same with --yes')
def drone_fly(
    plan: str = typer.Argument(..., help="Moves with commas between: up, down, forward, back, left, right in "
                                         "centimetres, hover in seconds. It starts with up and always ends in a landing"),
    yes: bool = typer.Option(False, "--yes", help="Take off and fly it; otherwise check the drone and preview"),
):
    """Flies one plan and lands, only with --yes. Runs until the drone is down. Otherwise it checks the drone and previews.

    forward is where the drone's nose points at take-off. It stays 20 to 100 cm high, within 150 cm of the start and
    60 seconds in the air. Ending this command, by Ctrl-C or a kill, lands it.
    """
    path = _plan(plan)
    with _link() as (cf, readings):
        body = {"battery_volts": _ready(cf, readings), "seconds": round(sum(seconds for seconds, _ in path)),
                "path_cm": [{"forward": x, "left": y, "height": z} for _, (x, y, z) in path]}
        if mutation(yes, "Take off and fly this path", body, {"drone": cf.link_uri}, NOTE):
            _fly(cf, readings, path)


@drone_app.command("land", epilog="Example: co drone land")
def drone_land():
    """Starts a landing at once, straight down, and switches the motors off. Works while another terminal flies the drone."""
    if not _told("land"):
        with _link() as (cf, readings):
            _land(cf, readings)
            time.sleep(0.3)  # orders leave from another thread
    emit({"landing": True})


@drone_app.command("stop", epilog="Example: co drone stop")
def drone_stop():
    """Stops the motors at once, so a flying drone FALLS. For danger only; land is the gentle way. Works while another terminal flies it."""
    if not _told("stop"):
        with _link() as (cf, _):
            cf.supervisor.send_emergency_stop()
            time.sleep(0.3)
    emit({"motors": "off"})

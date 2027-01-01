"""The robot side of co unitree (#4248), run by the Python that Unitree's own SDK is installed in.

It needs that Python and unitree_sdk2py, never ConnectOnion. One request comes in, one line of JSON goes out. The robot
walks only while the other end holds stdin open, so a co that is killed stops it too.
"""

import json
import math
import os
import signal
import sys
import threading
import time
from importlib import metadata

DAMP, STOP = 1001, 1003  # Unitree's numbers for the two calls that end a walk
REMOTE = "press stop on the robot's own remote if it moves"
MODES = ("idle", "balanced stand", "pose", "walking", None, "lying down", "joints locked", "joints limp",
         "recovering", None, "sitting")


class RobotError(Exception):
    """Something the agent can act on: what is wrong, and the next step."""


def connect(sim, network):
    try:
        dds = metadata.version("cyclonedds")
        from unitree_sdk2py.core.channel import ChannelFactoryInitialize
    except ImportError:
        raise RobotError("The Python in UNITREE_PYTHON has no Unitree SDK.", "co unitree --help")
    if not dds.startswith("0.10."):
        raise RobotError(f"The SDK is installed with cyclonedds {dds}, which connects and then hears nothing from the "
                         "robot. It needs 0.10.2, which needs Python 3.10.", "co unitree --help")
    if sim:
        network = "lo0" if sys.platform == "darwin" else "lo"
    try:
        ChannelFactoryInitialize(1 if sim else 0, network)
    except Exception:  # the SDK raises nothing narrower
        raise RobotError(f"This computer has no network interface called {network or '(automatic)'} that works.",
                         "co env set UNITREE_NETWORK <interface>, the one with the robot's cable")


def read(sim):
    """What the robot says about itself now."""
    from unitree_sdk2py.core.channel import ChannelSubscriber
    from unitree_sdk2py.idl.unitree_go.msg.dds_ import LowState_, SportModeState_

    low, sport = ChannelSubscriber("rt/lowstate", LowState_), ChannelSubscriber("rt/sportmodestate", SportModeState_)
    low.Init()
    sport.Init()
    body, motion = low.Read(3), sport.Read(3)
    if not body or not motion:
        raise RobotError("Unitree's simulator is not running on this computer." if sim else
                         "No robot answered. It must be a Go2 EDU, switched on, on the same network cable.",
                         "start unitree_mujoco.py" if sim else "co env set UNITREE_NETWORK <interface>")
    w, x, y, z = body.imu_state.quaternion
    mode = MODES[motion.mode] if motion.mode < len(MODES) else None
    return {
        # The simulator sends zero for what it does not simulate, and an empty battery would be a false alarm.
        "battery_percent": None if sim else body.bms_state.soc,
        "mode": None if sim else mode or f"number {motion.mode}",
        "roll_degrees": round(math.degrees(math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)))),
        "pitch_degrees": round(math.degrees(math.asin(max(-1, min(1, 2 * (w * y - z * x)))))),
        "speed": round(math.hypot(*motion.velocity[:2]), 2),
        "position": [round(value, 2) for value in motion.position],
    }


def service(sim):
    """Unitree's walking service, once it has answered a stop. One that cannot is never told to move."""
    from unitree_sdk2py.go2.sport.sport_client import SportClient

    robot = SportClient()
    robot.SetTimeout(1.0)
    robot.Init()
    stopped = halt(robot)
    if not stopped and sim:
        raise RobotError("Unitree's simulator has no walking service: it only takes orders for single motors.",
                         "co unitree state --sim")
    if not stopped:
        raise RobotError("The robot did not confirm a stop, so nothing else was sent to it.", REMOTE)
    return robot


def halt(robot):
    """Stop walking and stay standing. Asks three times, and says whether the robot confirmed."""
    return any(robot.StopMove() == 0 for _ in range(3))


def stand(robot):
    if robot.StandUp():
        raise RobotError("The robot refused to stand up.", "co unitree state")
    time.sleep(2)  # StandUp ends with the joints locked; BalanceStand frees them for walking
    if robot.BalanceStand():
        raise RobotError("The robot stood up but refused to balance.", "co unitree state")


def changed(path):
    return os.stat(path).st_mtime_ns if os.path.exists(path) else 0


def walk(robot, speed, seconds, stop_file):
    """Repeat the speed ten times a second until the time is up, or anybody asks for a stop."""
    from unitree_sdk2py.core.channel import ChannelSubscriber
    from unitree_sdk2py.idl.unitree_api.msg.dds_ import Request_

    done, why = threading.Event(), []

    def end(reason):
        why.append(reason)
        done.set()

    def listen():
        while os.read(0, 64):
            pass
        end("interrupted")

    def heard(order):
        if order.header.identity.api_id in (DAMP, STOP):
            end("stopped by another command")

    threading.Thread(target=listen, daemon=True).start()
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: end("interrupted"))
    orders = ChannelSubscriber("rt/api/sport/request", Request_)  # where a stop from any computer passes by
    orders.Init(heard, 10)
    start, touched = time.monotonic(), changed(stop_file)
    try:
        while not done.is_set() and time.monotonic() - start < seconds:
            robot.Move(*speed)
            done.wait(0.1)
            if changed(stop_file) != touched:  # co unitree stop on this computer, a second ahead of its call
                end("stopped by another command")
    finally:
        lasted, ended = time.monotonic() - start, why[0] if why else "time was up"  # before our own stop is heard too
        if not halt(robot):
            raise RobotError("The robot did not confirm the stop and may still be walking.", REMOTE)
    return {"walked_seconds": round(lasted, 1), "ended": ended}


def run(do, sim, network, **request):
    connect(sim, network)
    if do == "state":
        return read(sim)
    if do == "stop":
        service(sim)  # its first act is the stop
        return {"stopped": True}
    before = read(sim)
    robot = service(sim)
    if do == "stand":
        stand(robot)
        return read(sim)
    walked = walk(robot, **request)
    time.sleep(0.5)
    after = read(sim)
    return {**walked, "moved_metres": round(math.dist(before["position"][:2], after["position"][:2]), 2), "now": after}


if __name__ == "__main__":
    try:
        result = {"answer": run(**json.loads(sys.argv[1]))}
    except RobotError as error:
        result = {"error": error.args[0], "next": error.args[1]}
    print(json.dumps({"co_unitree": result}), flush=True)
    os._exit(0)  # the SDK's own threads would hold a normal exit

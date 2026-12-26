"""`co unitree` (#4248), offline: the real two-process path, with a small stand-in for Unitree's SDK.

FAKE is a package tree the robot side finds in place of the SDK. It writes every call to a log and reads how the
robot should behave from ROBOT, a JSON setting.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import unitree as module
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SIDE = Path(module.__file__).with_name("unitree_side.py")
CHANNEL = '''
import json, os, threading
from types import SimpleNamespace as N
ROBOT = json.loads(os.environ["ROBOT"])
def log(line):
    with open(os.environ["ROBOT_LOG"], "a") as file: file.write(line + "\\n")
def ChannelFactoryInitialize(domain, network):
    log(f"connect {domain} {network}")
    if network == "nope0": raise Exception("channel factory init error.")
class ChannelSubscriber:
    def __init__(self, topic, kind): self.topic = topic
    def Init(self, handler=None, queue=0):
        if handler and "order" in ROBOT:
            order = N(header=N(identity=N(api_id=ROBOT["order"])))
            threading.Timer(0.3, handler, [order]).start()
    def Read(self, timeout):
        if ROBOT.get("silent"): return None
        if self.topic == "rt/lowstate":
            return N(imu_state=N(quaternion=[0.9962, 0, 0.0872, 0]), bms_state=N(soc=81))
        return N(mode=ROBOT.get("mode", 1), velocity=[0.3, 0.4, 0], position=[1.234, 0, 0.3])
'''
SPORT = '''
from ...core.channel import ROBOT, log
class SportClient:
    def SetTimeout(self, seconds): pass
    def Init(self): self.stops = 0
    def _call(self, name):
        log(name)
        return ROBOT.get(name, 0)
    def StandUp(self): return self._call("StandUp")
    def BalanceStand(self): return self._call("BalanceStand")
    def Move(self, *speed): return self._call("Move " + " ".join(map(str, speed)))
    def StopMove(self):
        self.stops += 1
        return self._call("StopMove") or (3104 if self.stops > ROBOT.get("stops", 99) else 0)
'''


@pytest.fixture
def robot(monkeypatch, tmp_path):
    """Sets how the robot behaves, and gives back the calls it got."""
    sdk = tmp_path / "sdk"
    files = {"core/channel.py": CHANNEL, "go2/sport/sport_client.py": SPORT,
             "idl/unitree_go/msg/dds_.py": "LowState_ = SportModeState_ = None", "idl/unitree_api/msg/dds_.py": "Request_ = None"}
    for name, text in files.items():
        path = sdk / "unitree_sdk2py" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    settings = {"UNITREE_PYTHON": sys.executable}
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: settings.get(name))
    monkeypatch.setenv("PYTHONPATH", str(sdk))
    monkeypatch.setenv("ROBOT_LOG", str(tmp_path / "log"))

    class Robot:
        def behaves(self, dds="0.10.2", network=None, **how):
            monkeypatch.setenv("ROBOT", json.dumps(how))
            settings["UNITREE_NETWORK"] = network
            info = sdk / "cyclonedds-0.dist-info"
            info.mkdir(exist_ok=True)
            (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: cyclonedds\nVersion: {dds}\n", encoding="utf-8")

        def heard(self):
            log = tmp_path / "log"
            return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    robot = Robot()
    robot.settings = settings
    robot.behaves()
    return robot


def run(*args):
    result = runner.invoke(app, ["unitree", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["unitree", *args])
    assert isinstance(result.exception, ExperimentError), result.exception
    return str(result.exception)


def moves(robot):
    return [call for call in robot.heard() if call.startswith("Move")]


def test_state_is_in_units_a_person_uses(robot):
    assert run("state") == {"battery_percent": 81, "mode": "balanced stand", "roll_degrees": 0, "pitch_degrees": 10,
                            "speed": 0.5, "position": [1.23, 0, 0.3]}


def test_an_unknown_mode_is_given_as_its_number(robot):
    robot.behaves(mode=77)
    assert run("state")["mode"] == "number 77"


def test_the_simulator_has_its_own_channel_and_no_false_battery(robot):
    robot.behaves(network="eth0")
    state = run("state", "--sim")
    assert state["battery_percent"] is None and state["mode"] is None
    assert robot.heard()[0] in ("connect 1 lo", "connect 1 lo0")


def test_the_robot_is_reached_through_the_network_the_user_named(robot):
    robot.behaves(network="eth0")
    run("state")
    assert robot.heard() == ["connect 0 eth0"]


@pytest.mark.parametrize("command", [["stand"], ["walk", "--forward", "0.3", "--seconds", "2"]])
def test_a_preview_shows_the_battery_and_moves_nothing(robot, command):
    preview = run(*command)
    assert preview["target"]["battery_percent"] == 81
    assert robot.heard() == ["connect 0 None"]


def test_a_walk_says_how_far_it_goes_before_it_goes(robot):
    plan = run("walk", "--forward", "0.3", "--left", "0.4", "--turn", "0.785", "--seconds", "2")["body"]
    assert (plan["metres"], plan["turn_degrees"]) == (1.0, 90)


def test_a_walk_ends_with_a_stop_when_the_time_is_up(robot):
    walked = run("walk", "--forward", "0.3", "--seconds", "0.4", "--yes")
    assert walked["ended"] == "time was up" and walked["walked_seconds"] < 2
    calls = robot.heard()[1:]
    assert calls[0] == calls[-1] == "StopMove"
    assert set(calls[1:-1]) == {"Move 0.3 0.0 0.0"}


@pytest.mark.parametrize("order", [1001, 1003])
def test_a_stop_from_another_computer_ends_the_walk(robot, order):
    robot.behaves(order=order)
    walked = run("walk", "--forward", "0.3", "--seconds", "10", "--yes")
    assert walked["ended"] == "stopped by another command" and walked["walked_seconds"] < 8
    assert robot.heard()[-1] == "StopMove"


def test_another_order_does_not_end_the_walk(robot):
    robot.behaves(order=1008)
    assert run("walk", "--turn", "0.5", "--seconds", "0.8", "--yes")["ended"] == "time was up"


def start_walk(robot, tmp_path):
    request = {"do": "walk", "sim": False, "network": None, "speed": [0.3, 0, 0], "seconds": 30,
               "stop_file": str(tmp_path / "stop")}
    side = subprocess.Popen([sys.executable, str(SIDE), json.dumps(request)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    deadline = time.monotonic() + 20
    while not moves(robot) and time.monotonic() < deadline:
        time.sleep(0.05)
    return side


@pytest.mark.parametrize("how, ended", [("co is gone", "interrupted"), ("mark", "stopped by another command")])
def test_the_walk_ends_when_co_is_gone_or_co_stop_left_its_mark(robot, tmp_path, how, ended):
    side = start_walk(robot, tmp_path)
    if how == "mark":
        (tmp_path / "stop").touch()
        side.stdout.peek(1)
    side.stdin.close()
    with side.stdout as printed:
        answer = json.loads(printed.read())["co_unitree"]["answer"]
    side.wait()
    assert answer["ended"] == ended
    assert robot.heard()[-1] == "StopMove"


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a program without telling it")
def test_a_kill_of_the_robot_side_still_stops_the_robot(robot, tmp_path):
    side = start_walk(robot, tmp_path)
    side.send_signal(signal.SIGTERM)
    side.communicate()
    assert robot.heard()[-1] == "StopMove"


def test_stop_leaves_its_mark_before_it_waits_for_the_robot(robot):
    robot.behaves(StopMove=3104)
    assert "did not confirm a stop" in refused("stop")
    assert module._stop_file().exists()
    assert robot.heard().count("StopMove") == 3


def test_a_robot_that_cannot_confirm_a_stop_is_never_told_to_walk(robot):
    robot.behaves(StopMove=3104)
    assert "remote" in refused("walk", "--forward", "0.3", "--seconds", "1", "--yes")
    assert moves(robot) == []


def test_a_stop_that_is_not_confirmed_after_the_walk_is_an_error(robot):
    robot.behaves(stops=1)
    assert "may still be walking" in refused("walk", "--forward", "0.3", "--seconds", "0.2", "--yes")


def test_the_simulator_without_a_walking_service_says_what_does_work(robot):
    robot.behaves(StopMove=3104)
    assert "co unitree state --sim" in refused("stand", "--sim", "--yes")


def test_stand_frees_the_joints_after_standing_up(robot):
    run("stand", "--yes")
    assert robot.heard()[-2:] == ["StandUp", "BalanceStand"]


@pytest.mark.parametrize("how, words", [
    ({"dds": "11.1.1"}, "hears nothing"), ({"silent": True}, "No robot answered"), ({"network": "nope0"}, "called nope0")])
def test_what_is_wrong_with_the_connection_is_named(robot, how, words):
    robot.behaves(**how)
    assert words in refused("state")


def test_without_a_python_for_the_sdk_the_setup_is_shown(robot):
    robot.settings["UNITREE_PYTHON"] = None
    assert "--python 3.10" in refused("state")


def test_no_speed_is_refused_before_the_robot_is_asked(robot):
    assert "other than zero" in refused("walk", "--seconds", "2", "--yes")
    assert robot.heard() == []


@pytest.mark.parametrize("options", [["--forward", "3", "--seconds", "2"], ["--forward", "0.3", "--seconds", "60"]])
def test_a_walk_beyond_the_limits_is_refused(robot, options):
    assert runner.invoke(app, ["unitree", "walk", *options, "--yes"]).exit_code == 2
    assert robot.heard() == []

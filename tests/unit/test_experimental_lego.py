"""co lego: Pybricks' real compiler, with an invented hub and no radio."""

import asyncio
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

pytest.importorskip("pybricksdev")

import bleak
import pybricksdev.connections.pybricks as connections
from pybricksdev.ble.pybricks import PYBRICKS_SERVICE_UUID

from connectonion.cli.commands.experiments import lego
from connectonion.cli.commands.experiments.api import ExperimentError


class Hub:
    """A hub that prints what the test gives it, and runs until it is stopped when endless."""
    printed, endless, broken, log = [b"angle 90\r\n"], False, None, []

    def __init__(self, device):
        self.device, self.show, self.halt = device, None, asyncio.Event()
        self.stdout_observable = SimpleNamespace(subscribe=lambda show: setattr(self, "show", show))
        Hub.log = [device.address]

    async def connect(self):
        self.log.append("connect")

    async def disconnect(self):
        self.log.append("disconnect")

    async def download(self, path):
        self.log.append("download")

    async def run(self, path, line_handler):
        self.log.append("run")
        for data in self.printed:
            self.show(data)
        if self.broken:
            raise self.broken
        if self.endless:
            await self.halt.wait()

    async def stop_user_program(self):
        self.log.append("stop")
        self.halt.set()


@pytest.fixture(autouse=True)
def hub(monkeypatch, tmp_path):
    monkeypatch.setattr(Hub, "log", [])
    monkeypatch.setattr(connections, "PybricksHubBLE", Hub)
    monkeypatch.setattr(lego, "_running_file", lambda: tmp_path / "state" / "lego-running")
    monkeypatch.setattr(lego.signal, "signal", lambda *_: None)
    nearby(monkeypatch, ("Rover", PYBRICKS_SERVICE_UUID))
    return Hub


@pytest.fixture
def robot(tmp_path):
    file = tmp_path / "robot.py"
    file.write_text('print("hi")\n', encoding="utf-8")
    return file


def nearby(monkeypatch, *hubs):
    async def discover(timeout, return_adv):
        return {str(at): (SimpleNamespace(address=f"AA:0{at}"),
                          SimpleNamespace(service_uuids=[service], local_name=name, rssi=-50 - at))
                for at, (name, service) in enumerate(hubs)}
    monkeypatch.setattr(bleak.BleakScanner, "discover", staticmethod(discover))


def co(*words):
    return CliRunner().invoke(lego.lego_app, [str(word) for word in words])


def answer(*words):
    result = co(*words)
    assert result.exception is None, result.exception
    return json.loads(result.stdout.splitlines()[-1])


def refusal(*words):
    error = co(*words).exception
    assert isinstance(error, ExperimentError), error
    assert "Next:" in str(error)
    return str(error)


def test_hubs_tells_pybricks_from_legos_own_firmware(monkeypatch):
    nearby(monkeypatch, ("Rover", PYBRICKS_SERVICE_UUID), ("Spike", lego.SPIKE.upper()), ("Move", lego.LEGO),
           ("Headphones", "0000180f-0000-1000-8000-00805f9b34fb"))
    assert [(hub["name"], hub["firmware"]) for hub in answer("hubs")["hubs"]] == [
        ("Rover", "pybricks"), ("Spike", "lego"), ("Move", "lego")]


def test_no_hub_says_when_one_shows_up(monkeypatch):
    nearby(monkeypatch)
    said = answer("hubs")
    assert said["hubs"] == [] and "when it is on" in said["note"]


def test_check_compiles_without_a_hub(robot, hub):
    assert answer("check", robot)["bytes"] > 0 and hub.log == []


def test_a_mistake_in_the_program_is_named_and_nothing_is_sent(robot, hub):
    robot.write_text('print("hi"\n', encoding="utf-8")
    assert "SyntaxError" in refusal("check", robot)
    assert "SyntaxError" in refusal("run", robot, "--yes") and hub.log == []


def test_run_only_shows_the_plan_until_yes(robot, hub):
    said = answer("run", robot, "--seconds", 20)
    assert said["body"]["stops_after_seconds"] == 20 and "co lego stop" in said["note"] and hub.log == []


def test_run_prints_what_the_robot_prints_and_how_it_ended(robot, hub):
    result = co("run", robot, "--yes")
    assert result.stdout.splitlines() == ["angle 90", '{"ended": "by itself", "hub": "Rover"}']
    assert hub.log == ["AA:00", "connect", "download", "run", "disconnect"]


def test_a_letter_split_between_two_radio_packets_stays_whole(robot, monkeypatch):
    monkeypatch.setattr(Hub, "printed", ["你好\r\n".encode()[:4], "你好\r\n".encode()[4:]])
    assert co("run", robot, "--yes").stdout.splitlines()[0] == "你好"


def test_an_error_on_the_hub_is_in_the_answer(robot, monkeypatch):
    monkeypatch.setattr(Hub, "printed", [
        b'Traceback (most recent call last):\r\n  File "robot.py", line 4, in <module>\r\n',
        b"OSError: [Errno 95] EOPNOTSUPP: \r\n\r\nThe requested operation is not supported\r\n"])
    assert answer("run", robot, "--yes")["error"] == "OSError: [Errno 95] EOPNOTSUPP:"


def test_the_time_limit_stops_the_program(robot, monkeypatch, hub):
    monkeypatch.setattr(Hub, "endless", True)
    assert answer("run", robot, "--seconds", 1, "--yes")["ended"] == "time limit"
    assert hub.log[-2:] == ["stop", "disconnect"]


def test_stop_reaches_a_run_in_another_terminal(robot, monkeypatch, hub):
    monkeypatch.setattr(Hub, "endless", True)
    wait = asyncio.sleep

    async def stop_meanwhile(seconds):
        assert answer_of_stop()["stopping"] is True
        await wait(0)

    def answer_of_stop():
        return json.loads(co("stop").stdout)

    monkeypatch.setattr(lego.asyncio, "sleep", stop_meanwhile)
    assert answer("run", robot, "--yes")["ended"] == "stopped" and "stop" in hub.log


def test_an_interrupted_command_stops_the_program_too(robot, monkeypatch, hub, tmp_path):
    monkeypatch.setattr(Hub, "endless", True)

    async def interrupted():
        rover = Hub(SimpleNamespace(address="AA:00"))
        rover.show = lambda data: None
        task = asyncio.ensure_future(lego._run(rover, robot, 60))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(interrupted())
    assert hub.log[-1] == "stop" and not lego._running_file().exists()


def test_a_second_run_is_refused_but_an_old_trace_is_not(robot, hub):
    running = lego._running_file()
    running.parent.mkdir()
    running.touch()
    assert "co lego stop" in refusal("run", robot, "--yes") and hub.log == []
    os.utime(running, (time.time() - 60, time.time() - 60))
    assert "press the button" in refusal("stop")
    assert answer("run", robot, "--yes")["ended"] == "by itself"


def test_two_hubs_are_never_guessed_between(robot, monkeypatch, hub):
    nearby(monkeypatch, ("Rover", PYBRICKS_SERVICE_UUID), ("Truck", PYBRICKS_SERVICE_UUID))
    assert "Rover" in refusal("run", robot, "--yes") and hub.log == []
    assert answer("run", robot, "--hub", "truck", "--yes")["hub"] == "Truck" and hub.log[0] == "AA:01"
    assert "No hub called Tank" in refusal("run", robot, "--hub", "Tank", "--yes")


def test_legos_own_firmware_gets_a_clear_message(robot, monkeypatch, hub):
    nearby(monkeypatch, ("Spike", lego.SPIKE))
    assert "LEGO's own firmware" in refusal("run", robot, "--yes") and hub.log == []


def test_a_lost_hub_says_that_its_button_stops_it(robot, monkeypatch, hub):
    monkeypatch.setattr(Hub, "broken", connections.HubDisconnectError("disconnected during operation"))
    said = refusal("run", robot, "--yes")
    assert "disconnected" in said and "press the button" in said and not lego._running_file().exists()


def test_without_pybricks_tools_it_says_how_to_get_them(robot, monkeypatch):
    monkeypatch.setitem(sys.modules, "pybricksdev.compile", None)
    assert "pip install" in refusal("check", robot)

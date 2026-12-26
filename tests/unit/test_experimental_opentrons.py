"""`co opentrons` (#4311), offline: a robot that answers like Opentrons' own robot server, and a simulator that is a fake program."""

import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, opentrons
from connectonion.cli.main import app

runner = CliRunner()
TIPS, WATER = "labware-tips", "labware-water"


def step(kind, params, **result):
    return {"commandType": kind, "params": params, "result": result}


ANALYSIS = {
    "status": "completed", "errors": [], "pipettes": [{"mount": "right", "pipetteName": "p1000_single_flex"}],
    "liquids": [{"id": "red", "displayName": "Red water"}],
    "commands": [
        step("home", {}),
        step("loadModule", {"model": "heaterShakerModuleV1", "location": {"slotName": "C1"}}, moduleId="shaker"),
        step("loadLabware", {"loadName": "tiprack_200ul", "location": {"slotName": "D1"}}, labwareId=TIPS),
        step("loadLabware", {"loadName": "reservoir_15ml", "location": {"moduleId": "shaker"}}, labwareId=WATER),
        step("loadLiquid", {"liquidId": "red", "labwareId": WATER, "volumeByWell": {"A1": 5000.0}}),
        step("waitForResume", {"message": "Close the lid"}),
    ],
}


class Robot:
    """One robot. Its parts can be set; calls holds (method, path) of everything it was asked."""

    def __init__(self):
        self.model, self.door, self.estop = "OT-3 Standard", "closed", "disengaged"
        self.tools = [{"mount": "right", "ok": True, "instrumentName": "p1000_single_flex", "instrumentModel": "p1000_single_v3.4"}]
        self.analysis, self.run, self.calls, self.fail = dict(ANALYSIS), None, [], None

    def answer(self, method, path, body):
        if path == "health":
            return {"name": "bench", "robot_model": self.model, "api_version": "10.2.0"}
        if path == "robot/door/status":
            return {"data": {"status": self.door, "doorRequiredClosedForProtocol": True}}
        if path == "robot/control/estopStatus":
            return {"data": {"status": self.estop}}
        if path == "instruments":
            return {"data": self.tools}
        if path == "protocols":
            return {"data": {"id": "p1"}}
        if path == "protocols/p1/analyses":
            return {"data": [self.analysis]}
        if (method, path) == ("POST", "runs"):
            self.run = {"id": "r1", "protocolId": "p1", "status": "idle", "errors": [], "pipettes": []}
        elif path == "runs/r1/actions":
            self.run["status"] = {"play": "running", "pause": "paused", "stop": "stopped"}[body["data"]["actionType"]]
        elif path == "runs":
            links = {"current": {"href": "/runs/r1"}} if self.run else {}
            return {"data": [self.run] if self.run else [], "links": links}
        return {"data": self.run}

    def request(self, method, url, headers=None, json=None, **_):
        path = httpx.URL(url).path.lstrip("/")
        assert headers["Opentrons-Version"] == "*"
        self.calls.append((method, path))
        if self.fail:
            raise self.fail
        return httpx.Response(200, json=self.answer(method, path, json))

    def running(self):
        self.run = {"id": "r1", "protocolId": "p1", "status": "running", "errors": [],
                    "pipettes": [{"mount": "right", "pipetteName": "p1000_single_flex"}]}


@pytest.fixture
def robot(monkeypatch):
    robot = Robot()
    monkeypatch.setattr(httpx, "request", robot.request)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", {"OPENTRONS_URL": "http://192.168.1.50:31950"}.get)
    monkeypatch.setattr(opentrons.time, "sleep", lambda seconds: None)
    return robot


@pytest.fixture
def program(tmp_path):
    file = tmp_path / "rainbow.py"
    file.write_text("def run(protocol):\n    pass\n", encoding="utf-8")
    return str(file)


def co(*args):
    result = runner.invoke(app, ["opentrons", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["opentrons", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def simulator(monkeypatch, code=0, stdout="", stderr=""):
    monkeypatch.setattr(opentrons.shutil, "which", lambda name: name)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr))


def test_simulate_lists_the_first_steps_and_tells_how_many_there_are(monkeypatch, program):
    simulator(monkeypatch, stdout="Picking up tip\n\tAspirating 100 uL\n\nDropping tip\n")
    answer = co("simulate", program, "--limit", "2")
    assert answer["steps"] == 3 and answer["log"] == ["Picking up tip", "  Aspirating 100 uL"]


@pytest.mark.parametrize("stderr,said", [
    ("Loading defaults\nLocationIsOccupiedError [line 10]: D2 is taken\n", "[line 10]: D2 is taken"),
    ('File "parse.py", line 572\n  File "rainbow.py", line 3\n    plate = \nSyntaxError: invalid syntax\n', "line 3: SyntaxError"),
    ("RuntimeError: This protocol is designed for an OT-2 robot. To utilize", "uv tool install --force 'opentrons<9.1'"),
])
def test_a_program_that_fails_names_the_line_and_the_reason(monkeypatch, program, stderr, said):
    simulator(monkeypatch, code=1, stderr=stderr)
    assert said in failure("simulate", program)


def test_a_line_number_inside_opentrons_own_code_is_not_blamed_on_the_program(monkeypatch, program):
    simulator(monkeypatch, code=1, stderr='File "parse.py", line 572\nMalformedPythonProtocolError: apiLevel not declared\n')
    assert "572" not in failure("simulate", program)


def test_without_the_simulator_it_names_the_package_for_each_robot(monkeypatch, program):
    monkeypatch.setattr(opentrons.shutil, "which", lambda name: None)
    said = failure("simulate", program)
    assert "uv tool install opentrons" in said and "OT-2" in said


@pytest.mark.parametrize("command", ["simulate", "upload"])
def test_a_missing_or_wrong_file_is_refused_before_anything_starts(robot, tmp_path, command):
    assert "no such file" in failure(command, str(tmp_path / "none.py"))
    (tmp_path / "plan.json").write_text("{}", encoding="utf-8")
    assert "not a Python file" in failure(command, str(tmp_path / "plan.json"))
    assert not robot.calls


def test_status_tells_tools_door_emergency_stop_and_the_last_program(robot):
    answer = co("status")
    assert (answer["model"], answer["tools"], answer["door"]) == ("Flex", {"right": "p1000_single_flex"}, "closed")
    assert answer["emergency_stop"] == "disengaged" and answer["last_run"] is None


def test_status_never_asks_for_the_tools_while_a_program_runs(robot):
    robot.running()
    answer = co("status")
    assert answer["last_run"]["status"] == "running" and answer["tools"] == {"right": "p1000_single_flex"}
    assert ("GET", "instruments") not in robot.calls


def test_an_ot2_is_not_asked_for_an_emergency_stop_it_does_not_report(robot):
    robot.model = "OT-2 Standard"
    assert co("status")["emergency_stop"] == "not reported"
    assert ("GET", "robot/control/estopStatus") not in robot.calls


def test_upload_gives_the_id_and_what_a_person_must_set_up(robot, program):
    answer = co("upload", program)
    assert answer["protocol"] == "p1" and answer["steps"] == 6
    assert answer["set_up_by_hand"] == [{"what": "heaterShakerModuleV1", "where": "C1"}, {"what": "tiprack_200ul", "where": "D1"},
                                        {"what": "reservoir_15ml", "where": "on heaterShakerModuleV1"}]
    assert answer["liquids"] == [{"liquid": "Red water", "where": "on heaterShakerModuleV1", "ul": {"A1": 5000.0}}]
    assert answer["waits_for_resume"] == ["Close the lid"]


def test_a_program_the_robot_refuses_is_told_with_its_reason(robot, program):
    robot.analysis = {**ANALYSIS, "errors": [{"detail": "[line 10]: D2 is taken"}]}
    assert "[line 10]: D2 is taken" in failure("upload", program)
    assert "[line 10]: D2 is taken" in failure("run", "p1", "--yes")
    assert ("POST", "runs") not in robot.calls


def test_run_previews_and_starts_only_with_yes(robot):
    preview = co("run", "p1")
    assert preview["target"]["not_ready"] == [] and "moves with force" in preview["note"]
    assert all(method == "GET" for method, _ in robot.calls)
    assert co("run", "p1", "--yes")["status"] == "running"
    assert robot.calls[-3:-1] == [("POST", "runs"), ("POST", "runs/r1/actions")]


@pytest.mark.parametrize("change,said", [
    ({"door": "open"}, "The door is open"), ({"estop": "physicallyEngaged"}, "emergency stop is physicallyEngaged"),
    ({"tools": []}, "right arm needs p1000_single_flex and has nothing"),
    ({"tools": [{"mount": "right", "ok": True, "instrumentModel": "p50_single_flex"}]}, "has p50_single_flex"),
])
def test_a_robot_that_is_not_ready_is_not_started(robot, change, said):
    vars(robot).update(change)
    assert said in co("run", "p1")["target"]["not_ready"][0]
    assert said in failure("run", "p1", "--yes")
    assert all(method == "GET" for method, _ in robot.calls)


def test_a_busy_robot_is_not_given_a_second_program(robot):
    robot.running()
    assert "The robot is busy" in failure("run", "p1", "--yes")


def test_an_ot2_takes_a_newer_pipette_than_the_program_names(robot):
    robot.model, robot.tools = "OT-2 Standard", [{"mount": "right", "ok": True, "instrumentModel": "p1000_single_gen2"}]
    assert co("run", "p1")["target"]["not_ready"] == []


def test_pause_and_stop_act_at_once_and_resume_waits_for_yes(robot):
    robot.running()
    assert co("pause")["status"] == "paused"
    assert "hands inside" in co("resume")["note"] and robot.run["status"] == "paused"
    assert co("resume", "--yes")["status"] == "running"
    assert co("stop")["status"] == "stopped"
    assert "not running anything" in failure("stop")


@pytest.mark.parametrize("error,said", [(httpx.ConnectError("off"), "not answering"), (httpx.ReadTimeout("slow"), "went silent")])
def test_a_stop_that_may_not_have_arrived_points_to_the_button(robot, error, said):
    robot.fail = error
    message = failure("stop")
    assert said in message and "emergency stop button" in message

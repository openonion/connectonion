"""co smartthings: Samsung appliances through SmartThings' own command line, which is replaced here."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import smartthings
from connectonion.cli.commands.experiments.api import ExperimentError

WASHER = "11111111-1111-4111-8111-111111111111"
AC = "22222222-2222-4222-8222-222222222222"
FRIDGE = "33333333-3333-4333-8333-333333333333"
REFUSED = 'Request to API failed with status {}\nResponse:  {{\n    "error": {{\n        "message": "Nothing for you here"\n    }}\n}}\n'


def programme(machine, step, minutes=0, name="washer"):
    end = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {f"{name}OperatingState": {"machineState": {"value": machine}, f"{name}JobState": {"value": step},
                                      "completionTime": {"value": end}}}


def target(value, unit="C", lowest=16, highest=30):
    return {"thermostatCoolingSetpoint": {"coolingSetpoint": {"value": value, "unit": unit},
                                          "coolingSetpointRange": {"value": {"minimum": lowest, "maximum": highest}, "unit": unit}}}


class House:
    """What the command line answers. states[id] is a list: one entry per question, and the last one stays."""

    def __init__(self):
        self.labels = {WASHER: "Washer", AC: "Bedroom AC", FRIDGE: "Fridge"}
        self.states = {WASHER: [{"main": programme("stop", "none")}], AC: [{"main": target(26)}],
                       FRIDGE: [{"main": {}, "cooler": target(3, lowest=1, highest=7), "freezer": target(-18, lowest=-23, highest=-15)}]}
        self.sent, self.slept, self.obeys = [], [], True

    def run(self, command, **kwargs):
        what, *rest = command[1:]
        if what == "devices":
            answer = [{"deviceId": one, "label": label, "healthState": {"state": "ONLINE"},
                       "components": [{"categories": [{"name": "Washer"}]}]} for one, label in self.labels.items()]
        elif what == "devices:commands":
            self.sent.append(rest)
            if self.obeys and isinstance(self.states[rest[0]][0], dict):
                part, value = rest[1].split(":")[0], json.loads(rest[1].split("(")[1][:-1])
                self.states[rest[0]][0][part]["thermostatCoolingSetpoint"]["coolingSetpoint"]["value"] = value
            return subprocess.CompletedProcess(command, 0, "Command executed successfully\n", "")
        else:
            states = self.states[rest[0]]
            answer = states.pop(0) if len(states) > 1 else states[0]
            if isinstance(answer, str):
                return subprocess.CompletedProcess(command, 1, "", answer)
            answer = {"components": answer}
        return subprocess.CompletedProcess(command, 0, json.dumps(answer), "")


@pytest.fixture
def house(monkeypatch):
    house = House()
    monkeypatch.setattr(smartthings.shutil, "which", lambda name: name)
    monkeypatch.setattr(smartthings.subprocess, "run", house.run)
    monkeypatch.setattr(smartthings.time, "sleep", house.slept.append)
    return house


def co(*args):
    result = CliRunner().invoke(smartthings.smartthings_app, list(args))
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return json.loads(result.stdout) if result.exit_code == 0 else result.output


def answers_with(monkeypatch, code, out="", err=""):
    monkeypatch.setattr(smartthings.subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, code, out, err))


def test_devices_get_a_name_that_needs_no_quotes(house):
    assert [one["name"] for one in co("devices")] == ["washer", "bedroom-ac", "fridge"]


def test_a_device_id_that_is_no_id_is_left_out(house):
    house.labels["--output=x"] = "Strange"
    assert len(co("devices")) == 3


def test_status_says_the_step_and_the_minutes_left(house):
    house.states[WASHER] = [{"main": programme("run", "rinse", 34)}]
    part, = co("status", "Washer")["programme"]
    assert (part["step"], part["running"], part["minutes_left"]) == ("rinse", True, 34)


def test_the_end_of_an_earlier_wash_is_not_shown_as_time_left(house):
    assert co("status", "washer")["programme"][0]["minutes_left"] is None


def test_status_counts_the_groups_it_leaves_out_and_all_shows_them(house):
    house.states[AC][0]["main"]["samsungce.dongle"] = {"version": {"value": "1"}}
    short = co("status", "bedroom-ac")
    assert short["left_out"].startswith("1 ")
    assert short["state"]["main"]["thermostatCoolingSetpoint.coolingSetpoint"] == "26 C"
    assert co("status", "bedroom-ac", "--all")["state"]["main"]["samsungce.dongle.version"] == "1"


def test_a_name_two_devices_share_is_refused_with_both_ids(house):
    house.labels[FRIDGE] = "washer"
    said = co("status", "washer")
    assert "2 devices" in said and WASHER in said and FRIDGE in said


def test_wait_asks_rarely_and_then_every_minute_near_the_end(house):
    house.states[WASHER] = [{"main": programme("run", "wash", 60)}, {"main": programme("run", "wash", 30)},
                            {"main": programme("run", "spin", 3)}, {"main": programme("stop", "finish")}]
    assert co("wait", "washer")["over"] is True
    assert house.slept == [240, 240, 60]


def test_wait_ends_when_a_dryer_only_tumbles_against_wrinkles(house):
    house.states[WASHER] = [{"main": programme("run", "drying", 2, "dryer")}, {"main": programme("run", "wrinklePrevent", 2, "dryer")}]
    assert co("wait", "washer")["over"] is True


def test_wait_goes_on_until_both_programmes_of_one_machine_are_over(house):
    both = {**programme("stop", "finish"), **programme("run", "drying", 2, "dryer")}
    house.states[WASHER] = [{"main": both}, {"main": both}, {"main": {**both, **programme("stop", "finished", 0, "dryer")}}]
    assert co("wait", "washer")["over"] is True
    assert len(house.slept) == 2


def test_wait_does_not_sit_beside_a_machine_that_is_not_running(house):
    assert "not running: stop (none). Next: start it" in co("wait", "washer")
    assert "no programme" in co("wait", "bedroom-ac")


def test_wait_survives_a_lost_answer_and_stops_at_a_refusal(house):
    running = {"main": programme("run", "wash", 3)}
    house.states[WASHER] = [running, REFUSED.format(503), "getaddrinfo ENOTFOUND", {"main": programme("stop", "finish")}]
    assert co("wait", "washer")["over"] is True
    house.states[WASHER] = [running, REFUSED.format(403), running]
    assert "403" in co("wait", "washer")


def test_wait_gives_up_after_the_time_it_was_given(house, monkeypatch):
    clock = iter(range(0, 100_000, 120))
    monkeypatch.setattr(smartthings.time, "monotonic", lambda: next(clock))
    house.states[WASHER] = [{"main": programme("run", "wash", 90)}]
    assert "still runs after 10 minutes, about 90 left" in co("wait", "washer", "--minutes", "10")


def test_set_previews_without_yes(house):
    shown = co("set", "bedroom-ac", "--temperature", "24")
    assert shown["body"] == {"from": "26 C", "to": "24 C"}
    assert house.sent == []


def test_set_with_yes_asks_the_device_whether_it_changed(house):
    assert co("set", "bedroom-ac", "--temperature", "24", "--yes")["confirmed"] is True
    assert house.sent == [[AC, "main:thermostatCoolingSetpoint:setCoolingSetpoint(24)"]]


def test_a_command_the_device_ignored_is_not_reported_as_done(house):
    house.obeys = False
    done = co("set", "bedroom-ac", "--temperature", "24", "--yes")
    assert done["confirmed"] is False and done["temperature"] == "26 C"


def test_a_refusal_after_the_command_went_out_is_not_called_a_failed_command(house):
    house.states[AC] = [house.states[AC][0], REFUSED.format(403)]
    done = co("set", "bedroom-ac", "--temperature", "24", "--yes")
    assert done["confirmed"] is False and done["temperature"] is None


def test_a_temperature_outside_the_device_range_is_refused_before_anything_is_sent(house):
    for wrong in ("75", "nan", "15.5"):
        assert "takes 16 to 30 C" in co("set", "bedroom-ac", "--temperature", wrong, "--yes")
    assert house.sent == []


def test_a_fridge_asks_which_part(house):
    assert "cooler, freezer" in co("set", "fridge", "--temperature", "4", "--yes")
    assert co("set", "fridge", "--part", "freezer", "--temperature", "-20", "--yes")["temperature"] == "-20 C"


def test_a_device_without_a_target_temperature_says_so(house):
    assert "washer has no target temperature" in co("set", "washer", "--temperature", "20")


def test_a_missing_command_line_names_how_to_install_it(monkeypatch):
    monkeypatch.setattr(smartthings.shutil, "which", lambda name: None)
    assert "npm install -g @smartthings/cli" in co("devices")


@pytest.mark.parametrize("stderr, expected", [(b"- Logging In\n", "not signed in"), ("- Logging In\n", "not signed in"),
                                              (None, "No answer from SmartThings")])
def test_a_sign_in_nobody_finishes_is_told_from_silence(house, monkeypatch, stderr, expected):
    def late(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"], stderr=stderr)

    monkeypatch.setattr(smartthings.subprocess, "run", late)
    assert expected in co("devices")


def test_a_refusal_is_one_line_and_names_the_plan(house, monkeypatch):
    answers_with(monkeypatch, 1, err=REFUSED.format(403))
    said = co("devices")
    assert said.startswith("SmartThings refused: 403 Nothing for you here.") and "paid plan" in said and "\n" not in said


@pytest.mark.parametrize("answer", ["<html>", "[1, {}]", "{}", "null"])
def test_a_strange_answer_ends_in_a_next_step(house, monkeypatch, answer):
    answers_with(monkeypatch, 0, out=answer)
    assert "Next: " in co("status", "washer")


@pytest.mark.parametrize("answer", [[], {"main": []}, {"main": {"washerOperatingState": "x"}}])
def test_a_strange_state_is_no_running_programme(house, answer):
    house.states[WASHER] = [answer]
    assert "Next: " in co("wait", "washer")

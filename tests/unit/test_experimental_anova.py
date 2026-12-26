"""`co anova` (#4356), offline. The service in memory follows Anova's pages and its published example program."""

import json
from types import SimpleNamespace

import pytest
import websockets.sync.client
from typer.testing import CliRunner
from websockets.exceptions import ConnectionClosedError

from connectonion import environment
from connectonion.cli.commands.experiments import anova, api
from connectonion.cli.main import app

runner = CliRunner()
POT = {"cookerId": "pot-1", "name": "Pot", "type": "a6"}
NEW = {"cookerId": "oven-2", "name": "Oven", "type": "oven_v2"}
OLD = {"cookerId": "oven-1", "name": "Old oven", "type": "oven_v1"}


@pytest.fixture
def kitchen(monkeypatch):
    """Anova's side: what is paired, what it answers, and what it was sent."""
    kitchen = SimpleNamespace(settings={"ANOVA_TOKEN": "anova-fake-secret"}, cookers=[POT], ovens=[], sent=[], urls=[],
                              answer={"status": "ok"}, breaks=None, heating=False, waiting=[])

    def state(one):
        kind = "APO" if "oven" in one["cookerId"] else "APC"
        return {"command": f"EVENT_{kind}_STATE", "payload": {"cookerId": one["cookerId"], "heating": kitchen.heating}}

    class Socket:
        def __init__(self):
            kitchen.waiting = [{"command": "EVENT_APC_WIFI_LIST", "payload": kitchen.cookers},
                               {"command": "EVENT_APO_WIFI_LIST", "payload": kitchen.ovens},
                               *map(state, kitchen.cookers + kitchen.ovens)]

        def recv(self, timeout):
            if kitchen.breaks == "at once" or kitchen.breaks == "after sending" and kitchen.sent:
                raise ConnectionClosedError(None, None)
            if not kitchen.waiting:
                raise TimeoutError
            return json.dumps(kitchen.waiting.pop(0))

        def send(self, text):
            message = json.loads(text)
            kitchen.sent.append(message)
            if kitchen.answer:
                kitchen.waiting.append({"command": "RESPONSE", "requestId": message["requestId"], "payload": kitchen.answer})
                kitchen.heating = "START" in message["command"]
                kitchen.waiting += map(state, kitchen.cookers + kitchen.ovens)

        def close(self):
            pass

    def connect(url, **kwargs):
        kitchen.urls.append(url)
        if kitchen.breaks == "no internet":
            raise OSError("anova-fake-secret")
        return Socket()

    monkeypatch.setattr(websockets.sync.client, "connect", connect)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: kitchen.settings.get(name))
    return kitchen


def run(*args):
    result = runner.invoke(app, ["anova", *args])
    assert result.exit_code == 0, result.exception
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["anova", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def test_devices_come_from_both_lists(kitchen):
    kitchen.ovens = [NEW]
    assert [(one["name"], one["kind"]) for one in run("devices")] == [("Pot", "cooker"), ("Oven", "oven")]
    assert kitchen.urls == ["wss://devices.anovaculinary.io?token=anova-fake-secret&supportedAccessories=APC,APO"]


def test_status_passes_on_what_the_appliance_said_and_when_it_came(kitchen):
    answer = run("status")
    assert answer["told"] == {"cookerId": "pot-1", "heating": False} and answer["received_at"]


def test_set_without_yes_heats_nothing_and_says_that_the_heat_stays_on(kitchen):
    preview = run("set", "--temp", "57C", "--time", "2h")
    assert kitchen.sent == []
    assert "The timer only rings" in preview["note"] and "co anova stop" in preview["note"]
    assert preview["body"]["heat"] == "stays on until it is stopped"
    assert preview["body"]["now"]["told"]["heating"] is False


def test_set_sends_a_cooker_what_anova_documents(kitchen):
    run("set", "--temp", "135F", "--time", "1h30m", "--yes")
    assert kitchen.sent[0]["command"] == "CMD_APC_START"
    assert kitchen.sent[0]["payload"] == {"cookerId": "pot-1", "type": "a6", "targetTemperature": 57.22, "unit": "C",
                                          "timer": 5400}


def test_the_state_after_a_command_is_never_one_from_before_it(kitchen):
    kitchen.ovens = [NEW]  # its first state still waits in the connection when the command goes out
    assert run("set", "Oven", "--mode", "roast", "--temp", "200C", "--time", "45m", "--yes")["state"]["told"]["heating"] is True
    assert run("stop", "oven")["state"]["told"]["heating"] is False


def test_the_second_oven_gets_its_own_arrangement(kitchen):
    kitchen.ovens = [NEW]
    run("set", "Oven", "--mode", "roast", "--temp", "200C", "--time", "45m", "--yes")
    cook = kitchen.sent[0]["payload"]["payload"]
    assert (cook["type"], cook["cookerId"]) == ("oven_v2", "oven-2")
    assert cook["stages"][0]["do"]["temperatureBulbs"] == {"mode": "dry", "dry": {"setpoint": {"celsius": 200.0}}}
    assert cook["stages"][0]["do"]["timer"] == {"initial": 2700, "startType": "when-preheated"}


def test_the_first_oven_gets_fahrenheit_too_and_a_vent(kitchen):
    kitchen.ovens = [OLD]
    run("set", "Old oven", "--mode", "sous-vide", "--temp", "60C", "--time", "1h", "--yes")
    stage = kitchen.sent[0]["payload"]["payload"]["stages"][0]
    assert stage["temperatureBulbs"]["wet"]["setpoint"] == {"celsius": 60.0, "fahrenheit": 140.0}
    assert stage["steamGenerators"]["relativeHumidity"] == {"setpoint": 100} and stage["vent"] == {"open": False}


@pytest.mark.parametrize("device", [NEW, OLD])
@pytest.mark.parametrize("mode", ["roast", "sous-vide"])
def test_the_three_heating_elements_are_never_all_on_or_all_off(device, mode):
    stage = anova._oven_stage(device, mode, 60, 60)
    elements = (stage.get("do") or stage)["heatingElements"]
    assert {one["on"] for one in elements.values()} == {True, False}


@pytest.mark.parametrize("args, words", [
    (["--temp", "57", "--time", "2h"], "with its unit"),
    (["--temp", "57F", "--time", "2h"], "outside 25C to 95C"),
    (["--temp", "96C", "--time", "2h"], "outside 25C to 95C"),
    (["--temp", "57C", "--time", "2"], "not a time"),
    (["--temp", "57C", "--time", "0m"], "not a time"),
    (["--temp", "57C", "--time", "2h", "--mode", "roast"], "leave --mode out"),
])
def test_an_unclear_or_impossible_cook_is_refused(kitchen, args, words):
    assert words in failure("set", *args, "--yes")
    assert kitchen.sent == []


def test_an_oven_must_be_told_how_and_has_its_own_limits(kitchen):
    kitchen.cookers, kitchen.ovens = [], [NEW]
    assert "--mode sous-vide" in failure("set", "--temp", "57C", "--time", "2h")
    assert "25C to 100C" in failure("set", "--mode", "sous-vide", "--temp", "120C", "--time", "2h")
    assert "25C to 250C" in failure("set", "--mode", "roast", "--temp", "260C", "--time", "2h")


def test_stop_needs_no_yes(kitchen):
    kitchen.heating = True
    assert run("stop")["accepted"] is True
    assert kitchen.sent[0]["command"] == "CMD_APC_STOP"


def test_several_appliances_need_a_name(kitchen):
    kitchen.ovens = [NEW]
    assert "Pot (pot-1), Oven (oven-2)" in failure("stop")
    assert "No single appliance is called Grill" in failure("stop", "Grill")
    assert kitchen.sent == []


def test_a_refusal_is_no_success(kitchen):
    kitchen.answer = {"status": "error", "error": {"message": "device is offline"}}
    assert "device is offline" in failure("set", "--temp", "57C", "--time", "2h", "--yes")


def test_no_answer_says_that_it_may_heat_all_the_same(kitchen):
    kitchen.answer = None
    assert "may still do it" in failure("set", "--temp", "57C", "--time", "2h", "--yes")


def test_a_break_before_and_after_the_command_are_told_apart(kitchen):
    kitchen.breaks = "after sending"
    assert "may have heard this command" in failure("set", "--temp", "57C", "--time", "2h", "--yes")
    kitchen.breaks = "at once"
    assert "before anything was sent" in failure("stop")
    kitchen.breaks = "no internet"
    assert "its own button stops it" in failure("stop")


def test_an_account_without_an_appliance_is_said_plainly(kitchen):
    kitchen.cookers = []
    assert "knows no appliance" in failure("devices")


def test_something_that_is_no_anova_token_never_leaves(kitchen):
    kitchen.settings["ANOVA_TOKEN"] = "fake-secret"
    assert "starts with anova-" in failure("devices")
    assert kitchen.urls == []

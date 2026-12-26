"""`co vacuum` (#4355), offline. The answers follow Ecovacs's published reference and a Home Assistant 2026.2.3 demo home."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, vacuum
from connectonion.cli.main import app

runner = CliRunner()
FLAT = {"cleanSt": "h", "chargeSt": "sc", "stationSt": "i"}
FULL = 4 | 8 | 16 | 8192


@pytest.fixture
def home(monkeypatch):
    """Two services in memory. `robots` are Ecovacs's by nickname, `entities` are Home Assistant's by ID."""
    home = SimpleNamespace(settings={"ECOVACS_AK": "fake-secret"}, robots={"Bob": dict(FLAT)}, entities={}, orders=[],
                           fail=None, reports=True)

    def ecovacs(method, url, kwargs):
        if url.endswith("/deviceList"):
            return {"code": 0, "data": [{"nick": nick, "deviceName": f"DEEBOT {nick}", "status": 1} for nick in home.robots]}
        order, robot = kwargs["json"]["ctl"], home.robots[kwargs["json"]["nickName"]]
        if order["cmd"] == "GetWorkState":
            return {"code": 0, "data": {"ctl": {"data": {"ret": "ok", **robot}}}}
        home.orders.append((kwargs["json"]["nickName"], order["cmd"], order["data"]["act"]))
        if home.fail:
            return home.fail
        if home.reports:
            robot.update({"s": {"cleanSt": "s"}, "r": {"cleanSt": "s"}, "p": {"cleanSt": "p"}, "h": {"cleanSt": "h"},
                          "go": {"cleanSt": "h", "chargeSt": "g"}, "stopGo": {"chargeSt": "gp"}}[order["data"]["act"]])
        return {"code": 0, "data": []}

    def hass(method, url, kwargs):
        path = url.split("/api/")[1]
        if path.startswith("services/"):
            home.orders.append((kwargs["json"]["entity_id"], path))
            home.entities[kwargs["json"]["entity_id"]]["state"] = "cleaning"
            return []
        shown = [{"entity_id": name, "state": one["state"], "attributes": {"supported_features": one["features"]}}
                 for name, one in home.entities.items()] + [{"entity_id": "light.study", "state": "on", "attributes": {}}]
        return shown if path == "states" else next(one for one in shown if path.endswith(one["entity_id"]))

    def respond(method, url, **kwargs):
        answer = (hass if "/api/" in url else ecovacs)(method, url, kwargs)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(vacuum.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: home.settings.get(name))
    return home


def with_hass(home, **entities):
    home.settings.update(HASS_URL="http://homeassistant.local:8123", HASS_TOKEN="fake-secret")
    home.entities.update({f"vacuum.{name}": dict(zip(("state", "features"), one)) for name, one in entities.items()})


def run(*args):
    result = runner.invoke(app, ["vacuum", *args])
    assert result.exit_code == 0, result.exception
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["vacuum", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def test_list_names_robots_of_both_services_and_nothing_else(home):
    with_hass(home, hall=("docked", FULL))
    assert [(one["robot"], one["through"]) for one in run("list")] == [("Bob", "ecovacs"), ("vacuum.hall", "hass")]


def test_start_without_yes_moves_nothing_and_says_that_it_goes_on_alone(home):
    preview = run("start")
    assert home.orders == []
    assert "when this computer is off" in preview["note"] and "co vacuum stop" in preview["note"]


def test_start_is_confirmed_by_the_robot_itself(home):
    assert run("start", "--yes") == {"robot": "Bob", "state": "cleaning", "changed": True}
    assert home.orders == [("Bob", "Clean", "s")]


def test_start_after_a_pause_goes_on_with_the_same_run(home):
    home.robots["Bob"]["cleanSt"] = "p"
    run("start", "--yes")
    assert home.orders == [("Bob", "Clean", "r")]


@pytest.mark.parametrize("action, order", [("pause", "p"), ("stop", "h")])
def test_pause_and_stop_act_at_once(home, action, order):
    home.robots["Bob"]["cleanSt"] = "s"
    assert run(action)["changed"] is True
    assert home.orders == [("Bob", "Clean", order)]


def test_stop_halts_a_robot_that_drives_back_to_its_dock(home):
    home.robots["Bob"]["chargeSt"] = "g"
    assert run("stop")["state"] == "idle"
    assert home.orders == [("Bob", "Charge", "stopGo")]


def test_a_robot_that_is_already_so_gets_no_order(home):
    assert run("dock", "--yes") == {"robot": "Bob", "state": "docked", "changed": False}
    assert run("pause")["changed"] is False
    assert home.orders == []


def test_an_order_the_robot_never_reports_is_not_called_done(home):
    home.reports = False
    answer = run("start", "--yes")
    assert answer["changed"] is None and "Look again" in answer["note"]


def test_a_name_inside_another_name_sends_nothing(home):
    home.robots["Bob upstairs"] = dict(FLAT)
    assert "could also move Bob upstairs" in failure("start", "bob", "--yes")
    run("start", "Bob upstairs", "--yes")
    assert home.orders == [("Bob upstairs", "Clean", "s")]


def test_several_robots_need_a_name(home):
    home.robots["Eve"] = dict(FLAT)
    assert "name one of these: Bob, Eve" in failure("start", "--yes")
    assert "No single robot is called Tom" in failure("stop", "Tom")
    assert home.orders == []


@pytest.mark.parametrize("errno, words", [(10000, "battery is low"), (10004, "offline"), (5009, "does not know the command")])
def test_what_the_robot_refuses_is_said_in_words(home, errno, words):
    home.fail = {"code": 0, "data": {"ctl": {"data": {"ret": "fail", "errno": errno}}}}
    assert words in failure("start", "--yes")


def test_a_refused_key_names_both_portals(home, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, json={"code": 3000, "msg": "token invalid"}))
    assert "open.ecovacs.com or open.ecovacs.cn" in failure("list")


def test_a_timeout_says_that_the_robot_may_still_start(home):
    home.fail = httpx.ReadTimeout("slow")
    assert "may still start" in failure("start", "--yes")


@pytest.mark.parametrize("told, state", [
    ({"paused": 1, "robotState": {"state": "cleaning"}, "stationState": {"state": "idle"}}, "paused"),
    ({"paused": 0, "robotState": {"state": "cleaning"}, "stationState": {"state": "idle"}}, "cleaning"),
    ({"paused": 0, "robotState": {"state": "idle"}, "stationState": {"state": "goCharging"}}, "returning"),
    ({"cleanSt": "h", "chargeSt": "charging"}, "docked"),
    ({"cleanSt": "findpet", "chargeSt": "i"}, "findpet"),
])
def test_both_ways_a_robot_reports_its_state_are_read(home, told, state):
    home.robots["Bob"] = told
    assert run("status")["state"] == state


def test_a_robot_in_home_assistant_is_started_there(home):
    home.settings.pop("ECOVACS_AK")
    with_hass(home, hall=("docked", FULL))
    assert run("start", "--yes")["state"] == "cleaning"
    assert home.orders == [("vacuum.hall", "services/vacuum/start")]


def test_home_assistant_is_not_asked_for_what_the_robot_cannot_do_or_hear(home):
    home.settings.pop("ECOVACS_AK")
    with_hass(home, old=("docked", 3), gone=("unavailable", FULL))
    assert "has no start" in failure("start", "vacuum.old", "--yes")
    assert "not connected" in failure("start", "vacuum.gone", "--yes")
    assert home.orders == []


def test_one_service_being_down_does_not_block_a_stop_in_the_other(home, monkeypatch):
    home.robots["Bob"]["cleanSt"] = "s"
    home.settings.update(HASS_URL="http://homeassistant.local:8123", HASS_TOKEN="fake-secret")
    answered = httpx.request

    def respond(method, url, **kwargs):
        if "/api/" in url:
            raise httpx.ConnectError("off")
        return answered(method, url, **kwargs)

    monkeypatch.setattr(httpx, "request", respond)
    result = runner.invoke(app, ["vacuum", "stop"])
    assert json.loads(result.stdout)["changed"] is True
    assert "Home Assistant is not answering" in result.stderr


def test_nothing_set_up_says_what_to_set(home):
    home.settings.clear()
    assert "co env set ECOVACS_AK" in failure("list")

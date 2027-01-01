"""`co light` (#4298), offline: a pretend home with lamps, and a pretend agent whose sessions a test can change."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import address, environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.commands.experiments import light as command
from connectonion.cli.main import app

runner = CliRunner()
WARM = {"state": "on", "attributes": {"supported_color_modes": ["color_temp", "hs"], "color_mode": "color_temp",
                                      "brightness": 180, "color_temp_kelvin": 2631}}
WORKING, WAITING, DONE = ({"status": "running", "waiting": False}, {"status": "running", "waiting": True},
                          {"status": "connected", "waiting": False})


class Lost:
    """The agent or the home does not answer."""


@pytest.fixture
def desk(monkeypatch):
    """What the agent says at each look, and the lamps. The command is stopped with Ctrl-C after the last look."""
    keys = address.generate()
    desk = SimpleNamespace(keys=keys, looks=[], home=[], lamps={"light.desk": WARM}, sent=[], admin=True, look=0,
                           settings={"HASS_URL": "http://homeassistant.local:8123", "HASS_TOKEN": "fake-secret"})

    def agent(path, kwargs):
        if path == "/info":
            return httpx.Response(200, json={"address": keys["address"]})
        assert kwargs["params"] == {"live": 1} and kwargs["headers"]["x-co-signature"]
        now = desk.looks[desk.look] if desk.look < len(desk.looks) else []
        if now is Lost:
            raise httpx.ConnectError("gone")
        return httpx.Response(200, json={"admin": desk.admin, "sessions": now})

    def home(method, path, body):
        if desk.look < len(desk.home) and desk.home[desk.look] is Lost:
            raise httpx.ConnectError("gone")
        if method == "GET":
            lamp = desk.lamps.get(path.removeprefix("states/"))
            return httpx.Response(200, json=lamp) if lamp else httpx.Response(404, json={"message": "Entity not found."})
        desk.sent.append((path.removeprefix("services/"), body))
        return httpx.Response(200, json=[])

    def respond(method, url, **kwargs):
        if url.startswith(desk.settings["HASS_URL"]):
            return home(method, url.split("/api/")[1], kwargs.get("json"))
        assert url.startswith("http://localhost:8000")
        return agent(url.removeprefix("http://localhost:8000"), kwargs)

    def tick(seconds):
        desk.look += 1
        if desk.look >= len(desk.looks):
            desk.look = len(desk.looks) - 1
            raise KeyboardInterrupt

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(address, "load", lambda folder: desk.keys)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: desk.settings.get(name))
    monkeypatch.setattr(command.time, "sleep", tick)
    monkeypatch.setattr(command.signal, "signal", lambda *args: None)
    return desk


def follow(*args):
    result = runner.invoke(app, ["light", "follow", "light.desk", *args])
    assert result.exception is None, result.exception
    return [json.loads(line)["shows"] for line in result.stdout.splitlines() if line.startswith("{")], result.stderr


def failure(*args):
    error = runner.invoke(app, ["light", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def test_the_lamp_goes_through_a_turn_and_back_to_how_it_was(desk):
    desk.looks = [[], [WORKING], [WORKING], [WAITING], [WORKING], [DONE]]
    assert follow()[0] == ["working", "waiting", "working", "done", "what it showed before"]
    assert [body["rgb_color"] for service, body in desk.sent[:-1]] == [[0, 0, 255], [255, 0, 0], [0, 0, 255], [0, 255, 0]]
    service, body = desk.sent[-1]
    assert service == "scene/apply"
    assert body["entities"]["light.desk"] == {"state": "on", **WARM["attributes"]}


def test_waiting_beats_working_and_working_beats_done(desk):
    desk.looks = [[DONE, WORKING, WAITING], [DONE, WORKING], [DONE]]
    assert follow()[0][:3] == ["waiting", "working", "done"]


def test_the_lamp_is_left_alone_while_no_session_is_open(desk):
    desk.looks = [[], []]
    assert follow()[0] == [] and desk.sent == []


def test_the_lamp_goes_back_when_the_last_session_closes_and_is_read_again_for_the_next(desk):
    desk.looks = [[DONE], [], [WORKING]]
    assert follow()[0] == ["done", "what it showed before", "working", "what it showed before"]


def test_colors_and_brightness_can_be_chosen(desk):
    desk.looks = [[WAITING], [WORKING]]
    follow("--waiting", "yellow:100", "--working", "#102030:5")
    assert desk.sent[0][1] == {"entity_id": "light.desk", "rgb_color": [255, 200, 0], "brightness_pct": 100}
    assert desk.sent[1][1] == {"entity_id": "light.desk", "rgb_color": [16, 32, 48], "brightness_pct": 5}


def test_a_home_that_stops_answering_is_named_once_and_the_lamp_catches_up(desk):
    desk.looks = [[WORKING], [WAITING], [WAITING], [WAITING]]
    desk.home = [None, Lost, Lost, None]
    shown, said = follow()
    assert shown == ["working", "waiting", "what it showed before"]
    assert said.count("Home Assistant is not answering") == 1 and "The agent goes on" in said


def test_an_agent_that_stops_answering_gives_the_lamp_back(desk):
    desk.looks = [[WORKING], Lost, Lost]
    shown, said = follow()
    assert shown == ["working", "what it showed before"]
    assert said.count("does not answer") == 1


def test_a_computer_that_is_not_the_agents_owner_is_told_so(desk):
    desk.admin = False
    assert "not an admin" in failure("follow", "light.desk")
    assert desk.sent == []


def test_no_agent_running_is_said_before_the_lamp_changes(desk, monkeypatch):
    known = httpx.request

    def respond(method, url, **kwargs):
        if url.endswith("/info"):
            raise httpx.ConnectError("nothing there")
        return known(method, url, **kwargs)

    monkeypatch.setattr(httpx, "request", respond)
    assert "co ai" in failure("follow", "light.desk")
    assert desk.sent == []


def test_set_and_off_change_the_lamp_at_once(desk):
    runner.invoke(app, ["light", "set", "light.desk", "Red:40"])
    runner.invoke(app, ["light", "off", "light.desk"])
    assert desk.sent == [("light/turn_on", {"entity_id": "light.desk", "rgb_color": [255, 0, 0], "brightness_pct": 40}),
                         ("light/turn_off", {"entity_id": "light.desk"})]


@pytest.mark.parametrize("color", ["rouge", "#12345", "red:0", "red:101", "red 40", "255,0,0", ""])
def test_a_color_that_home_assistant_would_turn_into_white_is_refused(desk, color):
    assert "is not a color" in failure("set", "light.desk", color)
    assert desk.sent == []


def test_only_a_lamp_that_is_there_and_shows_colors_is_used(desk):
    desk.lamps["light.hall"] = {"state": "on", "attributes": {"supported_color_modes": ["brightness"]}}
    desk.lamps["light.attic"] = {"state": "unavailable", "attributes": {}}
    assert "not a lamp" in failure("set", "lock.front_door", "red")
    assert "no device light.nope" in failure("set", "light.nope", "red")
    assert "white only" in failure("set", "light.hall", "red")
    assert "has power" in failure("follow", "light.attic")
    assert runner.invoke(app, ["light", "off", "light.hall"]).exit_code == 0

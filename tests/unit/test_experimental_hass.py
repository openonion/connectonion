"""`co hass` (#4197), offline: what each command asks Home Assistant, and what it says when that fails.

The answers copy the shapes a Home Assistant 2026.12.3 demo home returned.
"""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
HOME = "http://homeassistant.local:8123"
LIGHT = {"entity_id": "light.study", "state": "on", "attributes": {"friendly_name": "Study", "brightness": 180}}
CLIMATE = {"entity_id": "climate.bedroom", "state": "cool", "attributes": {"temperature": 23}}


@pytest.fixture
def home(monkeypatch):
    """A home whose answers a test can replace: (method, path) -> response or exception."""
    home = SimpleNamespace(
        settings={"HASS_URL": HOME, "HASS_TOKEN": "fake-secret"},
        calls=[],
        answers={
            ("GET", "states"): httpx.Response(200, json=[LIGHT, CLIMATE]),
            ("GET", "states/light.study"): httpx.Response(200, json=LIGHT),
            ("POST", "services/light/turn_off"): httpx.Response(200, json=[{**LIGHT, "state": "off"}]),
        },
    )

    def respond(method, url, **kwargs):
        home.calls.append((method, url, kwargs))
        path = url.split("/api/", 1)[1]
        answer = home.answers.get((method, path)) or httpx.Response(404, json={"message": "Entity not found."})
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: home.settings.get(name))
    return home


def failure(*args):
    error = runner.invoke(app, ["hass", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error)
    return str(error)


def test_states_lists_one_kind_without_its_attributes(home):
    result = runner.invoke(app, ["hass", "states", "--domain", "light"])
    assert json.loads(result.stdout) == [{"entity_id": "light.study", "state": "on", "name": "Study"}]
    method, url, sent = home.calls[-1]
    assert (method, url) == ("GET", HOME + "/api/states")
    assert sent["headers"]["Authorization"] == "Bearer fake-secret"
    assert len(json.loads(runner.invoke(app, ["hass", "states"]).stdout)) == 2


def test_state_prints_one_device_with_its_attributes(home):
    assert json.loads(runner.invoke(app, ["hass", "state", "light.study"]).stdout) == LIGHT


def test_a_call_previews_without_reading_credentials(home, monkeypatch):
    monkeypatch.setattr(environment, "setting", lambda name: pytest.fail("A preview must not read credentials"))
    result = runner.invoke(app, ["hass", "call", "light.turn_off", "light.study"])
    assert json.loads(result.stdout)["body"] == {"entity_id": "light.study"}
    assert "real device" in json.loads(result.stdout)["note"]
    lock = runner.invoke(app, ["hass", "call", "lock.unlock", "lock.front_door"])
    assert "lets anyone in" in json.loads(lock.stdout)["note"]
    assert not home.calls


def test_a_confirmed_call_reaches_one_device_and_prints_its_new_state(home):
    result = runner.invoke(app, ["hass", "call", "light.turn_off", "light.study", "--yes"])
    answer = json.loads(result.stdout)
    assert answer["changed"] is True and answer["state"]["state"] == "off"
    method, url, sent = home.calls[-1]
    assert (method, url) == ("POST", HOME + "/api/services/light/turn_off")
    assert sent["json"] == {"entity_id": "light.study"}


def test_a_call_that_changed_nothing_says_so_and_reads_the_state_back(home):
    home.answers["POST", "services/light/turn_off"] = httpx.Response(200, json=[CLIMATE])
    result = runner.invoke(app, ["hass", "call", "light.turn_off", "light.study", "--yes"])
    assert json.loads(result.stdout) == {"changed": False, "state": LIGHT}
    assert "co hass state light.study" in result.stderr


def test_service_fields_come_from_a_file_and_cannot_add_devices(home):
    home.answers["POST", "services/light/turn_on"] = httpx.Response(200, json=[LIGHT])
    args = ["hass", "call", "light.turn_on", "light.study", "--input-file", "-", "--yes"]
    assert runner.invoke(app, args, input='{"brightness_pct": 40}').exit_code == 0
    assert home.calls[-1][2]["json"] == {"brightness_pct": 40, "entity_id": "light.study"}
    home.calls.clear()
    for extra in ('{"area_id": "kitchen"}', '{"entity_id": "all"}', '["light.study"]'):
        assert isinstance(runner.invoke(app, args, input=extra).exception, api.ExperimentError), extra
    for target in ("all", "light.study,light.hall", "../config"):
        assert "is not a device ID" in failure("call", "light.turn_on", target, "--yes")
    assert not home.calls


def test_an_unknown_device_is_caught_before_the_call(home):
    # Home Assistant answers 200 and an empty list when the device does not exist.
    assert "co hass states --domain light" in failure("call", "light.turn_off", "light.gone", "--yes")
    assert "co hass states --domain light" in failure("state", "light.gone")
    assert all(method == "GET" for method, _, _ in home.calls)


def test_a_refused_service_points_at_the_list_of_services(home):
    home.answers["POST", "services/light/turn_off"] = httpx.Response(400, json={"message": "bad brightness"})
    said = failure("call", "light.turn_off", "light.study", "--yes")
    assert "Developer tools" in said and "bad brightness" in said


def test_a_call_that_times_out_says_it_may_have_worked(home):
    home.answers["POST", "services/light/turn_off"] = httpx.ReadTimeout("slow")
    said = failure("call", "light.turn_off", "light.study", "--yes")
    assert "may still have worked" in said and "co hass state light.study" in said
    assert len([call for call in home.calls if call[0] == "POST"]) == 1


@pytest.mark.parametrize("answer,next_step", [
    (httpx.Response(401, text="401: Unauthorized"), "co env set HASS_TOKEN"),
    (httpx.ConnectError("refused"), "co env set HASS_URL"),
    (httpx.Response(200, text="<html>a router</html>"), "not as Home Assistant"),
    (httpx.Response(302, headers={"location": "/login"}), "not as Home Assistant"),
    (httpx.Response(404, json={"message": "no such page"}), "not as Home Assistant"),
])
def test_a_wrong_address_or_token_says_what_to_set(home, answer, next_step):
    home.answers["GET", "states"] = answer
    assert next_step in failure("states")


@pytest.mark.parametrize("address", [
    "http://homeassistant.local:8123", "http://192.168.1.20:8123/", "http://127.0.0.1:8123", "http://pi:8123",
    "http://[fd00::1]:8123", "http://100.101.102.103:8123", "https://home.example.com",
])
def test_a_home_address_or_https_is_accepted(home, address):
    home.settings["HASS_URL"] = address
    assert runner.invoke(app, ["hass", "states"]).exit_code == 0
    assert home.calls[-1][1] == address.rstrip("/") + "/api/states"


@pytest.mark.parametrize("address", [
    "http://home.example.com", "http://8.8.8.8:8123", "homeassistant.local:8123", "ftp://pi", "http://me:pw@pi:8123",
    "http://pi:8123/?token=1",
])
def test_the_token_never_goes_to_a_public_address_over_plain_http(home, address):
    home.settings["HASS_URL"] = address
    assert "Next: co env set HASS_URL" in failure("states")
    assert not home.calls


def test_help_warns_about_locks():
    page = runner.invoke(app, ["hass", "--help"], env={"COLUMNS": "400"}).output
    assert "Locks, alarms and garage doors" in page

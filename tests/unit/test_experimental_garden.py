"""`co garden` (#4393), offline: an invented garden behind Rachio's documented paths and answers."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, garden
from connectonion.cli.main import app

runner = CliRunner()
HOUR = 3600


def zone(identifier, number, name, **more):
    return {"id": identifier, "zoneNumber": number, "name": name, "enabled": True, **more}


@pytest.fixture
def home(monkeypatch):
    """One controller with three zones. home.running is what each reports; home.sent holds every change, in order."""
    device = {"id": "d1", "name": "Home", "status": "ONLINE", "on": True, "timeZone": "Australia/Sydney", "zones": [
        zone("z2", 2, "Roses"), zone("z1", 1, "Front lawn", lastWateredDate=1798200000000),
        zone("z3", 3, "Unused", enabled=False)]}
    home = SimpleNamespace(devices=[device], running={}, sent=[], broken={}, deaf=False, settings={"RACHIO_API_KEY": "key-1234"})

    def change(path, body):
        home.sent.append((path, body))
        if home.deaf:
            return
        if path == "zone/start":
            home.running["d1"] = {"zoneId": body["id"], "duration": body["duration"]}
        elif path == "device/stop_water":
            home.running.pop(body["id"], None)
        else:
            next(one for one in home.devices if one["id"] == body["id"])["rainDelayExpirationDate"] = (
                time.time() + body["duration"]) * 1000

    def respond(method, url, headers=None, json=None, **_):
        path = url.removeprefix(garden.RACHIO + "/")
        failure = home.broken.get((json or {}).get("id")) or home.broken.get(path)
        if isinstance(failure, Exception):
            raise failure
        if failure:
            return httpx.Response(failure, json={"error": "Missing data", "code": 301})
        assert headers["Authorization"] == "Bearer key-1234"
        if method == "PUT":
            change(path, json)
            return httpx.Response(204)
        identifier = path.split("/")[1]
        return httpx.Response(200, json={"id": "me"} if path == "person/info" else {"devices": home.devices}
                              if path == "person/me" else home.running.get(identifier, {}))

    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(garden.time, "monotonic", lambda: clock.now)
    monkeypatch.setattr(garden.time, "sleep", lambda seconds: setattr(clock, "now", clock.now + seconds))
    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: home.settings.get(name))
    return home


def second(home, status="ONLINE"):
    home.devices.append({"id": "d2", "name": "Farm", "status": status, "on": True, "timeZone": "Australia/Perth",
                         "zones": [zone("z9", 1, "Orchard")]})


def run(*args):
    result = runner.invoke(app, ["garden", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["garden", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_zones_in_use_are_listed_by_number_with_the_gardens_own_time(home):
    assert run("zones") == [
        {"zone": "Front lawn", "number": 1, "controller": "Home", "last_watered": "2026-12-25T23:00+11:00"},
        {"zone": "Roses", "number": 2, "controller": "Home", "last_watered": None}]


def test_a_preview_names_the_zone_and_when_it_ends_and_opens_nothing(home):
    preview = run("water", "front lawn", "--minutes", "10")
    assert preview["body"] == {"id": "z1", "duration": 600} and preview["target"] == {"controller": "Home"}
    assert "until about" in preview["note"] and "co garden stop" in preview["note"] and not home.sent


def test_water_starts_the_zone_with_its_end_and_reports_it_running(home):
    assert run("water", "2", "--minutes", "5", "--yes")["watering"] == "Roses"
    assert home.sent == [("zone/start", {"id": "z2", "duration": 300})]


def test_water_that_never_shows_up_is_not_called_watering(home):
    home.deaf = True
    assert "Front lawn is not running yet" in failure("water", "1", "--minutes", "5", "--yes")


@pytest.mark.parametrize("minutes", ["0", "61", "-5"])
def test_an_impossible_length_is_refused_before_anything_is_asked(home, minutes):
    assert runner.invoke(app, ["garden", "water", "1", "--minutes", minutes, "--yes"]).exit_code == 2 and not home.sent


def test_a_running_controller_is_left_alone(home):
    home.running["d1"] = {"zoneId": "z1"}
    assert "Home is watering already" in failure("water", "Roses", "--minutes", "5", "--yes") and not home.sent


@pytest.mark.parametrize("wanted, said", [("Pond", "No active zone is Pond"), ("Unused", "No active zone is Unused"),
                                          ("1", "More than one active zone is 1")])
def test_an_unclear_zone_lists_the_ones_there_are(home, wanted, said):
    second(home)
    message = failure("water", wanted, "--minutes", "5", "--yes")
    assert said in message and "Orchard (number 1, Farm)" in message and not home.sent


def test_an_offline_controller_starts_nothing(home):
    home.devices[0]["status"] = "OFFLINE"
    assert "Home is offline" in failure("water", "1", "--minutes", "5", "--yes") and not home.sent


def test_stop_runs_at_once_and_waits_for_silence(home):
    home.running["d1"] = {"zoneId": "z1"}
    assert run("stop") == {"stopped": ["Home"]} and not home.running
    home.running["d1"], home.deaf = {"zoneId": "z1"}, True
    assert "Home still reports watering" in failure("stop")


def test_an_offline_controller_is_not_called_stopped(home):
    second(home, "OFFLINE")
    result = runner.invoke(app, ["garden", "stop"])
    assert json.loads(result.stdout) == {"stopped": ["Home"]} and "may not have arrived: Farm" in result.stderr


def test_one_controller_that_refuses_does_not_keep_the_next_one_watering(home):
    second(home)
    home.broken["d1"] = 400
    assert "Home did not take the stop" in failure("stop")
    assert home.sent == [("device/stop_water", {"id": "d2"})]


def test_skip_previews_then_holds_every_controller_and_resume_ends_it(home):
    second(home)
    assert run("skip")["target"] == {"controllers": ["Home", "Farm"]} and not home.sent
    assert all(one["skipped_until"] for one in run("skip", "--hours", "24", "--yes"))
    assert home.sent == [("device/rain_delay", {"id": one, "duration": 24 * HOUR}) for one in ("d1", "d2")]
    assert [one["skipped_until"] is None for one in run("resume", "--controller", "home", "--yes")] == [True]
    assert [one["skipped_until"] is None for one in run("status")] == [True, False]


def test_an_old_skip_is_over(home):
    home.devices[0]["rainDelayExpirationDate"] = 1420027691501
    assert run("status")[0]["skipped_until"] is None


@pytest.mark.parametrize("problem, said", [
    (401, "co env set RACHIO_API_KEY <key> --secret"),
    (httpx.ReadTimeout("slow"), "may still have worked"),
    (httpx.ConnectError("no route"), "does not wait for this computer")])
def test_a_refused_key_and_a_lost_connection_say_what_to_do(home, problem, said):
    home.broken["person/info"] = problem
    message = failure("status")
    assert said in message and "key-1234" not in message


def test_no_key_names_the_setting(home):
    home.settings.clear()
    assert "co env set RACHIO_API_KEY" in failure("zones")

"""`co tesla` (#4203), offline: what each command asks Tesla and the car, and what it says when that fails.

tesla-control's own words are copied from what version 0.4.1 printed against a pretend car.
"""

import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.commands.experiments import api, tesla
from connectonion.cli.main import app

runner = CliRunner()
VIN = "5YJ3E1EA7KF000316"
API = "https://fleet-api.prd.na.vn.cloud.tesla.com"
ASLEEP = httpx.Response(408, json={"error": "vehicle unavailable: vehicle is offline or asleep"})


@pytest.fixture
def car(monkeypatch, tmp_path):
    """A car that obeys tesla-control, an account it belongs to, and a sign-in that renews itself."""
    key_file = tmp_path / "key.pem"
    key_file.write_text("fake-key")
    car = SimpleNamespace(
        settings={"TESLA_CLIENT_ID": "app", "TESLA_CLIENT_SECRET": "fake-secret", "TESLA_DOMAIN": "example.com",
                  "TESLA_KEY_FILE": str(key_file), "TESLA_REFRESH_TOKEN": "refresh-1"},
        state="online", calls=[], commands=[], answers={}, says=None, signed_out=False,
        charge={"battery_level": 62, "battery_range": 180.5, "charging_state": "Stopped", "charge_limit_soc": 90},
        climate={"is_climate_on": False, "driver_temp_setting": 20.0, "inside_temp": 11.4, "outside_temp": 6.0},
        body={"locked": False, "df": 0, "pf": 0, "dr": 0, "pr": 1, "ft": 0, "rt": 0},
    )

    def data(age):
        stamp = {"timestamp": (time.time() - age) * 1000}
        return {"charge_state": {**car.charge, **stamp}, "climate_state": {**car.climate, **stamp},
                "vehicle_state": {**car.body, **stamp}}

    def respond(method, url, **kwargs):
        car.calls.append((method, url, kwargs))
        if url.endswith("/token"):
            form = kwargs["data"]
            if car.signed_out:
                return httpx.Response(401, json={"error": "login_required"})
            count = sum(call[1].endswith("/token") for call in car.calls)
            return httpx.Response(200, json={"access_token": f"access-{count}", "expires_in": 28800,
                                             "refresh_token": f"refresh-{count + 1}"})
        path = url.split("/api/1/", 1)[1]
        if path in car.answers:
            answer = car.answers[path]
            return answer.pop(0) if isinstance(answer, list) else answer
        whole = {"vin": VIN, "display_name": "Onion", "state": car.state}
        if path == "vehicles":
            return httpx.Response(200, json={"response": [whole]})
        if path.endswith("/vehicle_data"):
            return httpx.Response(200, json={"response": data(1)}) if car.state == "online" else ASLEEP
        if path.endswith("/vehicle_data_cached"):
            return httpx.Response(200, json={"response": data(7200)})
        return httpx.Response(200, json={"response": whole})

    def tesla_control(command, **kwargs):
        options = dict(zip(command[1:11:2], command[2:11:2]))
        words = command[11:]
        car.commands.append(words)
        assert options["-vin"] == VIN and options["-key-file"] == str(key_file)
        assert Path(options["-token-file"]).read_text().startswith("access-")
        assert not any("access-" in word for word in command), "a token on a command line shows in ps"
        if car.says:
            return subprocess.CompletedProcess(command, 1, "", car.says)
        if words[0] == "climate-set-temp":
            car.climate["driver_temp_setting"] = float(words[1].rstrip("C"))
        elif words[0].startswith("climate-"):
            car.climate["is_climate_on"] = words[0] == "climate-on"
        elif words[0] == "charging-set-limit":
            car.charge["charge_limit_soc"] = int(words[1])
        elif words[0].startswith("charging-"):
            car.charge["charging_state"] = "Charging" if words[0] == "charging-start" else "Stopped"
        elif words[0] == "lock":
            car.body["locked"] = True
        return subprocess.CompletedProcess(command, 0, "", "")

    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(tesla, "time", SimpleNamespace(
        time=time.time, monotonic=lambda: clock.now, sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(tesla.shutil, "which", lambda name: "/usr/local/bin/tesla-control")
    monkeypatch.setattr(tesla.subprocess, "run", tesla_control)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: car.settings.get(name))
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: car.settings.__setitem__(name, value))
    return car


def run(*args):
    return runner.invoke(app, ["tesla", *args])


def answer(*args):
    result = run(*args)
    assert result.exit_code == 0, result.exception
    return json.loads(result.stdout)


def failure(*args):
    error = run(*args).exception
    assert isinstance(error, api.ExperimentError), error
    assert not any(secret in str(error) for secret in ("fake-secret", "access-", "refresh-"))
    return str(error)


def paths(car):
    return [url.split("/api/1/")[1] for _, url, _ in car.calls if "/api/1/" in url]


# -- Reading --------------------------------------------------------------------------

def test_status_of_a_car_that_is_awake(car):
    out = answer("status")
    assert (out["vin"], out["name"], out["state"], out["data"]) == (VIN, "Onion", "online", "live")
    assert out["battery"] | {"seconds_old": 1} == {"percent": 62, "range_km": 290, "charging": "Stopped",
                                                   "limit_percent": 90, "minutes_to_full": None, "seconds_old": 1}
    assert out["doors"]["locked"] is False and out["doors"]["open"] == ["passenger rear door"]


def test_status_of_a_sleeping_car_never_wakes_it_and_says_how_old_the_data_is(car):
    car.state = "asleep"
    result = run("status")
    out = json.loads(result.stdout)
    assert out["data"] == "saved" and 7199 <= out["battery"]["seconds_old"] <= 7202
    assert "co tesla wake --yes" in result.stderr
    assert not any("wake_up" in path or path.endswith("/vehicle_data") for path in paths(car))


def test_a_car_that_falls_asleep_between_two_questions(car):
    car.answers[f"vehicles/{VIN}/vehicle_data"] = ASLEEP
    assert answer("status")["data"] == "saved"


@pytest.mark.parametrize("status", [404, 412])
def test_a_sleeping_car_with_nothing_saved_gives_nulls_not_guesses(car, status):
    car.state = "offline"
    car.answers[f"vehicles/{VIN}/vehicle_data_cached"] = httpx.Response(status, json={"error": "none"})
    out = answer("status")
    assert out["data"] == "none" and out["doors"] == {"locked": None, "open": None, "seconds_old": None}


def test_several_cars_are_named_and_one_is_chosen(car):
    other = "LRW3E7FA1MC000001"
    car.answers["vehicles"] = httpx.Response(200, json={"response": [
        {"vin": VIN, "display_name": "Onion"}, {"vin": other, "display_name": None}]})
    said = failure("status")
    assert f"{VIN} (Onion)" in said and f"{other} (no name)" in said and "co env set TESLA_VIN" in said
    assert answer("status", "--vin", VIN.lower())["vin"] == VIN
    car.settings["TESLA_VIN"] = "../users"
    calls = len(car.calls)
    assert "is not a VIN" in failure("status")
    assert len(car.calls) == calls


# -- Commands -------------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    ("climate", "on", "--temp", "21"), ("climate", "off"), ("charge", "limit", "80"), ("charge", "start"),
    ("charge", "stop"), ("lock",), ("wake",), ("register",),
])
def test_nothing_happens_without_yes(car, args):
    out = answer(*args)
    assert out["preview"] and out["note"] and "--yes" in out["next"]
    assert not car.calls and not car.commands


@pytest.mark.parametrize("args,commands", [
    (("climate", "on", "--temp", "21.5"), [["climate-set-temp", "21.5C"], ["climate-on"]]),
    (("climate", "on"), [["climate-on"]]),
    (("charge", "limit", "80"), [["charging-set-limit", "80"]]),
    (("charge", "start"), [["charging-start"]]),
    (("charge", "stop"), [["charging-stop"]]),
    (("lock",), [["lock"]]),
])
def test_a_command_is_sent_once_and_the_car_is_read_back(car, args, commands):
    out = answer(*args, "--yes")
    assert car.commands == commands and out["confirmed"] is True
    assert paths(car)[-1].endswith("/vehicle_data")


def test_a_command_the_car_does_not_show_is_not_reported_as_done(car):
    car.answers[f"vehicles/{VIN}/vehicle_data"] = httpx.Response(200, json={"response": {"vehicle_state": {"locked": False}}})
    result = run("lock", "--yes")
    assert json.loads(result.stdout)["confirmed"] is False
    assert "does not show it yet" in result.stderr and len(car.commands) == 1


def test_a_command_that_worked_is_not_called_a_failure_when_the_reading_fails(car):
    car.answers[f"vehicles/{VIN}/vehicle_data"] = ASLEEP
    result = run("lock", "--yes")
    assert result.exit_code == 0 and json.loads(result.stdout)["confirmed"] is False
    assert "took the command, but could not be read back" in result.stderr


def test_a_car_that_refuses_because_it_is_already_so_is_confirmed_by_reading_it(car):
    car.says = "Failed to execute command: car could not execute command: already_set"
    assert answer("charge", "limit", "90", "--yes")["confirmed"] is True
    assert "already_set" in failure("charge", "limit", "80", "--yes")


@pytest.mark.parametrize("says,next_step", [
    ("Error: vehicle unavailable: vehicle is offline or asleep", "co tesla wake --yes"),
    ("Error: vehicle rejected request: your public key has not been paired with the vehicle",
     "https://tesla.com/_ak/example.com"),
    ("Error: vehicle does not support protocol -- use REST API", "before 2021"),
    ("Couldn't verify success: context deadline exceeded", "may have worked"),
    ("Failed to execute command: car could not execute command: disconnected", "disconnected"),
    ("Error: Unauthorized", "co tesla status"),
])
def test_what_tesla_control_says_becomes_a_next_step(car, says, next_step):
    car.says = says
    assert next_step in failure("charge", "start", "--yes")
    assert len(car.commands) == 1


def test_a_tesla_control_that_hangs_may_have_worked_and_is_not_run_again(car, monkeypatch):
    runs = []

    def hang(command, **kwargs):
        runs.append(command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])
    monkeypatch.setattr(tesla.subprocess, "run", hang)
    assert "may have worked" in failure("lock", "--yes") and len(runs) == 1


def test_commands_need_teslas_program_and_the_private_key(car, monkeypatch):
    car.settings["TESLA_KEY_FILE"] = "/nowhere/key.pem"
    assert "co env set TESLA_KEY_FILE" in failure("lock", "--yes")
    monkeypatch.setattr(tesla.shutil, "which", lambda name: None)
    monkeypatch.setattr(tesla, "sys", SimpleNamespace(platform="darwin"))
    assert "go install ./cmd/tesla-control" in failure("lock", "--yes")
    monkeypatch.setattr(tesla, "sys", SimpleNamespace(platform="win32"))
    assert "does not run on Windows" in failure("lock", "--yes")


def test_nothing_can_open_or_start_the_car():
    assert {command.name for command in tesla.tesla_app.registered_commands} == {"status", "wake", "lock", "register", "connect"}


# -- Waking ---------------------------------------------------------------------------

def test_wake_waits_until_the_car_answers(car):
    car.state = "asleep"
    one = f"vehicles/{VIN}"
    car.answers[one] = [httpx.Response(200, json={"response": {"state": state}}) for state in ("asleep", "online")]
    assert answer("wake", "--yes") == {"vin": VIN, "state": "online", "seconds": 10}
    assert paths(car).count(one + "/wake_up") == 1


def test_wake_gives_up_after_a_minute(car):
    car.state = "offline"
    assert "no signal" in failure("wake", "--yes")


# -- Sign-in and set-up ---------------------------------------------------------------

def test_each_refresh_token_is_used_once_and_the_next_one_saved(car):
    answer("status")
    assert car.settings["TESLA_REFRESH_TOKEN"] == "refresh-2"
    car.answers[f"vehicles/{VIN}/vehicle_data"] = [
        httpx.Response(401), httpx.Response(200, json={"response": {}})]  # the access token ran out early
    answer("status")
    assert car.settings["TESLA_REFRESH_TOKEN"] == "refresh-3"


def test_a_sign_in_that_ended_says_so_without_trying_twice(car):
    car.signed_out = True
    assert "co tesla connect" in failure("status")
    assert len(car.calls) == 1


def test_connect_prints_a_link_and_then_exchanges_the_address(car):
    link = next(line for line in run("connect").stdout.splitlines() if line.startswith("https://auth.tesla.com/"))
    asked = parse_qs(urlparse(link).query)
    assert asked["redirect_uri"] == ["https://example.com/"] and "offline_access" in asked["scope"][0]
    assert "vehicle_location" not in link and not car.calls
    assert "has no code" in failure("connect", "https://example.com/")
    done = run("connect", "https://example.com/?code=NA_1&state=x")
    assert "https://tesla.com/_ak/example.com" in done.stdout and "fake-secret" not in done.stdout
    assert car.calls[-1][2]["data"]["code"] == "NA_1" and car.calls[-1][2]["data"]["audience"] == API
    assert car.settings["TESLA_REFRESH_TOKEN"] == "refresh-2"


def test_register_uses_the_apps_own_token(car):
    car.answers["partner_accounts"] = httpx.Response(200, json={"response": {"domain": "example.com"}})
    assert answer("register", "--yes")["response"]["domain"] == "example.com"
    assert car.calls[0][2]["data"]["grant_type"] == "client_credentials"
    assert car.calls[1][2]["json"] == {"domain": "example.com"}


def test_china_never_touches_the_other_service(car):
    car.settings["TESLA_REGION"] = "cn"
    answer("status")
    assert "https://auth.tesla.cn/oauth2/v3/authorize" in run("connect").stdout
    assert all(urlparse(url).hostname.endswith(".tesla.cn") for _, url, _ in car.calls)


@pytest.mark.parametrize("name,value", [("TESLA_REGION", "au"), ("TESLA_DOMAIN", "https://example.com/")])
def test_a_wrong_setting_says_what_it_should_be(car, name, value):
    car.settings[name] = value
    assert f"co env set {name}" in failure("connect")


@pytest.mark.parametrize("status,body,next_step", [
    (401, "mobile_access_disabled", "Allow Mobile Access"), (401, "", "co tesla connect"),
    (402, "", "billing limit"), (403, "", "leave every box ticked"), (404, "", "TESLA_VIN"),
    (412, "", "co tesla register --yes"), (421, "", "TESLA_REGION"),
])
def test_what_tesla_refuses_becomes_a_next_step(car, status, body, next_step):
    car.answers["vehicles"] = httpx.Response(status, json={"error": body})
    assert next_step in failure("status")

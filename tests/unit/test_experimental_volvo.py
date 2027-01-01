"""`co volvo` (#4204), offline: Volvo's sign-in, one car's readings, and commands that say what the car did.

The answers follow Volvo's published API description. The car and its readings are invented.
"""

import base64
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, volvo
from connectonion.cli.main import app

runner = CliRunner()
VIN = "YV1CT9551B1570982"
CAR = f"/connected-vehicle/v2/vehicles/{VIN}"


def field(value, unit=None, at="2026-12-26T07:41:09Z"):
    return {"value": value, "timestamp": at, **({"unit": unit} if unit else {})}


def answer(data, status=200):
    return httpx.Response(status, json={"data": data} if status == 200 else {"error": {"message": data}})


@pytest.fixture
def car(monkeypatch):
    """A pretend Volvo account. car.answers can be replaced; car.calls holds what was asked."""
    car = SimpleNamespace(calls=[], saved={}, token_status=200, settings={
        "VOLVO_API_KEY": "key-1", "VOLVO_CLIENT_ID": "vid-dc-1", "VOLVO_CLIENT_SECRET": "secret-1",
        "VOLVO_REDIRECT_URI": "https://example.com/back", "VOLVO_REFRESH_TOKEN": "refresh-0"}, answers={
        "/connected-vehicle/v2/vehicles": answer([{"vin": VIN}]),
        f"{CAR}/doors": answer({"centralLock": field("UNLOCKED"), "hood": field("CLOSED"), "tailgate": field("OPEN")}),
        f"{CAR}/windows": answer({"frontLeftWindow": field("CLOSED", at="2026-12-25T20:00:00Z"),
                                  "sunroof": field("UNSPECIFIED")}),
        f"{CAR}/fuel": answer({"fuelAmount": field(21.5, "l")}),
        f"{CAR}/statistics": answer({"distanceToEmpty": field("320", "km"), "averageSpeed": field("46", "km/h")}),
        f"{CAR}/diagnostics": answer({"washerFluidLevelWarning": field("TOO_LOW"), "distanceToService": field(9100)}),
        f"{CAR}/warnings": answer({"hazardLightsWarning": field("NO_WARNING")}),
        f"{CAR}/command-accessibility": answer({"availabilityStatus": {"value": "UNAVAILABLE",
                                                                       "unavailableReason": "CAR_IN_USE"}}),
        f"/energy/v2/vehicles/{VIN}/state": httpx.Response(200, json={
            "batteryChargeLevel": {"status": "OK", "value": 64.0, "unit": "percentage", "updatedAt": "2026-12-26T06:00:00Z"},
            "electricRange": {"status": "OK", "value": 41, "unit": "km"},
            "chargingStatus": {"status": "ERROR", "code": "NOT_SUPPORTED", "message": "no"}}),
        f"{CAR}/commands": answer([{"command": "LOCK"}, {"command": "CLIMATIZATION_START"}]),
        f"{CAR}/commands/lock": answer({"vin": VIN, "invokeStatus": "COMPLETED", "message": ""}),
        f"{CAR}/commands/climatization-start": answer({"vin": VIN, "invokeStatus": "DELIVERED"}),
    })

    def respond(method, url, **kwargs):
        path = urlparse(url).path
        car.calls.append((method, path, kwargs))
        if path.endswith("/token"):
            number = sum(one[1].endswith("/token") for one in car.calls)
            return httpx.Response(car.token_status, json={
                "access_token": f"access-{number}", "refresh_token": f"refresh-{number}", "expires_in": 300})
        found = car.answers.get(path, answer("NOT_FOUND", 404))
        if isinstance(found, Exception):
            raise found
        return found

    def put(folder, name, value):
        car.settings[name] = value

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: car.settings.get(name))
    monkeypatch.setattr(volvo, "put", put)
    monkeypatch.setattr(volvo.time, "sleep", lambda seconds: None)
    car.sent = lambda: [path for method, path, _ in car.calls if method == "POST" and "/commands/" in path]
    return car


def run(*args):
    result = runner.invoke(app, ["volvo", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args):
    error = runner.invoke(app, ["volvo", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_status_puts_what_a_person_asks_about_in_one_answer(car):
    said = json.loads(run("status").stdout)
    assert (said["battery_percent"], said["fuel"]) == (64.0, "21.5 l")
    assert said["range"] == {"electricRange": "41 km", "distanceToEmpty": "320 km"}
    assert said["locked"] is False
    assert said["warnings"] == {"diagnostics.washerFluidLevelWarning": "TOO_LOW"}
    assert (said["takes_commands"], said["why_not"]) == ("UNAVAILABLE", "CAR_IN_USE")


def test_a_window_the_car_does_not_report_is_unknown_and_never_closed(car):
    said = json.loads(run("status").stdout)
    assert said["not_closed"] == {"tailgate": "OPEN", "sunroof": "UNKNOWN"}


def test_the_time_is_the_one_of_the_oldest_reading(car):
    assert json.loads(run("status").stdout)["locked_and_closed_as_of"] == "2026-12-25T20:00:00Z"


def test_a_reading_volvo_marks_as_an_error_is_null(car):
    assert json.loads(run("status").stdout)["charging"] is None


def test_what_this_car_does_not_have_is_named_and_does_not_stop_the_rest(car):
    car.answers[f"{CAR}/fuel"] = answer("scope missing", 403)
    assert json.loads(run("status").stdout)["not_reported"] == ["fuel: HTTP 403", "engine: HTTP 404", "brakes: HTTP 404",
                                                                "tyres: HTTP 404"]


def test_one_status_renews_a_short_token_once_and_keeps_the_next_refresh_token(car):
    run("status")
    assert [kwargs["data"]["refresh_token"] for _, path, kwargs in car.calls if path.endswith("/token")] == ["refresh-0"]
    assert car.settings["VOLVO_REFRESH_TOKEN"] == "refresh-1"


def test_a_car_volvo_knows_nothing_about_is_an_error_and_not_an_empty_answer(car):
    car.settings["VOLVO_VIN"] = "YV1AA000000000000"
    assert "reports nothing about YV1AA000000000000" in failure("status")


def test_several_cars_are_named_and_none_is_picked(car):
    car.answers["/connected-vehicle/v2/vehicles"] = answer([{"vin": VIN}, {"vin": "YV1BB000000000000"}])
    said = failure("lock", "--yes")
    assert VIN in said and "co env set VOLVO_VIN" in said
    assert not car.sent()


@pytest.mark.parametrize("args", [("lock",), ("climate", "start"), ("climate", "stop")])
def test_without_yes_nothing_is_asked_or_sent(car, args):
    assert json.loads(run(*args).stdout)["note"]
    assert car.calls == []


def test_lock_is_read_back(car):
    car.answers[f"{CAR}/doors"] = answer({"centralLock": field("LOCKED", at="2026-12-26T08:00:00Z")})
    said = json.loads(run("lock", "--yes").stdout)
    assert (said["volvo_said"], said["locked"], said["as_of"]) == ("COMPLETED", True, "2026-12-26T08:00:00Z")


def test_a_lock_the_car_does_not_show_is_not_called_locked(car):
    result = run("lock", "--yes")
    assert json.loads(result.stdout)["locked"] is False
    assert "does not show it locked" in result.stderr


def test_climate_says_that_it_cannot_be_read_back(car):
    said = json.loads(run("climate", "start", "--yes").stdout)
    assert said["volvo_said"] == "DELIVERED" and "cannot be read back" in said["note"]
    assert car.sent() == [f"{CAR}/commands/climatization-start"]


def test_a_command_this_car_does_not_offer_is_never_sent(car):
    assert "does not offer climatization-stop, only lock, climatization_start" in failure("climate", "stop", "--yes")
    assert not car.sent()


@pytest.mark.parametrize("status, words", [("UNABLE_TO_LOCK_DOOR_OPEN", "A door is open"),
                                           ("VEHICLE_IN_SLEEP", "until somebody starts it"),
                                           ("CAR_IN_SLEEP_MODE", "until somebody starts it")])
def test_a_refusal_inside_a_successful_answer_is_an_error(car, status, words):
    car.answers[f"{CAR}/commands/lock"] = answer({"invokeStatus": status})
    said = failure("lock", "--yes")
    assert said.startswith("Not done") and words in said


@pytest.mark.parametrize("found", [answer({"invokeStatus": "TIMEOUT"}), answer("BAD_GATEWAY", 502),
                                   httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("gone")])
def test_an_unclear_end_says_that_the_command_may_have_worked_and_sends_it_once(car, found):
    car.answers[f"{CAR}/commands/lock"] = found
    assert "may still have worked" in failure("lock", "--yes")
    assert len(car.sent()) == 1


def test_connect_asks_for_no_right_to_unlock_or_to_start_the_engine(car):
    link = next(line for line in run("connect").stdout.splitlines() if line.startswith("https://"))
    query = parse_qs(urlparse(link).query)
    assert "conve:lock" in query["scope"][0].split()
    assert "unlock" not in query["scope"][0] and "engine_start" not in query["scope"][0]
    proof = hashlib.sha256(car.settings["VOLVO_CODE_VERIFIER"].encode()).digest()
    assert query["code_challenge"] == [base64.urlsafe_b64encode(proof).decode().rstrip("=")]


def test_connect_turns_the_address_into_a_saved_sign_in(car):
    car.settings["VOLVO_CODE_VERIFIER"] = "v" * 64
    assert "connected" in run("connect", "https://example.com/back?session_state=1&code=abc.def").stdout
    [(_, _, sent)] = car.calls
    assert (sent["data"]["code"], sent["data"]["code_verifier"]) == ("abc.def", "v" * 64)
    assert car.settings["VOLVO_REFRESH_TOKEN"] == "refresh-1"


def test_an_ended_sign_in_says_how_long_one_lasts(car):
    car.token_status = 400
    said = failure("status")
    assert "Remember me" in said and "co volvo connect" in said


def test_a_web_page_in_place_of_the_api_is_one_line(car):
    car.answers[f"{CAR}/doors"] = httpx.Response(200, text="<html>down</html>")
    assert "other than its JSON" in failure("status")

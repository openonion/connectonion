"""`co bmw` (#4205), offline: BMW's device sign-in, the saved answer, and what each of the 50 daily requests is for.

The answers follow BMW's published CarData specification. The cars and their readings are invented.
"""

import json
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, bmw
from connectonion.cli.main import app

runner = CliRunner()
VIN, OTHER = "WBA00000000000000", "WMW00000000000000"
DATA = f"/customers/vehicles/{VIN}/telematicData"
MAPPINGS, CONTAINERS = "/customers/vehicles/mappings", "/customers/containers"


def reading(value, unit=None):
    return {"value": value, "unit": unit, "timestamp": "2026-12-26T06:52:11.000Z"}


def refusal(words, status=403):
    return httpx.Response(status, json={"exveErrorId": "CU-000", "exveErrorMsg": words, "exveNote": "note"})


@pytest.fixture
def cardata(monkeypatch, tmp_path):
    """A pretend CarData. .answers can be replaced; .calls holds what was asked; .asked() only what BMW counts."""
    cardata = SimpleNamespace(calls=[], settings={"BMW_CLIENT_ID": "client-1", "BMW_REFRESH_TOKEN": "refresh-0"}, answers={
        "/gcdm/oauth/device/code": httpx.Response(200, json={
            "user_code": "sDzZXXmD", "device_code": "device-1", "interval": 5, "expires_in": 300,
            "verification_uri": "https://customer.bmwgroup.com/oneid/link"}),
        "/gcdm/oauth/token": httpx.Response(200, json={
            "access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3599}),
        MAPPINGS: httpx.Response(200, json=[{"vin": VIN, "mappingType": "PRIMARY"},
                                            {"vin": OTHER, "mappingType": "SECONDARY"}]),
        CONTAINERS: httpx.Response(200, json={"containers": [
            {"containerId": "S000000000001", "name": "another tool", "state": "ACTIVE"},
            {"containerId": "S000000000002", "name": bmw.CONTAINER, "state": "ACTIVE"}]}),
        DATA: httpx.Response(200, json={"telematicData": {
            "vehicle.drivetrain.batteryManagement.header": reading("64", "percent"),
            "vehicle.cabin.door.lock.status": reading("SECURED"),
            "vehicle.cabin.sunroof.status": reading("INVALID"),
            "vehicle.drivetrain.fuelSystem.remainingFuel": {"value": None, "unit": None, "timestamp": None}}}),
    })

    def respond(method, url, **kwargs):
        path = urlparse(url).path
        cardata.calls.append((method, path, kwargs))
        found = cardata.answers.get((method, path)) or cardata.answers[path]
        return found

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: cardata.settings.get(name))
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(bmw, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(bmw, "put", lambda folder, name, value: cardata.settings.__setitem__(name, value))
    cardata.asked = lambda: [path for _, path, _ in cardata.calls if path.startswith("/customers")]
    return cardata


def run(*args):
    result = runner.invoke(app, ["bmw", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args):
    error = runner.invoke(app, ["bmw", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_the_first_status_asks_bmw_and_the_second_uses_no_request(cardata):
    first = json.loads(run("status").stdout)
    assert cardata.asked() == [MAPPINGS, CONTAINERS, DATA]
    second = json.loads(run("status").stdout)
    assert len(cardata.asked()) == 3
    assert (second["battery"], second["asked_bmw"]) == (first["battery"], first["asked_bmw"])


def test_refresh_costs_one_request(cardata):
    run("status")
    run("status", "--refresh")
    assert cardata.asked()[3:] == [DATA]


def test_each_reading_has_the_time_the_car_sent_it(cardata):
    said = json.loads(run("status").stdout)
    assert said["battery"] == {"value": "64", "unit": "percent", "as_of": "2026-12-26T06:52:11.000Z"}


def test_what_the_car_did_not_send_is_named_and_not_shown_as_a_value(cardata):
    said = json.loads(run("status").stdout)
    assert {"fuel", "sunroof", "boot_open"} <= set(said["not_reported"])
    assert not {"fuel", "sunroof", "boot_open"} & set(said)


def test_an_old_answer_says_how_old_it_is(cardata, monkeypatch):
    run("status")
    later = bmw._now() + timedelta(hours=3)
    monkeypatch.setattr(bmw, "_now", lambda: later)
    result = run("status")
    assert json.loads(result.stdout)["minutes_ago"] == 180
    assert "co bmw status --refresh" in result.stderr


def test_our_list_of_readings_is_created_when_bmw_has_none(cardata):
    cardata.answers[CONTAINERS] = httpx.Response(200, json={"containers": []})
    cardata.answers[("POST", CONTAINERS)] = httpx.Response(201, json={"containerId": "S000000000003"})
    run("status")
    [sent] = [kwargs["json"] for method, path, kwargs in cardata.calls if (method, path) == ("POST", CONTAINERS)]
    assert "vehicle.vehicle.travelledDistance" in sent["technicalDescriptors"]
    assert cardata.calls[-1][2]["params"] == {"containerId": "S000000000003"}


def test_a_list_somebody_deleted_is_looked_for_again(cardata):
    run("status")
    good, cardata.answers[DATA] = cardata.answers[DATA], refusal("No permission for specified containerId")
    assert "co bmw status --refresh" in failure("status", "--refresh")
    cardata.answers[DATA] = good
    run("status", "--refresh")
    assert cardata.asked()[-2:] == [CONTAINERS, DATA]


def test_used_up_requests_are_told_in_those_words_and_the_saved_answer_stays(cardata):
    run("status")
    cardata.answers[DATA] = refusal("API rate limit reached")
    said = failure("status", "--refresh")
    assert "50 requests are used up" in said and "00:00 UTC" in said and "permission" not in said
    assert json.loads(run("status").stdout)["battery"]["value"] == "64"


def test_a_missing_subscription_names_the_portal(cardata):
    cardata.answers[MAPPINGS] = refusal("Token-scope is not CarData")
    assert "CarData API in the BMW or MINI portal" in failure("cars")


def test_a_car_you_only_share_is_not_asked_about(cardata):
    cardata.answers[MAPPINGS] = httpx.Response(200, json={"vin": OTHER, "mappingType": "SECONDARY"})
    assert "only to the main user" in failure("status")
    assert cardata.asked() == [MAPPINGS]


def test_two_cars_are_named_and_none_is_picked(cardata):
    cardata.answers[MAPPINGS] = httpx.Response(200, json=[{"vin": VIN, "mappingType": "PRIMARY"},
                                                          {"vin": OTHER, "mappingType": "PRIMARY"}])
    said = failure("status")
    assert VIN in said and OTHER in said and "co env set BMW_VIN" in said


def test_another_client_id_does_not_see_the_saved_answer(cardata):
    run("status")
    cardata.settings["BMW_CLIENT_ID"] = "client-2"
    run("cars")
    assert cardata.asked()[-1] == MAPPINGS


def test_connect_prints_a_link_that_carries_the_code(cardata):
    said = run("connect").stdout
    assert "https://customer.bmwgroup.com/oneid/link?user_code=sDzZXXmD" in said and "5 minutes" in said
    assert "cardata:api:read" in cardata.calls[0][2]["data"]["scope"]


def test_finish_before_the_approval_says_so_and_after_it_saves_the_sign_in(cardata):
    run("connect")
    good = cardata.answers["/gcdm/oauth/token"]
    cardata.answers["/gcdm/oauth/token"] = httpx.Response(403, json={
        "error": "authorization_pending", "error_description": "The user has not yet completed authorization"})
    assert "Nobody has approved yet" in failure("connect", "--finish")
    cardata.answers["/gcdm/oauth/token"] = good
    run("connect", "--finish")
    assert cardata.calls[-1][2]["data"]["device_code"] == "device-1"
    assert cardata.settings["BMW_REFRESH_TOKEN"] == "refresh-1"


@pytest.mark.parametrize("status, words", [(403, "The user has declined authorization"), (401, "The code is expired")])
def test_a_declined_or_old_code_starts_again(cardata, status, words):
    run("connect")
    cardata.answers["/gcdm/oauth/token"] = httpx.Response(status, json={"error": "x", "error_description": words})
    said = failure("connect", "--finish")
    assert said.endswith("Next: co bmw connect")


def test_finish_without_a_link_starts_with_the_link(cardata):
    assert failure("connect", "--finish").endswith("Next: co bmw connect")
    assert cardata.calls == []


def test_an_ended_sign_in_says_how_long_one_lasts(cardata):
    cardata.answers["/gcdm/oauth/token"] = httpx.Response(401, json={"error": "invalid_token"})
    assert "two weeks without a request" in failure("cars")
    assert cardata.asked() == []


def test_a_web_page_in_place_of_the_api_is_one_line(cardata):
    cardata.answers[MAPPINGS] = httpx.Response(200, text="<html>down</html>")
    assert "other than its JSON" in failure("cars")

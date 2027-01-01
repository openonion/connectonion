"""`co maps --with apple` (#4297), offline: the answers are the examples in Apple's own reference, cut to what is read."""

import base64
import json
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
KEY = base64.b64encode(ec.generate_private_key(ec.SECP256R1()).private_bytes(
    serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())).decode()
SIGNED = {"APPLE_MAPS_KEY_ID": "ABC123DEFG", "APPLE_MAPS_TEAM_ID": "DEF123GHIJ", "APPLE_MAPS_PRIVATE_KEY": KEY}
EIFFEL = {"name": "Eiffel Tower", "formattedAddressLines": ["5 Avenue Anatole France", "75007 Paris", "France"],
          "coordinate": {"latitude": 48.858271, "longitude": 2.294531}}
CITY_HALL = {
    "destination": {"center": {"latitude": 37.7753881, "longitude": -122.3931773},
                    "name": "San Francisco Public Library - Mission Bay",
                    "formattedAddressLines": ["960 4th St", "San Francisco, CA  94158", "United States"]},
    "routes": [{"name": "4th St", "distanceMeters": 2033, "durationSeconds": 506, "hasTolls": True, "stepIndexes": [0]}],
    "steps": [{"stepPathIndex": 0, "distanceMeters": 0, "durationSeconds": 0}], "stepPaths": [[]]}


@pytest.fixture
def maps(monkeypatch, tmp_path):
    """Both services. maps.calls holds what was asked; maps.refused are access tokens that Apple no longer takes."""
    maps = SimpleNamespace(settings=dict(SIGNED), calls=[], refused=set(), given=0, token_status=200, answers={
        "search": {"results": [EIFFEL, EIFFEL]}, "directions": CITY_HALL})

    def respond(method, url, headers, params, **kwargs):
        maps.calls.append((url, params, headers.get("Authorization", "").removeprefix("Bearer ")))
        if url.startswith("https://places.googleapis.com/") or url.startswith("https://routes.googleapis.com/"):
            return httpx.Response(200, json={"places": [], "from": "google"})
        assert url.startswith("https://maps-api.apple.com/v1/")
        if url.endswith("/token"):
            maps.given += 1
            return httpx.Response(maps.token_status, json={"accessToken": f"access-{maps.given}", "expiresInSeconds": 1800})
        if maps.calls[-1][2] in maps.refused:
            return httpx.Response(401, json={"error": {"message": "Not Authorized"}})
        return httpx.Response(200, json=maps.answers[url.split("/v1/")[1]])

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(environment, "setting", lambda name: maps.settings.get(name))
    return maps


def co(*args):
    result = runner.invoke(app, ["maps", *args])
    if isinstance(result.exception, ExperimentError):
        return str(result.exception)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def test_a_place_has_the_fields_that_google_gives(maps):
    answer = co("place", "eiffel tower", "-n", "1")
    [place] = answer["places"]
    assert place["displayName"] == {"text": "Eiffel Tower"}
    assert place["formattedAddress"] == "5 Avenue Anatole France, 75007 Paris, France"
    assert place["location"] == {"latitude": 48.858271, "longitude": 2.294531}
    assert place["appleMapsUri"] == "https://maps.apple.com/?q=Eiffel+Tower&ll=48.858271%2C2.294531"
    assert answer["more"] == 1


def test_a_route_names_the_place_that_apple_took_for_the_destination(maps):
    answer = co("route", "37.7857,-122.4011", "San Francisco City Hall, CA")
    assert answer["destination"]["displayName"]["text"] == "San Francisco Public Library - Mission Bay"
    assert "places you meant" in answer["note"]
    [route] = answer["routes"]
    assert (route["duration"], route["distanceMeters"], route["description"]) == ("506s", 2033, "4th St")
    assert route["localizedValues"] == {"distance": {"text": "2.0 km"}, "duration": {"text": "8 mins"}}
    assert "stepPaths" not in answer


@pytest.mark.parametrize("mode, asked", [("drive", "Automobile"), ("walk", "Walking"), ("bicycle", "Cycling")])
def test_the_ways_to_travel(maps, mode, asked):
    co("route", "A", "B", "--mode", mode)
    assert maps.calls[-1][1] == {"origin": "A", "destination": "B", "transportType": asked}


def test_no_public_transport_and_no_route_say_what_to_do(maps):
    assert "--with google" in co("route", "A", "B", "--mode", "transit")
    assert maps.calls == []
    maps.answers["directions"] = {"routes": []}
    assert "found no way there" in co("route", "A", "B")


def test_the_only_saved_key_decides_and_google_when_both_are_there(maps):
    assert co("place", "x")["source"] == "Apple Maps"
    maps.settings["GOOGLE_MAPS_API_KEY"] = "g"
    assert co("place", "x")["from"] == "google"
    assert co("route", "A", "B")["from"] == "google"
    maps.settings["CO_MAPS"] = "apple"
    assert co("place", "x")["source"] == "Apple Maps"
    assert co("place", "x", "--with", "google")["from"] == "google"


def test_with_no_key_at_all_google_is_asked_for_as_before(maps):
    maps.settings.clear()
    assert "GOOGLE_MAPS_API_KEY is missing" in co("place", "x")
    said = co("place", "x", "--with", "apple")
    assert "APPLE_MAPS_TOKEN" in said and "Server API" in said


def test_an_unknown_service_is_refused(maps):
    assert "google or apple" in co("place", "x", "--with", "bing")
    assert maps.calls == []


def test_the_signed_token_is_for_the_server_api_and_the_access_token_is_kept(maps):
    co("place", "x")
    co("place", "y")
    assert [url.rsplit("/", 1)[1] for url, _, _ in maps.calls] == ["token", "search", "search"]
    claims = json.loads(base64.urlsafe_b64decode(maps.calls[0][2].split(".")[1] + "=="))
    assert (claims["iss"], claims["scope"]) == ("DEF123GHIJ", "server_api")
    assert maps.calls[2][2] == "access-1"


def test_an_access_token_that_ended_early_is_replaced_once(maps):
    co("place", "x")
    maps.refused = {"access-1"}
    assert co("place", "x")["places"]
    assert maps.calls[-1][2] == "access-2"


def test_a_token_from_the_website_is_used_as_it_is_and_says_when_it_has_ended(maps):
    maps.settings = {"APPLE_MAPS_TOKEN": "made-on-the-website"}
    co("place", "x")
    assert maps.calls[0][2] == "made-on-the-website"
    maps.refused, maps.token_status = {"access-1"}, 401
    said = co("place", "x")
    assert "seven days" in said and "made-on-the-website" not in said

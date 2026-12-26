"""`co planes` (#4304), offline: what is flying over a place, from adsb.lol answers.

HEARD is what adsb.lol said around Hong Kong's airport on 2026-12-25 at 18:36 local time, cut to the fields read here.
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
HERE = ["--lat", "22.308", "--lon", "113.918"]
FIELDS = "hex flight r t alt_baro gs track baro_rate lat lon seen_pos dst dir".split()
HEARD = [dict(zip(FIELDS, one)) for one in [
    ("780eb8", "CSZ8604 ", "B-8219", "A320", 13800, 334.4, 41.36, 64, 22.496043, 113.831787, 0.175, 12.270, 337.0),
    ("4ba94d", "THY24   ", "TC-JJM", "B77W", 36100, 543.2, 122.52, 0, 22.373331, 113.834635, 0.019, 6.063, 310.3),
    ("789203", "CPA298  ", "B-LRV", "A359", -125, 133.1, 71.16, -704, 22.320694, 113.879533, 0.0, 2.386, 287.3),
    ("789293", "HKE622  ", "B-KKI", "A21N", "ground", 2.8, None, None, 22.309616, 113.919309, 0.205, 0.121, 36.9),
    ("71c559", "KAL2006 ", "HL8559", "A21N", 1475, 200.3, 69.85, 1536, 22.31556, 113.957672, 1.657, 2.245, 78.4),
]]
ISTANBUL = {"name": "Istanbul Airport", "icao": "LTFM", "iata": "IST", "location": "Istanbul"}
TAIPEI = {"name": "Taiwan Taoyuan International Airport", "icao": "RCTP", "iata": "TPE", "location": "Taipei"}
ROUTES = [{"callsign": "THY24", "airport_codes": "LTFM-RCTP", "_airports": [ISTANBUL, TAIPEI], "plausible": True},
          {"callsign": "CPA298", "airport_codes": "LTFM-RCTP", "_airports": [ISTANBUL, TAIPEI], "plausible": False},
          {"callsign": "KAL2006", "airport_codes": "unknown", "_airports": []}]


@pytest.fixture
def sky(monkeypatch):
    """adsb.lol and Google Maps, with answers a test can replace. sky.calls holds what was asked."""
    airport = {"displayName": {"text": "Hong Kong Airport"}, "location": {"latitude": 22.308, "longitude": 113.918}}
    sky = SimpleNamespace(settings={}, calls=[], answers={
        "/v2/point": httpx.Response(200, json={"ac": HEARD}),
        "routeset": httpx.Response(200, json=ROUTES),
        "places": httpx.Response(200, json={"places": [airport]}),
    })

    def respond(method, url, **kwargs):
        sky.calls.append((method, url, kwargs))
        answer = next(answer for part, answer in sky.answers.items() if part in url)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: sky.settings.get(name))
    return sky


def planes(*args):
    result = runner.invoke(app, ["planes", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["planes", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_overhead_is_the_plane_highest_in_the_sky_not_the_nearest_one_parked(sky):
    answer = planes("overhead", *HERE)
    [plane] = answer["planes"]
    assert (plane["flight"], plane["type"], plane["look"], plane["angle_up"]) == ("THY24", "B77W", "NW", 44)
    assert (plane["altitude_m"], plane["speed_kmh"], plane["heading"], plane["climb"]) == (11003, 1006, "ESE", "level")
    assert plane["likely_route"] == ["Istanbul (IST)", "Taipei (TPE)"]
    assert answer["others_in_the_air"] == 3
    assert "adsb.lol" in answer["source"]
    assert sky.calls[0][1] == "https://api.adsb.lol/v2/point/22.308/113.918/22"


def test_near_lists_the_closest_first_and_counts_the_parked_ones(sky):
    answer = planes("near", *HERE, "--km", "12", "-n", "2")
    assert [plane["flight"] for plane in answer["planes"]] == ["KAL2006", "CPA298"]
    assert [plane["climb"] for plane in answer["planes"]] == ["climbing", "descending"]
    assert (answer["more_in_the_air"], answer["on_the_ground"]) == (1, 1)


def test_a_route_that_is_unknown_or_does_not_fit_the_position_is_not_told(sky):
    routes = {plane["flight"]: plane["likely_route"] for plane in planes("near", *HERE)["planes"]}
    assert routes["KAL2006"] is None and routes["CPA298"] is None
    [asked] = [sent["json"]["planes"] for method, _, sent in sky.calls if method == "POST"]
    assert asked[0] == {"callsign": "KAL2006", "lat": 22.31556, "lng": 113.957672}


def test_a_plane_that_says_little_is_still_listed(sky):
    sky.answers["/v2/point"] = httpx.Response(200, json={"ac": [
        {"hex": "78023e", "alt_baro": None, "alt_geom": 2450, "calc_track": 328, "lat": 22.1, "lon": 113.7, "dst": 5, "dir": 231}]})
    [plane] = planes("near", *HERE)["planes"]
    assert plane["flight"] is None and plane["likely_route"] is None
    assert (plane["altitude_ft"], plane["heading"], plane["climb"]) == (2450, "NNW", None)
    assert len(sky.calls) == 1     # no flight number, so there is no route to ask for


def test_an_empty_sky_says_why_that_proves_nothing(sky):
    sky.answers["/v2/point"] = httpx.Response(200, json={"ac": []})
    answer = planes("overhead", "--lat", "31.2", "--lon", "121.4")
    assert answer["planes"] == [] and "does not mean the sky is empty" in answer["note"]


@pytest.mark.parametrize("answer,said", [(httpx.Response(503), "HTTP 503"), (httpx.ReadTimeout("slow"), "ReadTimeout")])
def test_the_planes_are_still_told_when_the_route_lookup_fails(sky, answer, said):
    sky.answers["routeset"] = answer
    answer = planes("overhead", *HERE)
    assert answer["planes"][0]["flight"] == "THY24" and answer["planes"][0]["likely_route"] is None
    assert f"route lookup failed ({said})" in answer["note"]


def test_the_planes_are_still_told_when_the_route_lookup_answers_nothing(sky):
    sky.answers["routeset"] = httpx.Response(201)  # what adsb.lol sent on 2026-12-26, with its route service down
    answer = planes("overhead", *HERE)
    assert answer["planes"][0]["flight"] == "THY24" and answer["planes"][0]["likely_route"] is None
    assert "every route is unknown" in answer["note"]


def test_a_place_name_goes_through_google_maps_or_says_how_to_do_without(sky):
    said = failure("overhead", "Hong Kong Airport")
    assert "GOOGLE_MAPS_API_KEY is missing" in said and "--lat and --lon" in said
    sky.settings["GOOGLE_MAPS_API_KEY"] = "fake-secret"
    assert planes("overhead", "Hong Kong Airport")["place"] == "Hong Kong Airport"
    assert "/v2/point/22.308/113.918/" in sky.calls[-2][1]
    sky.answers["places"] = httpx.Response(200, json={})
    assert "found no place called Nowhere" in failure("near", "Nowhere")


@pytest.mark.parametrize("args", [[], ["--lat", "1"], ["Bondi", "--lat", "1", "--lon", "2"]])
def test_half_a_place_is_refused_before_anything_is_asked(sky, args):
    assert "both --lat and --lon" in failure("overhead", *args)
    assert not sky.calls


def test_too_many_requests_says_how_long_to_wait_and_what_raises_the_limit(sky):
    sky.answers["/v2/point"] = httpx.Response(429, headers={"retry-after": "5400"})
    said = failure("overhead", *HERE)
    assert "5400" in said and "co env set ADSBLOL_API_KEY" in said
    sky.settings["ADSBLOL_API_KEY"] = "fake-secret"
    said = failure("overhead", *HERE)
    assert "5400" in said and "fake-secret" not in said and "co env set ADSBLOL_API_KEY" not in said
    assert sky.calls[-1][2]["headers"]["x-api-key"] == "fake-secret"

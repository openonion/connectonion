"""`co maps charge` (#4369), offline: invented stations in the shape of Google's Places API (New) and Routes API."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, chargers
from connectonion.cli.main import app

runner = CliRunner()
NOW = datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)
HERE = ["--lat", "-34.75", "--lon", "149.72"]
FAST, SLOW = "EV_CONNECTOR_TYPE_CCS_COMBO_2", "EV_CONNECTOR_TYPE_TYPE_2"


def plugs(kind, kw, count, free=None, ago=None):
    """One group of equal plugs. Google leaves out what it does not know."""
    checked = (NOW - timedelta(minutes=ago)).strftime("%Y-%m-%dT%H:%M:%S.123456789Z") if ago is not None else None
    return {"type": kind, "maxChargeRateKw": kw, "count": count, **({} if free is None else {"availableCount": free}),
            **({"availabilityLastUpdateTime": checked} if checked else {})}


def station(name, *groups, south=0.0):
    return {"id": name, "displayName": {"text": name}, "location": {"latitude": -34.75 - south, "longitude": 149.72},
            "evChargeOptions": {"connectorAggregation": list(groups)}}


def summary(there, on):
    return {"legs": [{"duration": f"{there}s", "distanceMeters": there * 25}, {"duration": f"{on}s", "distanceMeters": on * 25}]}


@pytest.fixture
def google(monkeypatch):
    """google.places and google.summaries are what a search answers; google.asked lists the bodies that were sent."""
    class Google:
        places, summaries, routes, asked = [], [], [{"duration": "9000s", "distanceMeters": 286000,
                                                     "polyline": {"encodedPolyline": "line"}}], []

    google = Google()
    google.asked = []

    def send(method, url, json=None, **_):
        google.asked.append(json)
        if "computeRoutes" in url:
            return httpx.Response(200, json={"routes": google.routes} if google.routes else {})
        if method == "GET":
            return httpx.Response(200, json=google.places[0])
        return httpx.Response(200, json={"places": google.places, "routingSummaries": google.summaries})

    monkeypatch.setattr(httpx, "request", send)
    monkeypatch.setattr(chargers, "now", lambda: NOW)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "key")
    return google


def charge(*args):
    result = runner.invoke(app, ["maps", "charge", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["maps", "charge", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_a_recent_number_is_told_with_its_age(google):
    google.places = [station("a", plugs(FAST, 350, 4, free=1, ago=6))]
    [one] = charge("show", "a")["stations"]
    assert one["free_now"] == "1 of 4 ccs2 350 kW, checked 6 minutes ago"
    assert one["plugs"][0]["free"] == 1 and one["plugs"][0]["checked_minutes_ago"] == 6


def test_no_number_is_not_known_and_never_free(google):
    google.places = [station("a", plugs(FAST, 350, 4))]
    [one] = charge("show", "a")["stations"]
    assert one["free_now"].startswith("not known") and one["plugs"][0]["free"] is None


def test_none_free_is_a_number_too(google):
    google.places = [station("a", plugs(FAST, 350, 4, free=0, ago=2))]
    assert charge("show", "a")["stations"][0]["free_now"].startswith("0 of 4")


@pytest.mark.parametrize("ago, words", [(31, "31 minutes"), (900, "15 hours")])
def test_an_old_number_is_not_known_now(google, ago, words):
    google.places = [station("a", plugs(FAST, 350, 4, free=4, ago=ago))]
    assert charge("show", "a")["stations"][0]["free_now"] == f"not known: the last check was {words} ago"


def test_a_number_without_the_time_of_its_check_is_not_known(google):
    google.places = [station("a", plugs(FAST, 350, 4, free=4))]
    assert charge("show", "a")["stations"][0]["free_now"].startswith("not known")


def test_slow_free_plugs_do_not_hide_that_the_fast_ones_are_taken(google):
    google.places = [station("a", plugs(FAST, 350, 4, free=0, ago=6), plugs(SLOW, 22, 2, free=2, ago=6))]
    assert charge("show", "a")["stations"][0]["free_now"] == "0 of 4 ccs2 350 kW, 2 of 2 type2 22 kW, checked 6 minutes ago"
    [fast] = charge("show", "a", "--kw", "100")["stations"]
    assert fast["free_now"].startswith("0 of 4") and [row["plug"] for row in fast["plugs"]] == ["ccs2"]
    assert charge("show", "a", "--plug", "type2")["stations"][0]["free_now"].startswith("2 of 2")


def test_plugs_that_nobody_checked_lately_are_counted_apart(google):
    google.places = [station("a", plugs(FAST, 350, 4, free=1, ago=6), plugs(SLOW, 22, 2, free=2, ago=600))]
    assert charge("show", "a")["stations"][0]["free_now"].endswith("; nothing recent about 2 more")


def test_near_puts_the_closest_first_and_leaves_out_what_is_too_far(google):
    google.places = [station("far", south=1.0), station("second", south=0.05), station("first", south=0.01)]
    assert [one["id"] for one in charge("near", *HERE)["stations"]] == ["first", "second"]
    assert google.asked[0]["locationBias"]["circle"]["radius"] == 10000


def test_the_filters_are_sent_to_google(google):
    google.places = [station("a", plugs(FAST, 350, 4))]
    charge("near", *HERE, "--kw", "100", "--plug", "ccs2")
    assert google.asked[0]["evOptions"] == {"minimumChargingRateKw": 100, "connectorTypes": [FAST]}


def test_along_sorts_by_the_detour_and_says_how_far_it_is(google):
    google.places = [station("off the road"), station("on the road")]
    google.summaries = [summary(3000, 6601), summary(5400, 3600)]
    answer = charge("along", "Sydney", "Canberra")
    first, second = answer["stations"]
    assert (first["id"], first["detour_minutes"], first["minutes_from_start"]) == ("on the road", 0, 90)
    assert (second["detour_minutes"], second["km_from_start"]) == (11, 75) and answer["drive"] == {"minutes": 150, "km": 286}
    assert google.asked[1]["searchAlongRouteParameters"] == {"polyline": {"encodedPolyline": "line"}}


def test_a_station_that_no_road_leads_to_is_left_out(google):
    google.places, google.summaries = [station("island"), station("reachable")], [{}, summary(5400, 3600)]
    assert [one["id"] for one in charge("along", "Sydney", "Canberra")["stations"]] == ["reachable"]


def test_no_road_and_no_charger_say_what_to_try(google):
    assert "lower --kw" in failure("along", "Sydney", "Canberra")
    assert "larger --km" in failure("near", *HERE)
    google.routes = []
    assert "no way to drive" in failure("along", "Sydney", "Auckland")


@pytest.mark.parametrize("args", [["near"], ["near", "Goulburn", *HERE], ["near", "--lat", "1"], ["near", *HERE, "--plug", "usb"],
                                  ["along", "Sydney", "Canberra", "--plug", "usb"], ["show", "a", "--plug", "usb"]])
def test_wrong_input_is_refused_before_a_paid_search(google, args):
    assert "Next:" in failure(*args) and google.asked == []

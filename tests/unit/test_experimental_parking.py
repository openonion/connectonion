"""`co maps parking` (#4374), offline: invented counts in the record that Transport for NSW's Car Park API documents."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, parking
from connectonion.cli.main import app

runner = CliRunner()
NOW = datetime(2026, 11, 4, 21, 0, tzinfo=timezone.utc)  # Thursday 5 November, 08:00 in Sydney


def record(identifier, name, spots, cars, sydney, lat="-33.69", lon="150.90"):
    return {"facility_id": identifier, "facility_name": f"Park&Ride - {name}", "spots": str(spots), "MessageDate": sydney,
            "occupancy": {"total": cars if cars is None else str(cars)}, "time": "785808515",
            "location": {"suburb": name.split()[0], "address": "Station Street", "latitude": lat, "longitude": lon}}


P1 = record("26", "Tallawong P1", 121, 125, "2026-11-05T07:56:00")
P2 = record("27", "Tallawong P2", 455, 432, "2026-11-05T07:53:00")
HILL = record("33", "Cherrybrook", 384, 100, "2026-11-05T07:58:00", lat="-33.74", lon="151.03")


@pytest.fixture
def nsw(monkeypatch):
    """nsw.now is the list of every car park, nsw.past the counts of one, kept by UTC day; nsw.asked lists the days read."""
    class Nsw:
        now, past, asked, status = [P1, P2, HILL], [], [], 200

    nsw = Nsw()
    nsw.asked = []

    def send(method, url, params=None, headers=None, **_):
        assert headers["Authorization"] == "apikey key"
        if nsw.status != 200:
            return httpx.Response(nsw.status, json={})
        if url.endswith("/full-list"):
            return httpx.Response(200, json=nsw.now)
        nsw.asked.append(params["eventdate"])
        return httpx.Response(200, json=[one for one in nsw.past if utc_day(one) == params["eventdate"]])

    monkeypatch.setattr(httpx, "request", send)
    monkeypatch.setattr(parking, "now", lambda: NOW)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "key")
    return nsw


def utc_day(one):
    return (datetime.fromisoformat(one["MessageDate"]) - timedelta(hours=11)).date().isoformat()


def run(*args):
    result = runner.invoke(app, ["maps", "parking", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["maps", "parking", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_free_is_spots_minus_cars_and_never_below_zero(nsw):
    first, second = run("show", "tallawong")["car_parks"]
    assert (first["name"], first["free_now"], first["counted_minutes_ago"]) == ("Tallawong P1", "full", 4)
    assert second["free_now"] == "about 23 of 455, almost full"


def test_plenty_of_room_and_the_credit(nsw):
    answer = run("show", "33")
    assert answer["car_parks"][0]["free_now"] == "about 284 of 384" and answer["credit"] == "Transport for NSW, CC BY"


def test_an_id_means_that_car_park_and_no_other(nsw):
    nsw.now = [P1, record("2", "Number 26 Road", 10, 1, "2026-11-05T07:58:00")]
    assert [one["id"] for one in run("show", "26")["car_parks"]] == ["26"]


@pytest.mark.parametrize("sydney, words", [("2026-11-04T16:00:00", "16 hours"), ("2026-11-05T06:50:00", "70 minutes")])
def test_an_old_count_is_not_known_now(nsw, sydney, words):
    nsw.now = [record("28", "Tallawong P3", 397, 150, sydney)]
    assert run("show", "28")["car_parks"][0]["free_now"] == f"not known: the last count is {words} old (247 of 397 free then)"


def test_a_car_park_that_sent_no_count_is_not_known(nsw):
    nsw.now = [record("34", "Lindfield", 94, None, "2026-11-05T07:58:00")]
    assert run("list")["car_parks"][0]["free_now"].startswith("not known")


def test_near_puts_the_closest_first(nsw):
    found = run("near", "--lat", "-33.74", "--lon", "151.02", "-n", "2")["car_parks"]
    assert [one["name"] for one in found] == ["Cherrybrook", "Tallawong P1"] and found[0]["km"] == 0.9


def test_the_trend_compares_the_last_half_hour(nsw):
    nsw.past = [record("33", "Cherrybrook", 384, cars, f"2026-11-05T07:{minute}:00") for minute, cars in ((10, 1), (35, 40), (55, 100))]
    assert run("show", "33", "--trend")["car_parks"][0]["trend"] == "60 fewer free than 20 minutes earlier"
    nsw.past = []
    assert run("show", "33", "--trend")["car_parks"][0]["trend"].startswith("not known")


def test_usual_says_when_each_day_filled_and_goes_by_the_time_in_the_record(nsw):
    """The counts of a Sydney morning lie under the day before when the API's day is a UTC day."""
    nsw.past = [record("33", "Cherrybrook", 384, cars, f"2026-11-04T{at}:00") for at, cars in
                (("05:30", 10), ("07:31", 350), ("07:52", 384), ("08:10", 390), ("18:00", 40))]
    nsw.past += [record("33", "Cherrybrook", 384, cars, f"2026-11-03T{at}:00") for at, cars in (("05:30", 10), ("09:00", 200))]
    answer = run("usual", "cherrybrook", "--days", "3")
    tuesday, wednesday = answer["days"]
    assert (wednesday["weekday"], wednesday["almost_full_at"], wednesday["full_at"]) == ("Wed", "07:31", "07:52")
    assert (tuesday["full_at"], tuesday["fewest_free"], answer["missing_days"]) == (None, 184, 1)
    assert nsw.asked == ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"]


def test_a_count_that_never_moved_is_no_full_day(nsw):
    nsw.past = [record("33", "Cherrybrook", 384, 384, f"2026-11-04T{hour:02}:00:00") for hour in range(5, 23)]
    [day] = run("usual", "33", "--days", "1")["days"]
    assert "stuck" in day["note"] and "full_at" not in day


def test_usual_needs_one_car_park_and_names_the_choices(nsw):
    assert "Tallawong P1 (26), Tallawong P2 (27)" in failure("usual", "tallawong") and nsw.asked == []


def test_nothing_found_says_what_to_run(nsw):
    assert "co maps parking list" in failure("show", "Parramatta")
    assert "larger --days" in failure("usual", "33", "--days", "1")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_names_the_product_it_needs(nsw, status):
    nsw.status = status
    assert "Car Park API" in failure("list")


@pytest.mark.parametrize("args", [[], ["--lat", "1"], ["Kellyville", "--lat", "1", "--lon", "1"]])
def test_near_wants_a_name_or_both_coordinates(nsw, args):
    assert "Next: co maps parking near --help" in failure("near", *args)

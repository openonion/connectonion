"""`co almanac` (#4335), offline: sun, moon and tides for a place.

The published numbers are a few rows of sunrise-sunset.org (Sydney and Shanghai, read 2026-12-26) and of the US Naval
Observatory's moon phases for 2027. The tide package is a stand-in with the parts of opentideconstants 0.1.3 used here.
"""

import json
import sys
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import planes
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app
from connectonion.forecast import cities

runner = CliRunner()


def almanac(*args):
    result = runner.invoke(app, ["almanac", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["almanac", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def minutes_apart(ours, published):
    return abs((datetime.fromisoformat(ours) - datetime.fromisoformat(published)).total_seconds()) / 60


@pytest.fixture
def sea(monkeypatch):
    """opentideconstants with one gauge; a test changes how far it is, what it says, or how it fails."""
    class TideError(Exception):
        pass

    licence = SimpleNamespace(commercial_use=False)
    sea = SimpleNamespace(km=2.24, fallback=None, error=None, asked=[], Error=TideError)

    class Constants:
        def __enter__(self):
            if sea.error:
                raise TideError(sea.error)
            return self

        def __exit__(self, *_):
            pass

        def nearest(self, **where):
            sea.asked.append(where)
            used = SimpleNamespace(licence=licence, fallback=sea.fallback, source_type=SimpleNamespace(value="gauge"))
            return SimpleNamespace(distance_km=sea.km, station=SimpleNamespace(
                name="Invented Wharf", station_id="OTC-00000001", recommended_set=used))

        def extremes(self, station, start, stop):
            sea.asked.append((start, stop))
            high = SimpleNamespace(time=datetime(2027, 1, 1, 18, 3, tzinfo=timezone.utc),
                                   type=SimpleNamespace(value="high"), height_m=0.5249)
            return SimpleNamespace(items=(high,), datum_name="mean_level")

        def attribution(self, stations):
            return f"Invented credit for {stations[0].name}. Non-commercial use only"

    package = ModuleType("opentideconstants")
    package.OpenTideConstants, package.OpenTideConstantsError = Constants, TideError
    monkeypatch.setitem(sys.modules, "opentideconstants", package)
    return sea


@pytest.fixture
def no_sea(monkeypatch):
    monkeypatch.setitem(sys.modules, "opentideconstants", None)


@pytest.mark.parametrize("place,day,sunrise,sunset", [
    ("Sydney", "2026-12-01", "05:37:22+11:00", "19:51:01+11:00"),
    ("Sydney", "2026-12-10", "05:37:18+11:00", "19:58:25+11:00"),
    ("Shanghai", "2026-12-01", "06:34:40+08:00", "16:51:16+08:00"),
    ("Shanghai", "2026-12-10", "06:41:39+08:00", "16:51:51+08:00"),
])
def test_sunrise_and_sunset_match_a_published_table_within_a_minute(place, day, sunrise, sunset):
    [ours] = almanac("sun", place, "--date", day)["days"]
    assert minutes_apart(ours["sunrise"], f"{day}T{sunrise}") <= 1
    assert minutes_apart(ours["sunset"], f"{day}T{sunset}") <= 1


def test_the_light_goes_golden_before_sunset_and_dusk_comes_last():
    [day] = almanac("sun", "Sydney", "--date", "2027-01-02")["days"]
    begins, ends = day["golden_hour_evening"]
    assert begins < day["sunset"] < ends < day["dusk"]
    assert day["dawn"] < day["golden_hour_morning"][0] < day["sunrise"] < day["golden_hour_morning"][1]


def test_every_full_moon_of_a_year_is_within_ten_minutes_of_the_published_one():
    published = ["01-22T12:17", "02-20T23:23", "03-22T10:44", "04-20T22:27", "05-20T10:59", "06-19T00:44", "07-18T15:45",
                 "08-17T07:29", "09-15T23:03", "10-15T13:47", "11-14T03:26", "12-13T16:09"]
    ours = almanac("next", "full moon", "--date", "2027-01-01", "--count", "12")["times"]
    assert len(ours) == 12
    assert all(minutes_apart(one, f"2027-{known}+00:00") < 10 for one, known in zip(ours, published))


def test_a_phase_can_be_told_on_the_clock_of_a_place():
    answer = almanac("next", "new moon", "Sydney", "--date", "2027-01-01")
    assert answer["timezone"] == "Australia/Sydney"
    assert minutes_apart(answer["times"][0], "2027-01-08T07:24+11:00") < 10


def test_the_moon_rises_on_a_day_when_the_first_library_we_tried_said_it_did_not(no_sea):
    moon = almanac("day", "Sydney", "--date", "2027-01-13")["moon"]
    assert minutes_apart(moon["moonrise"], "2027-01-13T10:35:46+11:00") <= 2     # PyEphem 4.2.1
    assert (moon["phase"], 15 < moon["lit_percent"] < 35) == ("waxing crescent", True)


def test_a_day_without_a_moonrise_says_null(no_sea):
    assert almanac("day", "Sydney", "--date", "2027-01-30")["moon"]["moonrise"] is None


@pytest.mark.parametrize("day,said", [("2027-06-21", "stays up all day"), ("2027-12-21", "does not rise")])
def test_a_polar_day_and_a_polar_night_are_told_apart(day, said):
    [answer] = almanac("sun", "--lat", "69.65", "--lon", "18.96", "--date", day)["days"]
    assert answer["sunrise"] is None and answer["sunset"] is None and said in answer["note"]


def test_coordinates_take_the_clock_of_the_nearest_city_even_beside_a_state_border():
    january = ["--date", "2027-01-02"]     # New South Wales has summer time, Queensland across the road has none
    assert almanac("sun", "--lat", "-28.25", "--lon", "153.55", *january)["timezone"] == "Australia/Sydney"
    assert almanac("sun", "--lat", "-28.08", "--lon", "153.43", *january)["timezone"] == "Australia/Brisbane"


def test_every_city_in_the_list_has_a_timezone():
    assert all("/" in city["timezone"] for city, _ in cities._cities())


def test_a_name_that_is_no_city_goes_through_google_maps(monkeypatch):
    monkeypatch.setattr(planes, "_where", lambda *asked: (-33.891, 151.277, "Bondi Beach"))
    answer = almanac("sun", "Bondi Beach")
    assert (answer["place"], answer["lat"], answer["timezone"]) == ("Bondi Beach", -33.89, "Australia/Sydney")


def test_tides_name_the_gauge_the_zero_the_licence_and_what_not_to_use_them_for(sea):
    answer = almanac("tides", "Sydney", "--date", "2027-01-02")
    assert answer["tides"] == [{"time": "2027-01-02T05:03+11:00", "type": "high", "height_m": 0.52}]
    assert answer["gauge"] == {"name": "Invented Wharf", "distance_km": 2.2, "id": "OTC-00000001",
                               "constants_from": "gauge"}
    assert answer["zero"] == "mean_level" and answer["commercial_use"] is False
    assert "Non-commercial" in answer["credit"] and "Not for navigation" in answer["note"]
    assert "caution" not in answer


def test_the_tides_of_a_day_are_from_midnight_to_midnight_at_the_place(sea):
    almanac("tides", "Sydney", "--date", "2027-04-04")     # summer time ends: this day has 25 hours
    start, stop = sea.asked[1]
    assert start == datetime(2027, 4, 3, 13, tzinfo=timezone.utc) and (stop - start).total_seconds() == 25 * 3600


def test_what_the_dataset_doubts_about_a_gauge_is_passed_on(sea):
    sea.fallback = SimpleNamespace(otc_finding="invented: the clock of this record is disputed")
    assert "clock of this record is disputed" in almanac("tides", "Sydney")["caution"]


def test_a_place_far_from_any_gauge_has_no_tide_and_says_what_that_proves(sea):
    sea.km = 1200.0
    answer = almanac("tides", "Alice Springs")
    assert answer["tides"] == [] and answer["nearest_gauge"]["distance_km"] == 1200.0
    assert "Inland that means there is no tide" in answer["note"]
    assert len(sea.asked) == 1     # nothing is predicted for the far gauge


def test_without_the_tide_package_the_day_still_has_a_sun_and_tides_say_how_to_get_it(no_sea):
    day = almanac("day", "Sydney")
    assert day["sun"]["sunset"] and day["sea"]["tides"] is None
    assert "pip install 'connectonion[almanac]'" in day["sea"]["note"]
    assert "pip install 'connectonion[almanac]'" in failure("tides", "Sydney")


def test_a_tide_failure_is_one_line_with_a_next_step(sea):
    sea.error = "network error"
    assert failure("tides", "Sydney").startswith("The tide data gave no answer: network error. Next:")


@pytest.mark.parametrize("args,said", [
    (["Sydney", "--date", "tomorrow"], "write it as 2027-01-02"),
    (["Sydney", "--date", "1700-01-01"], "from 1950 to 2100"),
    (["--lat", "1"], "both --lat and --lon"),
    (["Sydney", "--lat", "1", "--lon", "2"], "both --lat and --lon"),
])
def test_half_a_place_or_no_date_is_refused_before_the_sea_is_asked(sea, args, said):
    assert said in failure("tides", *args)
    assert not sea.asked

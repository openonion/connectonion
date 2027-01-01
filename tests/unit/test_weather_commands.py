"""`co weather` (#4306), offline: real cities from the list in the package, invented weather in each provider's shape."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import weather_commands
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app
from connectonion.forecast import cities, fetch, open_meteo

runner = CliRunner()
NOON_UTC = datetime(2026, 12, 26, 12, 20, tzinfo=timezone.utc)  # 23:20 in Sydney, 20:20 in Shanghai


def met_answer(start, hours, expires="Sat, 26 Dec 2026 12:50:00 GMT"):
    """Every hour from `start`: 10 degrees and one more each hour, 36 km/h of wind, rain in the first hour."""
    return {"expires": expires, "properties": {"timeseries": [
        {"time": f"{start + timedelta(hours=n):%Y-%m-%dT%H:%M:%SZ}", "data": {
            "instant": {"details": {"air_temperature": 10.0 + n, "wind_speed": 10.0}},
            "next_1_hours": {"summary": {"symbol_code": "clearsky_day" if n else "rain"},
                             "details": {"precipitation_amount": 0 if n else 1.5}}}} for n in range(hours)]}}


@pytest.fixture
def sky(monkeypatch, tmp_path):
    """The time, the settings and the provider's answer, each for a test to change; sky.asked holds the requests."""
    class Sky:
        now, answer, settings = NOON_UTC, met_answer(NOON_UTC.replace(minute=0), 60), {}

        def __init__(self):
            self.asked = []

    sky = Sky()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return sky.now.astimezone(tz)

    def get_json(url, params):
        sky.asked.append((url, params))
        return sky.answer

    monkeypatch.setattr(weather_commands, "datetime", Clock)
    monkeypatch.setattr(fetch, "get_json", get_json)
    monkeypatch.setattr(weather_commands, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(weather_commands, "load_environment", lambda: None)
    monkeypatch.setattr(weather_commands, "setting", lambda name: sky.settings.get(name))
    return sky


def weather(*args):
    result = runner.invoke(app, ["weather", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def failure(*args):
    error = runner.invoke(app, ["weather", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_now_today_and_tomorrow_are_in_the_places_own_time(sky):
    lines = weather("Shanghai").splitlines()
    assert lines[0] == "Shanghai, CN, Sat 26 Dec 20:20 (Asia/Shanghai), °C"
    assert lines[1] == "now        10°, rain, 1.5 mm, wind 36 km/h"
    assert lines[2] == "today      10° to 13°, rain, 1.5 mm"
    assert lines[3] == "tomorrow   14° to 37°, clear"
    assert lines[-1].startswith("Data from MET Norway.")


def test_a_forecast_that_begins_after_midnight_does_not_call_tomorrow_today(sky):
    sky.answer = met_answer(NOON_UTC.replace(hour=13, minute=0), 40)  # midnight in Sydney
    lines = weather("Sydney").splitlines()
    assert lines[2].startswith("tomorrow") and not any(line.startswith("today") for line in lines)


def test_only_rounded_coordinates_leave_the_computer(sky):
    weather("Sydney")
    [(url, params)] = sky.asked
    assert "api.met.no" in url and params == {"lat": -33.87, "lon": 151.21}


def test_the_same_question_again_makes_no_request_until_the_provider_allows_it(sky):
    first = weather("Sydney")
    assert weather("Sydney") == first
    weather("Sydney", "--hourly")
    assert len(sky.asked) == 1
    sky.now = NOON_UTC + timedelta(minutes=31)
    weather("Sydney")
    assert len(sky.asked) == 2


def test_an_answer_kept_past_the_hour_drops_the_hour_that_is_over(sky):
    weather("Shanghai")
    sky.now = NOON_UTC + timedelta(hours=1)
    sky.answer = None
    path = next(weather_commands.global_config_dir().glob("weather-cache.json"))
    path.write_text(path.read_text().replace("2026-12-26T12:50:00", "2026-12-26T14:50:00"))
    assert json.loads(weather("Shanghai", "--json"))["now"]["temperature"] == 11


def test_open_meteo_answers_too_and_is_named(sky):
    sky.settings["CO_WEATHER_PROVIDER"] = "open-meteo"
    sky.answer = {"expires": "", "daily": {"time": ["2026-12-26"], "weather_code": [61], "temperature_2m_max": [6.6],
                                           "temperature_2m_min": [1.2], "precipitation_probability_max": [80]},
                  "hourly": {"time": ["2026-12-26T13:00"], "weather_code": [3], "temperature_2m": [5.4],
                             "precipitation_probability": [20], "precipitation": [0.0], "wind_speed_10m": [11.7]}}
    lines = weather("Oslo").splitlines()
    assert lines[1] == "now        5°, cloudy, 20% chance of rain, wind 12 km/h"
    assert lines[2] == "today      1° to 7°, rain, 80% chance of rain"
    assert lines[-1].startswith("Data from Open-Meteo.")
    [(url, params)] = sky.asked
    assert url == open_meteo.FORECAST and params["forecast_hours"] == 24, "the name is not sent to its geocoding"
    weather("Oslo")
    assert len(sky.asked) == 1, "a provider that sets no time is asked again after ten minutes"


def test_json_carries_the_source_and_its_terms(sky):
    answer = json.loads(weather("Sydney", "--json", "--days", "1"))
    assert answer["source"] == "MET Norway" and "CC BY 4.0" in answer["terms"]
    assert len(answer["days"]) == 1 and "hours" not in answer
    assert len(json.loads(weather("Sydney", "--json", "--hourly"))["hours"]) == 24


def test_degrees_follow_the_country_unless_asked(sky):
    assert "°F" in weather("Chicago").splitlines()[0]
    assert "°C" in weather("Chicago", "--unit", "C").splitlines()[0]
    assert len(sky.asked) == 2, "an answer in one unit is not served for the other"


def test_other_cities_of_the_name_are_listed_with_their_coordinates(sky):
    assert "Also called Sydney: CA 46.14,-60.18" in weather("Sydney")
    assert "Also called" not in weather("Shanghai")


@pytest.mark.parametrize("place", ["-33.87,151.21", "-33.87, 151.21", "-22.9,-43.2"])
def test_a_place_south_of_the_equator_is_not_read_as_an_option(sky, place):
    assert weather(place).startswith(place)
    assert runner.invoke(app, ["weather", place, "--dayz", "3"]).exit_code == 2  # a mistyped option is still one


def test_an_unknown_place_or_provider_names_the_choices_and_asks_nobody(sky):
    said = failure("Melborne")
    assert "Did you mean" in said and "Melbourne" in said and "co weather 31.2,121.4" in said
    assert "met-norway, open-meteo" in failure("Sydney", "--provider", "yahoo")
    assert not sky.asked


@pytest.mark.parametrize("latitude,longitude,zone", [
    (-33.9, 151.2, "Australia/Sydney"), (31.2, 121.4, "Asia/Shanghai"), (59.9, 10.7, "Europe/Oslo"),
    (-18.1, -179.9, "Pacific/Fiji"),  # across the date line from the nearest city
])
def test_coordinates_take_the_timezone_of_the_nearest_city(latitude, longitude, zone):
    assert cities.zone_at({"latitude": latitude, "longitude": longitude}) == zone


@pytest.mark.parametrize("flags", [(), ("--json",)])
def test_precise_coordinates_do_not_reappear_in_the_forecast(sky, flags):
    answer = weather("-33.871234,151.211234", *flags)
    assert "-33.871234" not in answer and "151.211234" not in answer
    assert "-33.87,151.21" in answer

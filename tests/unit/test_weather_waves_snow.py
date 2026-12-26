"""`co weather --waves` and `--snow` (#4372), offline: invented seas and snow in Open-Meteo's shape."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands import weather_commands
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app
from connectonion.forecast import fetch, open_meteo

runner = CliRunner()
BONDI, SLOPE = "-33.89,151.28", "-36.50,148.30"
EVENING = datetime(2026, 7, 4, 9, 0, tzinfo=timezone.utc)  # 19:00 in Sydney
YESTERDAY = datetime(2026, 7, 3)  # Open-Meteo is asked to begin one day back, in the place's own time


def hourly(**columns):
    """Nine days of hours. A column is a number for every hour, or a function of how many hours after YESTERDAY."""
    count = 9 * 24
    return {name: [value(n) if callable(value) else value for n in range(count)] for name, value in columns.items()} | {
        "time": [f"{YESTERDAY + timedelta(hours=n):%Y-%m-%dT%H:%M}" for n in range(count)]}


def sea(height):
    return {"latitude": -33.92, "longitude": 151.33, "hourly": hourly(
        wave_height=height, wave_period=9.4, wave_direction=180, swell_wave_height=1.0, swell_wave_period=12.1,
        swell_wave_direction=90)}


def snowfield(snowfall, depth=0.42):
    return {"latitude": -36.5, "longitude": 148.3, "elevation": 1378.0, "hourly": hourly(snowfall=snowfall, snow_depth=depth)}


@pytest.fixture
def ask(monkeypatch, tmp_path):
    """The time, the settings and the answer, for a test to change; ask.requests holds what was sent."""
    class Ask:
        now, answer, settings, requests = EVENING, sea(1.5), {}, []

    Ask.requests = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return Ask.now.astimezone(tz)

    def get_json(url, params):
        Ask.requests.append((url, params))
        if isinstance(Ask.answer, Exception):
            raise Ask.answer
        return Ask.answer

    monkeypatch.setattr(weather_commands, "datetime", Clock)
    monkeypatch.setattr(fetch, "get_json", get_json)
    monkeypatch.setattr(weather_commands, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(weather_commands, "load_environment", lambda: None)
    monkeypatch.setattr(weather_commands, "setting", lambda name: Ask.settings.get(name))
    return Ask


def weather(*args):
    result = runner.invoke(app, ["weather", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def failure(*args):
    error = runner.invoke(app, ["weather", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_waves_are_for_six_in_the_morning_and_say_which_sea_point(ask):
    ask.answer = sea(lambda n: 2.0 if n % 24 == 6 else 0.5)
    lines = weather(BONDI, "--waves").splitlines()
    assert lines[0] == "-33.89,151.28 at 06:00 (Australia/Sydney), sea at -33.92,151.33, 6 km away"
    assert lines[1:3] == ["Sun 05 Jul  2.0 m, 9 s, from S; swell 1.0 m, 12 s, from E",
                          "Mon 06 Jul  2.0 m, 9 s, from S; swell 1.0 m, 12 s, from E"]
    assert "does not say whether the sea is safe" in lines[3] and open_meteo.TERMS in lines[3]


def test_this_morning_counts_until_six(ask):
    ask.now = datetime(2026, 7, 3, 19, 30, tzinfo=timezone.utc)  # 05:30 on the 4th
    assert weather(BONDI, "--waves", "--days", "1").splitlines()[1].startswith("Sat 04 Jul")


def test_snow_that_fell_across_midnight_is_one_nights_snow(ask):
    # From 20:00 on the 4th to 04:00 on the 5th: two calendar days, one morning.
    ask.answer = snowfield(lambda n: 1.0 if 44 < n <= 52 else 0.0)
    lines = weather(SLOPE, "--snow").splitlines()
    assert lines[0].endswith("forecast for 1378 m above sea level")
    assert lines[1:3] == ["Sun 05 Jul  8 cm new in 24 hours, 42 cm on the ground",
                          "Mon 06 Jul  0 cm new in 24 hours, 42 cm on the ground"]


def test_only_mornings_in_the_range_are_listed(ask):
    ask.answer = sea(lambda n: 0.5 * (n // 24))  # half a metre more each day
    listed = json.loads(weather(BONDI, "--waves", "--days", "7", "--at-least", "1.5", "--at-most", "2", "--json"))
    assert [row["height_m"] for row in listed["mornings"]] == [1.5, 2.0]


def test_an_ordinary_week_prints_nothing(ask):
    assert weather(BONDI, "--waves", "--days", "7", "--at-least", "3") == ""


def test_json_has_the_terms_and_says_what_it_is_not(ask):
    ask.answer = snowfield(0.1)
    answer = json.loads(weather(SLOPE, "--snow", "--json"))
    assert answer["at"] == {"elevation_m": 1378} and answer["terms"] == open_meteo.TERMS
    assert answer["mornings"][0] == {"time": "2026-07-05T06:00", "new_cm": 2.4, "depth_cm": 42}
    assert "slope is safe" in answer["note"]


def test_the_same_question_twice_makes_one_request_and_snow_is_another_question(ask):
    weather(BONDI, "--waves")
    weather(BONDI, "--waves", "--days", "5")
    ask.answer = snowfield(0.0)
    weather(BONDI, "--snow")
    assert [url for url, _ in ask.requests] == [open_meteo.MARINE, open_meteo.FORECAST]


@pytest.mark.parametrize("dry", ["null hours", "HTTP 400"])
def test_a_place_with_no_sea_says_so(ask, dry):
    ask.answer = sea(None)
    if dry == "HTTP 400":
        ask.answer = OSError("The weather provider answered HTTP 400")
        ask.answer.status = 400
    assert "No waves forecast for Canberra. Next: give coordinates on the coast" in failure("Canberra", "--waves")


@pytest.mark.parametrize("args, settings", [(["--provider", "met-norway"], {}), ([], {"CO_WEATHER_PROVIDER": "met-norway"})])
def test_a_person_who_chose_met_norway_is_not_moved_to_other_terms(ask, args, settings):
    ask.settings = settings
    message = failure(BONDI, "--waves", *args)
    assert "MET Norway has no waves" in message and open_meteo.TERMS in message and not ask.requests


@pytest.mark.parametrize("args", [["--waves", "--snow"], ["--waves", "--hourly"], ["--snow", "--unit", "F"], ["--at-least", "1"]])
def test_options_that_do_not_go_together_are_refused_before_anything_is_asked(ask, args):
    assert "Next: co weather --help" in failure(BONDI, *args) and not ask.requests

"""The user chooses who the forecast comes from (Aaron, 2026-12-25); MET Norway is the default.

Open-Meteo's free service is for non-commercial use, and co cannot know how a person uses it, so co says what
each provider's terms are and leaves the choice to them. Every answer here is invented, in the shape MET Norway
documents (api.met.no/doc/locationforecast/datamodel); nothing reaches a provider.
"""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from connectonion.forecast import PROVIDERS, PlaceNotFound, cities, fetch, met_norway, open_meteo
from connectonion.rem import weather
from connectonion.rem.config import prepare, read_config, set_config
from connectonion.rem.files import RemError, read_json, state_path

START = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
SHANGHAI = {"asked": "Shanghai", "name": "Shanghai", "latitude": 31.22, "longitude": 121.46, "country_code": "CN"}


def step(hours, degrees, *, one=None, six=None):
    """One entry `hours` after START; one and six are (symbol, mm[, high, low[, chance]]) for the hours that follow."""
    data = {"instant": {"details": {"air_temperature": degrees}}}
    if one:
        data["next_1_hours"] = {"summary": {"symbol_code": one[0]}, "details": {"precipitation_amount": one[1]}}
    if six:
        details = {"precipitation_amount": six[1], "air_temperature_max": six[2], "air_temperature_min": six[3]}
        if len(six) > 4:
            details["probability_of_precipitation"] = six[4]
        data["next_6_hours"] = {"summary": {"symbol_code": six[0]}, "details": details}
    return {"time": (START + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"), "data": data}


def answer(*steps):
    return {"properties": {"timeseries": list(steps)}, "expires": "Thu, 01 Oct 2026 06:30:00 GMT"}


@pytest.fixture
def met(monkeypatch):
    asked, answers = [], [answer(step(0, 20.0, one=("clearsky_day", 0)))]

    def get_json(url, params):
        asked.append((url, params))
        if isinstance(answers[0], Exception):
            raise answers[0]
        return answers[0]

    monkeypatch.setattr(fetch, "get_json", get_json)
    return asked, answers


def test_hours_in_utc_become_the_places_own_days(met):
    # 16:00 UTC is midnight in Shanghai: the 27-degree hour before it is the 1st, the 15-degree one after it the 2nd.
    met[1][0] = answer(step(6, 24.6, one=("partlycloudy_day", 0)), step(15, 27.0, one=("lightrainshowers_night", 1.2)),
                       step(16, 15.4, one=("fair_night", 0)), step(17, 18.0, one=("rain", 3.04)))
    days, expires = met_norway.forecast(SHANGHAI, "Asia/Shanghai", "C", 7)
    assert days == [
        {"date": "2026-10-01", "condition": "showers", "high": 27, "low": 25, "rain": None, "rain_mm": 1.2},
        {"date": "2026-10-02", "condition": "rain", "high": 18, "low": 15, "rain": None, "rain_mm": 3.0}]
    assert expires == "2026-10-01T06:30:00+00:00"


def test_six_hour_steps_use_their_own_high_and_low_and_are_not_counted_twice(met):
    met[1][0] = answer(step(0, 10.0, one=("cloudy", 0.5), six=("heavyrain", 9, 30, -30)),
                       step(24, 12.0, six=("lightssnowshowersandthunder", 2.0, 14.6, 8.4)), step(30, 11.0))
    days, _ = met_norway.forecast(SHANGHAI, "UTC", "C", 7)
    assert days[0] == {"date": "2026-10-01", "condition": "cloudy", "high": 10, "low": 10, "rain": None, "rain_mm": 0.5}
    assert days[1] == {"date": "2026-10-02", "condition": "storm", "high": 15, "low": 8, "rain": None, "rain_mm": 2.0}


def test_the_nordic_chance_of_rain_is_kept_and_fahrenheit_is_converted(met):
    met[1][0] = answer(step(0, 10.0, six=("rain", 4, 20, 0, 61.7)))
    assert met_norway.forecast(SHANGHAI, "UTC", "F", 7)[0] == [
        {"date": "2026-10-01", "condition": "rain", "high": 68, "low": 32, "rain": 62, "rain_mm": 4}]


@pytest.mark.parametrize("symbol,word", [
    ("clearsky_day", "clear"), ("fair_night", "clear"), ("partlycloudy_polartwilight", "partly cloudy"),
    ("cloudy", "cloudy"), ("fog", "fog"), ("heavyrain", "rain"), ("rainshowers_day", "showers"),
    ("lightsleet", "snow"), ("heavysnowshowers_day", "snow"), ("rainandthunder", "storm")])
def test_every_kind_of_symbol_has_one_of_the_pages_words(symbol, word):
    assert met_norway.condition(symbol) == word


def test_a_days_word_is_its_most_severe_and_a_missing_symbol_says_nothing(met):
    bare = step(1, 9.0, one=("clearsky_day", 0))
    del bare["data"]["next_1_hours"]["summary"]
    met[1][0] = answer(step(0, 9.0, one=("clearsky_day", 0)), bare)
    assert met_norway.forecast(SHANGHAI, "UTC", "C", 7)[0][0]["condition"] == "clear"


@pytest.mark.parametrize("asked,name,country", [
    ("Sydney", "Sydney", "AU"), ("new york", "New York City", "US"), ("São Paulo", "São Paulo", "BR"),
    ("Sao Paulo", "São Paulo", "BR"), ("杭州", "Hangzhou", "CN"), ("Kiev", "Kyiv", "UA"), ("Qatar", "Qatar", "QA")])
def test_a_city_is_found_on_this_computer_the_largest_of_its_name(asked, name, country):
    found = cities.find(asked)
    assert (found["name"], found["country_code"]) == (name, country)


def test_coordinates_stand_in_for_a_place_the_list_lacks():
    assert cities.find("31.2345, -121.4") == {"name": "31.2345, -121.4", "latitude": 31.23, "longitude": -121.4,
                                              "country_code": "", "timezone": "America/Los_Angeles"}
    for wrong in ("Qwghlm", "95, 10", "10, 200"):
        with pytest.raises(PlaceNotFound):
            cities.find(wrong)


def test_a_new_notebook_asks_met_norway_for_a_city_and_sends_no_name(tmp_path, met):
    asked, _ = met
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", "Australia/Sydney"])
    assert weather.save(tmp_path, START, read_config(tmp_path)) == {"days": 1, "error": None}
    assert asked == [(met_norway.FORECAST, {"lat": -33.87, "lon": 151.21})]
    shown = weather.read(tmp_path)
    assert shown["source"] == "MET Norway" and shown["place"] == "Sydney"


def test_it_is_not_asked_again_before_the_time_it_gave(tmp_path, met):
    asked, answers = met
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", "Australia/Sydney"])
    config = read_config(tmp_path)
    weather.save(tmp_path, START, config)
    weather.save(tmp_path, START + timedelta(hours=6), config)
    assert len(asked) == 1 and weather.read(tmp_path)["read_at"] == "2026-10-01T00:00:00+00:00"
    weather.save(tmp_path, START + timedelta(hours=7), config)
    assert len(asked) == 2
    answers[0] = TimeoutError("timed out")
    later = weather.save(tmp_path, START + timedelta(hours=30), config)
    assert later["days"] == 1 and later["error"]["reason"] == "timeout", "the earlier forecast is kept"


def test_switching_provider_asks_at_once_and_keeps_the_city_already_found(tmp_path, met):
    asked, answers = met
    prepare(tmp_path)
    set_config(tmp_path, ["schedule.timezone", "Australia/Sydney"])
    weather.save(tmp_path, START, read_config(tmp_path))
    answers[0] = {"daily": {"time": ["2026-10-01"], "weather_code": [80], "temperature_2m_max": [20],
                            "temperature_2m_min": [12], "precipitation_probability_max": [70]}}
    set_config(tmp_path, ["weather.provider", "open-meteo"])
    weather.save(tmp_path, START, read_config(tmp_path))
    assert [url for url, _ in asked] == [met_norway.FORECAST, open_meteo.FORECAST], "the city's name was not sent"
    assert weather.read(tmp_path)["source"] == "Open-Meteo" and read_json(state_path(tmp_path, "weather.json"), {})["days"][0]["rain"] == 70


def test_a_notebook_from_before_the_choice_gets_the_default_and_a_wrong_name_is_refused(tmp_path):
    prepare(tmp_path)
    path = tmp_path / "config.yaml"
    path.write_text("\n".join(line for line in path.read_text().splitlines() if "met-norway" not in line) + "\n")
    assert read_config(tmp_path)["weather"]["provider"] == "met-norway"
    with pytest.raises(RemError, match="met-norway, open-meteo"):
        set_config(tmp_path, ["weather.provider", "accuweather"])


def test_the_request_names_the_project_and_nobody_else(monkeypatch):
    sent = {}
    monkeypatch.undo()

    def get(url, **kwargs):
        sent.update(kwargs)
        return httpx.Response(200, json={"properties": {}}, headers={"Expires": "soon"}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    assert fetch.get_json(met_norway.FORECAST, {"lat": 1, "lon": 2}) == {"properties": {}, "expires": "soon"}
    assert sent["headers"]["User-Agent"].startswith("connectonion/") and "@" not in sent["headers"]["User-Agent"]


def test_every_provider_states_its_terms_in_the_settings_help():
    from pathlib import Path
    import connectonion
    page = (Path(connectonion.__file__).parent / "cli/commands/rem_help.md").read_text(encoding="utf-8")
    for key, provider in PROVIDERS.items():
        assert f"{key}" in page and provider.TERMS and provider.NAME
    assert "non-commercial" in page and "commercial too" in page

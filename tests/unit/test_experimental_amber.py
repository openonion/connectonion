"""`co amber` (#4328), offline: an invented customer, in the shapes of Amber's OpenAPI file."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import amber, api
from connectonion.cli.main import app

runner = CliRunner()
NOW = datetime(2026, 12, 26, 9, 10, tzinfo=timezone.utc)  # 20:10 in Sydney, 19:10 in Brisbane
FIRST_END = datetime(2026, 12, 26, 9, 30, tzinfo=timezone.utc)


def interval(number, cents, channel="general", **more):
    """The half hour `number` steps from now. Amber's start is one second after the end of the one before."""
    end = FIRST_END + timedelta(minutes=30 * number)
    return {"type": "ForecastInterval" if number else "CurrentInterval", "duration": 30, "perKwh": cents, "channelType": channel,
            "startTime": f"{end - timedelta(minutes=30):%Y-%m-%dT%H:%M}:01Z", "endTime": f"{end:%Y-%m-%dT%H:%M}:00Z", "estimate": True,
            "renewables": 41.2, "spikeStatus": "none", "descriptor": "low", **more}


def used(day, kwh, cost, channel="general", quality="billable"):
    return {"type": "Usage", "date": day, "channelType": channel, "kwh": kwh, "cost": cost, "quality": quality}


@pytest.fixture
def server(monkeypatch):
    """server.sites, server.prices and server.usage are what Amber answers; server.asked lists the paths and their parameters."""
    class Server:
        sites, prices, usage, asked = [], [], [], []

    one = Server()
    one.sites, one.asked = [{"id": "HOME", "nmi": "3052282872", "network": "Ausgrid", "status": "active"}], []

    def send(method, url, params=None, headers=None, **_):
        path = httpx.URL(url).path.removeprefix("/v1/")
        one.asked.append((path, params))
        assert method == "GET" and headers["Authorization"] == "Bearer token"
        return httpx.Response(200, json=one.sites if path == "sites" else one.usage if path.endswith("usage") else one.prices)

    monkeypatch.setattr(httpx, "request", send)
    monkeypatch.setattr(amber, "now", lambda: NOW)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "token")
    return one


def run(*args):
    result = runner.invoke(app, ["amber", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    assert "3052282872" not in result.output  # the meter's number names a home
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["amber", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


@pytest.mark.parametrize("channel, cents, name, words", [
    ("general", 24.33, "buy", "you pay 24.3 cents for each kWh you use"),
    ("general", -3.2, "buy", "you are paid 3.2 cents for each kWh you use"),
    ("controlledLoad", 12.0, "controlled_load", "you pay 12.0 cents for each kWh you use"),
    ("feedIn", -10.0, "sell", "you are paid 10.0 cents for each kWh you sell"),
    ("feedIn", 2.0, "sell", "selling costs you 2.0 cents for each kWh: use the power or stop exporting")])
def test_the_sign_is_put_into_words(server, channel, cents, name, words):
    server.prices = [interval(0, cents, channel)]
    assert run("now")[name]["price"] == words


def test_now_says_until_when_and_whether_it_is_final(server):
    server.prices = [interval(0, 24.3), interval(0, -8, "feedIn", estimate=False)]
    answer = run("now")
    assert answer["buy"]["until"] == "2026-12-26T20:30:00+11:00" and answer["buy"]["final"] is False
    assert answer["sell"]["final"] is True and answer["renewables_percent"] == 41.2


def test_the_forecast_puts_both_prices_in_one_row_and_turns_the_selling_price_round(server):
    server.prices = [interval(0, 30), interval(1, 28), interval(0, -8, "feedIn"), interval(1, 1.5, "feedIn")]
    assert run("forecast", "--hours", "1")["half_hours"] == [
        {"from": "2026-12-26T20:00:00+11:00", "buy": 30, "sell": 8}, {"from": "2026-12-26T20:30:00+11:00", "buy": 28, "sell": -1.5}]


def test_ambers_own_forecast_comes_before_the_market_operators(server):
    server.prices = [interval(0, 30), interval(1, 99, advancedPrice={"low": 20, "predicted": 25, "high": 40}), interval(2, 99, advancedPrice=None)]
    assert [row["buy"] for row in run("forecast")["half_hours"]] == [30, 25, 99]


def test_cheapest_finds_the_unbroken_block_and_compares_it_with_now(server):
    server.prices = [interval(number, cents) for number, cents in enumerate([40, 40, 5, 60, 12, 10, 11, 40])]
    answer = run("cheapest", "--hours", "1.5", "--before", "07:00")
    assert (answer["start"], answer["end"]) == ("2026-12-26T22:00:00+11:00", "2026-12-26T23:30:00+11:00")
    assert answer["average"] == "you pay 11.0 cents for each kWh you use"
    assert answer["if_started_now"] == "you pay 30.6 cents for each kWh you use"  # 20 min at 40, 30 at 40, 30 at 5, 10 at 60


def test_cheapest_is_done_before_the_deadline(server):
    server.prices = [interval(number, cents) for number, cents in enumerate([40, 30, 35, 1, 1])]
    answer = run("cheapest", "--hours", "1", "--before", "21:30")
    assert answer["start"] == "2026-12-26T20:30:00+11:00" and answer["forecast_until"] == "2026-12-26T21:30:00+11:00"


def test_the_deadline_is_read_on_the_clock_of_the_home(server):
    server.sites[0]["network"] = "Energex"
    server.prices = [interval(number, 40 - number) for number in range(8)]
    assert run("cheapest", "--hours", "0.5", "--before", "20:30")["end"] == "2026-12-26T20:30:00+10:00"


def test_a_gap_in_the_forecast_is_not_free_power(server):
    server.prices = [interval(0, 40), interval(1, 40), interval(4, 30), interval(5, 30)]
    answer = run("cheapest", "--hours", "1", "--before", "07:00")
    assert answer["start"] == "2026-12-26T22:00:00+11:00" and answer["average"].startswith("you pay 30.0")


def test_the_best_hours_to_sell_are_those_that_pay_most(server):
    server.prices = [interval(number, 1) for number in range(5)] + [
        interval(number, cents, "feedIn", advancedPrice={"low": cents - 5, "predicted": cents, "high": cents + 2})
        for number, cents in enumerate([-5, -5, -30, -30, 2])]
    answer = run("cheapest", "--hours", "1", "--before", "07:00", "--sell")
    assert answer["start"] == "2026-12-26T21:00:00+11:00" and answer["average"] == "you are paid 30.0 cents for each kWh you sell"
    assert answer["between"] == [28.0, 35.0]


def test_no_solar_and_no_forecast_say_so(server):
    server.prices = [interval(0, 30)]
    assert "without solar" in failure("cheapest", "--hours", "1", "--before", "07:00", "--sell")
    assert "co amber forecast" in failure("cheapest", "--hours", "3", "--before", "07:00")


def test_usage_is_read_a_week_at_a_time_and_added_up(server):
    server.usage = [used("2026-12-10", 0.5, 15), used("2026-12-10", 0.25, 5, quality="estimated"), used("2026-12-10", -2, -16.5, "feedIn")]
    answer = run("usage", "--from", "2026-12-10", "--to", "2026-12-18")
    assert [params for path, params in server.asked if path.endswith("usage")] == [
        {"startDate": "2026-12-10", "endDate": "2026-12-16"}, {"startDate": "2026-12-17", "endDate": "2026-12-18"}]
    assert answer["total"] == {"buy": {"kwh": 1.5, "cost_dollars": 0.4}, "sell": {"kwh": 4, "earned_dollars": 0.33}}
    assert answer["days"][0]["buy"]["estimated"] is True


@pytest.mark.parametrize("args", [["--from", "2026-12-26"], ["--from", "2026-12-20", "--to", "2026-12-19"], ["--from", "2026-01-01"]])
def test_days_that_amber_cannot_have_are_refused(server, args):
    assert "Next:" in failure("usage", *args) and [path for path, _ in server.asked] == ["sites"]


@pytest.mark.parametrize("before", ["7am", "tomorrow", "20:15", "2026-12-20", "2027-02-01T07:00"])
def test_a_deadline_that_cannot_work_is_refused(server, before):
    assert "Next:" in failure("cheapest", "--hours", "1", "--before", before) and [path for path, _ in server.asked] == ["sites"]


def test_two_homes_need_a_choice_and_an_old_one_does_not_count(server):
    server.prices = [interval(0, 30)]
    server.sites = [*server.sites, {"id": "OLD", "network": "Jemena", "status": "closed"}]
    assert run("now")["buy"]
    server.sites = [*server.sites, {"id": "BEACH", "network": "Endeavour", "status": "active"}]
    assert "HOME (Ausgrid), BEACH (Endeavour)" in failure("now") and run("now", "--site", "BEACH")["buy"]
    server.sites = []
    assert "no active site" in failure("now")

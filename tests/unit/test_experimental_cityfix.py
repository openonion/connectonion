"""`co cityfix` (#4402), offline: an invented city that speaks Open311 GeoReport v2."""

import json
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
LAMP = {"service_code": "2.6.1", "service_name": "Leuchtmittel defekt", "metadata": "false", "description": "<p>Two weeks.</p>"}
CLOCK = {"service_code": "Beleuchtung/Uhren", "service_name": "Uhren", "metadata": True}
QUESTION = {"code": "PLACE", "required": True, "description": "Where?", "values": [{"key": "park", "name": "In a park"}]}
REPORT = ["report", "--city", "cologne", "--type", "2.6.1", "--text", "The lamp is dark.", "--at", "50.94,6.96"]


@pytest.fixture
def city(monkeypatch):
    """answers maps (method, last part of the path) to what the city says; calls holds what it was asked."""
    city = SimpleNamespace(calls=[], keys={"OPEN311_KEY_SAGS_UNS_STADT_KOELN_DE": "geheim"}, answers={
        ("GET", "services"): [LAMP, CLOCK], ("GET", "requests"): [],
        ("GET", "Beleuchtung%2FUhren"): {"service_code": "x", "attributes": [QUESTION]},
        ("POST", "requests"): [{"service_request_id": "7-2026", "service_notice": "Danke."}],
        ("GET", "7-2026"): [{"service_request_id": "7-2026", "status": "open"}],
    })

    def respond(method, url, **kwargs):
        city.calls.append((method, url, kwargs))
        answer = city.answers[(method, url.rsplit("/", 1)[1].removesuffix(".json"))]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: city.keys.get(name))
    return city


def run(*args):
    return runner.invoke(app, ["cityfix", *map(str, args)])


def ok(*args):
    result = run(*args)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args) -> str:
    result = run(*args)
    assert isinstance(result.exception, api.ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_types_come_in_the_citys_words_without_markup(city):
    seen = ok("services", "--city", "Cologne", "--search", "leuchtm")
    assert seen["types"] == 2 and seen["shown"] == [
        {"type": "2.6.1", "name": "Leuchtmittel defekt", "group": None, "about": "Two weeks."}]
    assert city.calls[0][2]["params"] == {"jurisdiction_id": "stadt-koeln.de"}


def test_a_preview_sends_nothing_and_shows_what_the_city_says(city):
    seen = ok(*REPORT, "--first-name", "Ada")
    assert seen["target"]["city_says"] == LAMP["description"] and seen["body"]["first_name"] == "Ada"
    assert "emergency number" in seen["note"]
    assert {call[0] for call in city.calls} == {"GET"}


def test_yes_sends_one_report_with_that_citys_key(city):
    seen = ok(*REPORT, "--yes")
    posted = [call[2]["data"] for call in city.calls if call[0] == "POST"]
    assert posted == [{"service_code": "2.6.1", "lat": 50.94, "long": 6.96, "description": "The lamp is dark.",
                       "api_key": "geheim", "jurisdiction_id": "stadt-koeln.de"}]
    assert seen["id"] == "7-2026" and "geheim" not in json.dumps(seen)


def test_another_city_never_gets_the_key_of_this_one(city):
    args = [arg if arg != "cologne" else "https://other.example/open311/v2" for arg in REPORT]
    assert "OPEN311_KEY_OTHER_EXAMPLE is missing" in refused(*args, "--yes")
    assert not any(call[0] == "POST" for call in city.calls)


def test_a_report_nearby_is_shown_and_one_far_away_is_not(city):
    near = {"service_request_id": "1", "status": "open", "lat": "50.9402", "long": "6.96"}
    city.answers[("GET", "requests")] = [near, {**near, "service_request_id": "2", "lat": 50.95},
                                         {**near, "service_request_id": "3", "status": "closed"}, {"lat": None}]
    seen = ok(*REPORT)["target"]["already_reported"]
    assert [one["id"] for one in seen["open_within_100_m"]] == ["1"] and seen["checked"] == 4


def test_a_city_that_hides_its_reports_does_not_stop_the_preview(city):
    city.answers[("GET", "requests")] = httpx.Response(403, json=[])
    assert "may be reported already" in ok(*REPORT)["target"]["already_reported"]["note"]


def test_the_position_is_read_from_the_photo(city, tmp_path):
    exif = Image.Exif()
    exif[0x8825] = {1: "S", 2: (33.0, 52.0, 12.0), 3: "E", 4: (151.0, 12.0, 36.0)}
    Image.new("RGB", (9, 9)).save(tmp_path / "lamp.jpg", exif=exif)
    seen = ok("report", tmp_path / "lamp.jpg", *REPORT[1:-2])
    assert (seen["body"]["lat"], seen["body"]["long"]) == (-33.87, 151.21)
    assert seen["target"]["position_from"] == "the photo" and "not sent" in seen["note"]
    Image.new("RGB", (9, 9)).save(tmp_path / "bare.jpg")
    assert "add --at" in refused("report", tmp_path / "bare.jpg", *REPORT[1:-2])
    assert "add --at" in refused(*REPORT[:-2])


@pytest.mark.parametrize("at", ["151.21,-33.87", "here", "0,0", "nan,5", "1"])
def test_a_position_that_is_none_is_refused_before_anything_is_asked(city, at):
    refused(*REPORT[:-1], at)
    assert city.calls == []


def test_the_citys_questions_are_listed_with_their_choices_and_then_answered(city):
    args = [arg if arg != "2.6.1" else "Beleuchtung/Uhren" for arg in REPORT]
    assert "PLACE: Where? [park (In a park)]" in refused(*args)
    assert ok(*args, "--answer", "PLACE=park")["body"]["attribute[PLACE]"] == "park"
    assert "no question COLOUR" in refused(*args, "--answer", "PLACE=park", "--answer", "COLOUR=red")


def test_a_type_the_city_does_not_take_is_refused(city):
    assert "no reports of type streetlight; it has 2 types" in refused(*[a if a != "2.6.1" else "streetlight" for a in REPORT])


def test_the_reason_a_city_gives_reaches_the_reader(city):
    city.answers[("POST", "requests")] = httpx.Response(400, json=[{"code": 400, "description": "You must provide contact"}])
    assert "You must provide contact" in refused(*REPORT, "--yes")


def test_a_token_is_followed_to_the_report(city):
    city.answers[("POST", "requests")] = [{"token": "tok"}]
    assert ok(*REPORT, "--yes")["next"] == "co cityfix status tok --city cologne --token"
    city.answers[("GET", "tok")] = [{"token": "tok", "service_request_id": None}]
    assert "not numbered this report yet" in refused("status", "tok", "--city", "cologne", "--token")
    city.answers[("GET", "tok")] = [{"token": "tok", "service_request_id": "7-2026"}]
    assert ok("status", "tok", "--city", "cologne", "--token")["status"] == "open"


@pytest.mark.parametrize("answer", [httpx.Response(200, text="<services/>"), httpx.Response(200, json=["x"])])
def test_xml_or_something_else_is_one_line(city, answer):
    city.answers[("GET", "services")] = answer
    assert "did not answer with Open311 JSON" in refused("services", "--city", "cologne")


@pytest.mark.parametrize("name", ["sydney", "http://city.example/v2", "https://me:pw@city.example/v2"])
def test_only_a_known_city_or_an_https_address_is_asked(city, name):
    assert "No city called" in refused("services", "--city", name)
    assert city.calls == []

"""`co dji` (#4222), offline: FlightHub 2 is a stand-in with invented flights, and the traps that DJI documents."""

import json
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, dji
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
SITE = ("--project", "93df839d-0000")
FLIGHT = "1f0c6c3a-0000"
KEY = "org-secret-key"
PICTURES = {"https://store.example.com/1?sig=x": b"first", "https://store.example.com/2?sig=x": b"second"}


def media(number, name="DJI_0001", kind="image", suffix=".jpeg", **more):
    url = f"https://store.example.com/{number}?sig=x"
    return {"uuid": f"m{number}", "name": name, "file_type": kind, "suffix": suffix, "size": len(PICTURES.get(url, b"")),
            "original_url": url, "create_at": "2026-12-25T10:00:00+08:00", **more}


@pytest.fixture
def hub(monkeypatch):
    fake = SimpleNamespace(sent=[], fetched=[], status=200, answer=None, pictures=dict(PICTURES), lists={
        "project": [{"uuid": "93df839d-0000", "name": "Bridge", "introduction": "", "org_uuid": "o"}],
        "project/device": [{"gateway": {"sn": "DOCK00001", "callsign": "North", "device_model": {"name": "Dock", "class": "airport"},
                                        "device_online_status": True}, "drone": {"sn": "DRONE0001"}, "dock": None}],
        "wayline": [{"id": "a", "name": "old", "update_time": 1}, {"id": "b", "name": "new", "update_time": 2}],
        "flight-task/list": [{"uuid": FLIGHT, "name": "Pier", "status": "success", "current_waypoint_index": 3, "total_waypoints": 9,
                              "exceptions": [{"message": "strong wind"}]}],
        f"flight-task/{FLIGHT}/media": [media(1), media(2, "DJI_0002"), media(3, "DJI_0003", "video", ".mp4")]}, total=None)

    def answer(method, url, **more):
        path = url.partition("/openapi/v2.0/")[2]
        fake.sent.append((path, more["params"], more["headers"]))
        body = fake.answer or {"code": 0, "message": "OK", "data": {"list": fake.lists[path], "pagination": {"total": fake.total}}}
        return httpx.Response(fake.status, json=body, request=httpx.Request(method, url))

    @contextmanager
    def stream(method, url, **more):
        assert KEY not in str(more)
        fake.fetched.append(url)
        yield httpx.Response(200, content=fake.pictures[url], request=httpx.Request(method, url))

    monkeypatch.setattr(api.httpx, "request", answer)
    monkeypatch.setattr(dji.httpx, "stream", stream)
    monkeypatch.setenv("DJI_FLIGHTHUB_KEY", KEY)
    monkeypatch.setenv("DJI_FLIGHTHUB_URL", "https://es-flight-api-us.djigate.com")
    return fake


def ask(*words):
    result = runner.invoke(app, ["dji", *map(str, words)])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["dji", *map(str, words)])
    assert isinstance(result.exception, ExperimentError), result.output
    assert KEY not in str(result.exception)
    return str(result.exception)


def test_projects_gives_the_id_that_the_others_need(hub):
    assert ask("projects")["projects"] == [{"id": "93df839d-0000", "name": "Bridge", "about": ""}]
    assert "X-Project-Uuid" not in hub.sent[0][2]


def test_a_dock_and_its_drone_are_two_rows(hub):
    assert [one["serial"] for one in ask("devices", *SITE)["devices"]] == ["DOCK00001", "DRONE0001"]


def test_the_last_changed_route_comes_first(hub):
    assert [one["name"] for one in ask("routes", *SITE)["routes"]] == ["new", "old"]


def test_flights_names_every_device_because_dji_answers_nothing_without(hub):
    row = ask("flights", *SITE)["flights"][0]
    assert hub.sent[-1][1]["sn"] == "DOCK00001,DRONE0001" and hub.sent[-1][2]["X-Project-Uuid"] == "93df839d-0000"
    assert row["waypoints"] == "3 of 9" and row["problems"] == ["strong wind"]


def test_a_day_is_whole_and_in_seconds(hub):
    ask("flights", *SITE, "--since", "2026-12-01", "--until", "2026-12-01", "--device", "DOCK00001")
    asked = hub.sent[-1][1]
    assert asked["begin_at"] == datetime(2026, 12, 1).astimezone().timestamp() and asked["end_at"] - asked["begin_at"] == 86_399
    assert [path for path, _, _ in hub.sent] == ["flight-task/list"]


def test_more_flights_than_dji_sends_is_said(hub):
    hub.total = 130
    found = ask("flights", *SITE)
    assert found["in_all"] == 130 and "fewer days" in found["note"]


@pytest.mark.parametrize("empty", ["project/device", "flight-task/list"])
def test_null_in_place_of_a_list_is_nothing(hub, empty):
    hub.lists[empty] = None
    assert ask("flights", *SITE) == {"flights": [], "in_all": 0}


@pytest.mark.parametrize("words", [("--since", "yesterday"), ("--since", "2026-13-01"), ("--since", "2026-12-02", "--until", "2026-12-01"),
                                   ("--since", "0d")])
def test_a_time_that_is_none_is_refused_before_anything_is_asked(hub, words):
    assert "Next: " in refused("flights", *SITE, *words) and hub.sent == []


def test_photos_are_only_listed_without_a_folder(hub):
    found = ask("photos", FLIGHT, *SITE)
    assert [one["name"] for one in found["files"]] == ["DJI_0001.jpeg", "DJI_0002.jpeg"] and found["found"] == {"image": 2, "video": 1}
    assert hub.fetched == []


def test_photos_are_saved_and_a_second_run_fetches_none(hub, tmp_path):
    assert ask("photos", FLIGHT, *SITE, "--out", tmp_path / "site")["saved"] == ["DJI_0001.jpeg", "DJI_0002.jpeg"]
    assert (tmp_path / "site" / "DJI_0002.jpeg").read_bytes() == b"second"
    again = ask("photos", FLIGHT, *SITE, "--out", tmp_path / "site")
    assert again["saved"] == [] and again["already_there"] == 2 and len(hub.fetched) == 2


@pytest.mark.parametrize("arrives", [b"sec", b"second and more"])
def test_a_file_of_another_size_is_not_kept(hub, tmp_path, arrives):
    hub.pictures["https://store.example.com/2?sig=x"] = arrives
    assert "did not arrive whole" in refused("photos", FLIGHT, *SITE, "--out", tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["DJI_0001.jpeg"]


def test_two_photos_of_one_name_are_both_kept(hub, tmp_path):
    hub.lists[f"flight-task/{FLIGHT}/media"] = [media(1), media(2)]
    assert ask("photos", FLIGHT, *SITE, "--out", tmp_path)["saved"] == ["DJI_0001.jpeg", "m2_DJI_0001.jpeg"]


def test_a_name_cannot_leave_the_folder(hub, tmp_path):
    hub.lists[f"flight-task/{FLIGHT}/media"] = [media(1, "../../a")]
    assert ask("photos", FLIGHT, *SITE, "--out", tmp_path / "site")["saved"] == [".._.._a.jpeg"]


def test_my_own_file_is_not_replaced(hub, tmp_path):
    (tmp_path / "DJI_0001.jpeg").write_bytes(b"mine, longer")
    assert "is another file of that name" in refused("photos", FLIGHT, *SITE, "--out", tmp_path) and hub.fetched == []


@pytest.mark.parametrize("url", ["http://store.example.com/1", "https://192.168.1.1/1", "https://router/1", "file:///etc/hosts", None])
def test_an_address_in_the_home_network_or_without_https_is_not_followed(hub, tmp_path, url):
    hub.lists[f"flight-task/{FLIGHT}/media"] = [media(1, original_url=url)]
    assert "inside this network or without https" in refused("photos", FLIGHT, *SITE, "--out", tmp_path) and hub.fetched == []


def test_a_flight_by_hand_is_named_as_a_reason(hub):
    hub.answer = {"code": 219021, "message": "not found", "data": None}
    assert "flew it by hand" in refused("photos", FLIGHT, *SITE)


@pytest.mark.parametrize("answer", [{"code": 200101, "message": "bad"}, ["x"], {"code": 0, "data": "x"}])
def test_a_refusal_inside_http_200_is_an_error(hub, answer):
    hub.answer = answer
    assert refused("projects").startswith("FlightHub 2 answered: ")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_says_where_to_find_it(hub, status):
    hub.status, hub.answer = status, {"code": 1}
    assert "Organization Settings" in refused("projects")


def test_missing_settings_say_what_to_do(hub, monkeypatch):
    monkeypatch.delenv("DJI_FLIGHTHUB_URL")
    assert "Next: co env set DJI_FLIGHTHUB_URL" in refused("projects")
    monkeypatch.delenv("DJI_FLIGHTHUB_KEY")
    assert "My Organization" in refused("projects") and hub.sent == []


def test_an_id_cannot_change_the_address(hub):
    assert "is not an ID" in refused("photos", "../../project", *SITE) and hub.sent == []

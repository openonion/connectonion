"""`co warnings` (#4365), offline: an official list that cannot be read, or is old, must never look like no warnings."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import warnings as module
from connectonion.cli.main import app

runner = CliRunner()
SYDNEY = timezone(timedelta(hours=11))
HOME = ["--lat", "-33.0", "--lon", "150.0"]
SQUARE = "-33.1,150.1 -33.1,150.2 -33.2,150.2 -33.2,150.1 -33.1,150.1"


def entry(number, headline="GUM RD, SAMPLE", level="Advice", point="-33.0,150.1 0", polygon="", size="2 ha",
          kind="Alert", sent="2026-12-26T09:00:00+11:00", expires="2026-12-27T09:00:00+11:00"):
    drawn = f"<polygon>{polygon}</polygon>" if polygon else ""
    return f"""<contentObject><xmlContent><embeddedXMLContent><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
      <identifier>{sent}:{number}</identifier><sent>{sent}</sent><status>Actual</status>
      <msgType>{kind}</msgType><info><event>Bush Fire</event><severity>Moderate</severity>
      <expires>{expires}</expires><headline>{headline}</headline><description>LEVEL: {level} &lt;br /&gt;SIZE: {size}</description>
      <instruction>Stay up to date</instruction><web>https://www.rfs.nsw.gov.au/fire-information/fires-near-me</web>
      <parameter><valueName>AlertLevel</valueName><value>{level}</value></parameter>
      <parameter><valueName>Status</valueName><value>Under control</value></parameter>
      <parameter><valueName>Fireground</valueName><value>{size}</value></parameter>
      <area><areaDesc>Sample</areaDesc>{drawn}<circle>{point}</circle></area></info></alert>
      </embeddedXMLContent></xmlContent></contentObject>"""


def feed(*entries, minutes_old=5):
    written = datetime.now(SYDNEY) - timedelta(minutes=minutes_old)
    return ('<?xml version="1.0" encoding="utf-8"?><EDXLDistribution xmlns="urn:oasis:names:tc:emergency:EDXL:DE:1.0">'
            f'<dateTimeSent>{written.isoformat()}</dateTimeSent>{"".join(entries)}</EDXLDistribution>')


@pytest.fixture
def rfs(monkeypatch, tmp_path):
    """The Rural Fire Service: rfs.fire and rfs.alert are what it answers. The alert list is old, as it is when quiet."""
    rfs = SimpleNamespace(fire=feed(entry(1)), alert=feed(minutes_old=4000))

    def respond(method, url, **kwargs):
        answer = rfs.fire if url == module.FEEDS["fire"] else rfs.alert
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, content=answer.encode("utf-8-sig"))

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    return rfs


def run(*args):
    return runner.invoke(app, ["warnings", *map(str, args)])


def warnings(*args):
    result = run(*args)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def near_home():
    return warnings("now")["places"][0]["warnings"]


def watched(monkeypatch, looks):
    """What watch prints when each of these functions runs between two looks."""
    left = iter(looks)

    def sleep(_):
        change = next(left, None)
        if change is None:
            raise KeyboardInterrupt
        change()

    monkeypatch.setattr(module.time, "sleep", sleep)
    return [json.loads(line) for line in run("watch").stdout.splitlines() if line.startswith("{")]


def test_a_warning_comes_in_the_official_words_with_its_source_and_times(rfs):
    warnings("add", "Mum", *HOME)
    answer = warnings("now")
    one = answer["places"][0]["warnings"][0]
    assert (one["level"], one["official_advice"], one["distance_km"]) == ("Advice", "Stay up to date", 9.3)
    assert "NSW Rural Fire Service" in answer["source"] and "call 000" in answer["important"]
    assert answer["read_at"] and set(answer["source_updated"]) == {"fire", "alert"}


def test_an_empty_list_is_never_called_safe(rfs):
    rfs.fire = feed()
    warnings("add", "Mum", *HOME)
    assert "does not mean it is safe" in warnings("now")["places"][0]["note"]


@pytest.mark.parametrize("broken", [
    httpx.ConnectError("no route"), httpx.ReadTimeout("slow"), httpx.Response(503), httpx.Response(301), "",
    "<html>Maintenance</html>", "<html><p>Maintenance</html>", feed(entry(1, point="nowhere 0")),
    feed(entry(1)).replace("identifier>", "number>"), feed(entry(1)).replace("<info>", "<other>").replace("</info>", "</other>"),
    feed("<contentObject><xmlContent/></contentObject>"), feed().replace("+11:00", ""), feed(entry(1), minutes_old=91),
    feed(entry(1), minutes_old=-120)])
def test_a_list_that_cannot_be_read_or_is_old_is_an_error_and_not_an_empty_answer(rfs, broken):
    warnings("add", "Mum", *HOME)
    warnings("now")
    rfs.fire = broken
    result = run("now")
    assert result.exit_code != 0 and '"warnings"' not in result.stdout
    assert "can't see" in str(result.exception) and "does not mean that there are none" in str(result.exception)
    assert "last good look was at 20" in str(result.exception)


def test_unreadable_alert_areas_are_an_error_too(rfs):
    warnings("add", "Mum", *HOME)
    rfs.alert = ""
    assert "never" in str(run("now").exception)


def test_the_distance_is_to_the_nearest_edge_or_point_and_zero_inside(rfs):
    rfs.fire = feed(entry(1, point="-34.5,150.0 0", polygon=SQUARE), entry(2, point="-33.0,150.05 0", polygon=SQUARE))
    warnings("add", "Mum", *HOME, "--km", 20)
    assert [(one["id"], one["distance_km"]) for one in near_home()] == [("fire/2", 4.7), ("fire/1", 14.5)]
    warnings("add", "Mum", "--lat", -33.15, "--lon", 150.15, "--km", 1)
    assert [one["distance_km"] for one in near_home()] == [0, 0]


def test_a_fire_without_a_known_place_is_always_listed(rfs):
    rfs.fire = feed(entry(1, "CREEK (Unmapped Incident)", point="-29.0,142.0 0"), entry(2, point=""), entry(3, point="0,0 0"),
                    entry(4, point="nan,nan 0"), entry(5, point="-29.0,142.0 0"))
    warnings("add", "Mum", *HOME)
    assert {one["id"]: one["distance_km"] for one in near_home()} == {f"fire/{n}": None for n in (1, 2, 3, 4)}


def test_the_radius_of_a_circle_counts(rfs):
    rfs.fire = feed(entry(1, point="-34.0,150.0 100"))
    warnings("add", "Mum", *HOME)
    assert near_home()[0]["distance_km"] == 10.6


def test_the_highest_level_comes_first_and_an_unknown_level_is_not_put_last(rfs):
    rfs.fire = feed(entry(1), entry(2, level="Watch and Act", point="-33.0,150.2 0"), entry(3, level="Not Applicable"))
    rfs.alert = feed(entry(4, level="Leave Now"), minutes_old=4000)
    warnings("add", "Mum", *HOME)
    assert [one["id"] for one in near_home()] == ["alert/4", "fire/2", "fire/1", "fire/3"]


def test_watch_tells_what_is_new_changed_and_gone_once(rfs, monkeypatch):
    warnings("add", "Mum", *HOME)

    def change():
        rfs.fire = feed(entry(1, level="Emergency Warning", size="900 ha"), entry(2, "NEW RD, SAMPLE"))

    def quiet():  # the source rewrites its list with new times and nothing else
        rfs.fire = feed(entry(1, level="Emergency Warning", size="900 ha", sent="2026-12-26T11:00:00+11:00",
                              expires="2026-12-27T11:00:00+11:00"), entry(2, "NEW RD, SAMPLE"))

    def end():
        rfs.fire = feed(entry(1, level="Emergency Warning", size="900 ha"))

    told = watched(monkeypatch, [change, quiet, end])
    assert [(one["what"], one.get("warning", {}).get("id")) for one in told] == [
        ("can see the warnings", None), ("new", "fire/1"), ("new", "fire/2"), ("changed", "fire/1"),
        ("no longer listed near here", "fire/2")]
    assert told[3]["was"] == {"level": "Advice", "size": "2 ha"}
    assert "does not mean the danger is over" in told[4]["note"]


def test_watch_tells_that_a_warning_was_cancelled(rfs, monkeypatch):
    warnings("add", "Mum", *HOME)

    def cancel():
        rfs.fire = feed(entry(1, kind="Cancel"))

    told = watched(monkeypatch, [cancel])[-1]
    assert (told["what"], told["warning"]["message"], told["was"]) == ("changed", "Actual, Cancel", {"message": "Actual, Alert"})


def test_watch_says_at_every_look_that_it_cannot_see_and_then_goes_on(rfs, monkeypatch):
    warnings("add", "Mum", *HOME)
    good = rfs.fire

    def off():
        rfs.fire = httpx.ConnectError("no route")

    def on():
        rfs.fire = good

    told = [one["what"] for one in watched(monkeypatch, [off, off, on])]
    assert told == ["can see the warnings", "new", "cannot see", "cannot see", "can see the warnings"]


def test_show_prints_the_whole_official_text(rfs):
    text = warnings("show", "fire/1")["official_text"]
    assert "description: LEVEL: Advice \nSIZE: 2 ha" in text and "instruction: Stay up to date" in text
    assert "does not mean the danger is over" in str(run("show", "fire/9").exception)


@pytest.mark.parametrize("place, said", [
    (["--lat", "-37.81", "--lon", "144.96"], "not in New South Wales"), ([], "--at"), (["--lat", "-33"], "--at"),
    (["--at", "Sample", *HOME], "--at")])
def test_a_place_that_cannot_be_watched_is_refused_and_not_kept(rfs, place, said):
    assert said in str(run("add", "Mum", *place).exception)
    assert "No place is watched" in str(run("now").exception)


@pytest.mark.parametrize("lat, lon", [(-36.38, 145.40), (-36.36, 146.32), (-28.21, 152.03), (-28.58, 148.23), (-35.28, 149.13)])
def test_a_town_over_the_border_is_refused_and_does_not_look_quiet(rfs, lat, lon):  # Shepparton, Wangaratta, Warwick, Dirranbandi, Canberra
    assert "not in New South Wales" in str(run("add", "Mum", "--lat", lat, "--lon", lon).exception)


@pytest.mark.parametrize("lat, lon", [(-33.87, 151.21), (-31.95, 141.47), (-29.43, 142.01), (-28.18, 153.55), (-37.06, 149.90),
                                      (-36.08, 146.92), (-35.53, 144.95), (-29.05, 152.02), (-37.04, 148.94), (-28.60, 150.36),
                                      (-34.11, 141.92), (-35.35, 149.23), (-36.22, 148.13), (-35.81, 145.57), (-28.64, 153.61)])
def test_towns_at_every_edge_of_the_state_are_taken(rfs, lat, lon):
    assert warnings("add", "Mum", "--lat", lat, "--lon", lon)["lat"] == lat


def test_a_place_added_while_watching_is_watched_too(rfs, monkeypatch):
    warnings("add", "Mum", *HOME)
    told = watched(monkeypatch, [lambda: warnings("add", "Work", *HOME), lambda: warnings("rm", "Mum")])
    assert [(one["what"], one.get("place")) for one in told] == [("can see the warnings", None), ("new", "Mum"), ("new", "Work")]


def test_a_place_can_be_changed_and_forgotten(rfs):
    warnings("add", "Mum", *HOME)
    assert warnings("add", "Mum", *HOME, "--km", 5)["km"] == 5
    assert near_home() == []
    assert warnings("rm", "Mum")["places"] == {}
    assert "is not on the list" in str(run("rm", "Mum").exception)

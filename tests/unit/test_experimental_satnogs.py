"""`co satnogs` (#4310), offline: recordings of satellites, and passes worked out from orbits.

The rows are cut from what SatNOGS answered on 2026-12-26; stations and orbits too.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, satnogs
from connectonion.cli.main import app

runner = CliRunner()
SYDNEY = ["--lat", "-33.87", "--lon", "151.21"]
FILES = "https://files.example/data_obs"
ISS = ("0 ISS (ZARYA)", "1 25544U 98067A   26358.73547471  .00006471  00000-0  12131-3 0  9991",
       "2 25544  51.6325  76.9731 0006649 163.5751 196.5455 15.49982212601296", 25544)
METEOR = ("0 METEOR M2-4", "1 59051U 24039A   26357.19117347 -.00000032  00000-0  53053-5 0  9991",
          "2 59051  98.7301 314.3654 0006936 352.2989   7.8081 14.22446726146135", 59051)


def ago(**when):
    return f"{datetime.now(timezone.utc) - timedelta(**when):%Y-%m-%dT%H:%M:%SZ}"


def seen(id, satellite, station=5389, **more):
    return {"id": id, "tle0": f"0 {satellite}", "start": ago(hours=3), "end": ago(hours=2), "ground_station": station,
            "station_name": "STH_CBR_TRACKER", "status": "good", "max_altitude": 50.4, "transmitter_description": "Telemetry",
            "payload": f"{FILES}/{id}/sound_{id}.ogg", "waterfall": f"{FILES}/{id}/waterfall_{id}.png", "archive_url": None,
            "waterfall_status": "unknown", "demoddata": [], **more}


def files(*names):
    return [{"payload_demod": f"{FILES}/{name}"} for name in names]


@pytest.fixture
def sky(monkeypatch, tmp_path):
    """SatNOGS, with answers a test can replace. sky.calls holds (path, params) of what was asked."""
    stations = [{"id": 5389, "name": "STH_CBR_TRACKER", "lat": -35.2511, "lng": 149.814, "last_seen": ago(minutes=5)},
                {"id": 4330, "name": "I LOVE BALI", "lat": -8.7456, "lng": 115.1605, "last_seen": ago(minutes=5)},
                {"id": 1, "name": "Silent", "lat": -33.8, "lng": 151.2, "last_seen": ago(days=9)},
                {"id": 2, "name": "Never connected", "lat": -33.8, "lng": 151.2, "last_seen": None}]
    orbits = [dict(zip(("tle0", "tle1", "tle2", "norad_cat_id"), one)) for one in (ISS, METEOR)]
    sky = SimpleNamespace(calls=[], rows=[], broken=(), stations=stations, orbits=orbits)

    def respond(method, url, params=None, **kwargs):
        sky.calls.append((httpx.URL(url).path, params))
        last = url.rstrip("/").split("/")[-1]
        if last in sky.broken:
            return httpx.Response(404)
        if last in ("stations", "tle"):
            return httpx.Response(200, json=sky.stations if last == "stations" else sky.orbits)
        if last == "observations":
            return httpx.Response(200, json=sky.rows)
        if last.isdigit():
            return httpx.Response(200, json=next(row for row in sky.rows if row["id"] == int(last)))
        return httpx.Response(200, content=last.encode())

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    return sky


def run(*args):
    result = runner.invoke(app, ["satnogs", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["satnogs", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_voices_and_pictures_come_before_a_higher_pass(sky):
    sky.rows = [seen(1, "FUNCUBE 1", max_altitude=83.4, demoddata=files("a_g0", "b_g0")),
                seen(2, "OBJECT B", max_altitude=89),
                seen(3, "METEOR M2-4", payload=None, demoddata=files("clouds.png")),
                seen(4, "ISS (ZARYA)", transmitter_description="Mode V/U FM - Voice Repeater", waterfall_status="with-signal")]
    found = run("heard", *SYDNEY)["recordings"]
    assert [one["satellite"] for one in found] == ["ISS (ZARYA)", "METEOR M2-4", "FUNCUBE 1", "OBJECT B"]


def test_a_recording_says_what_it_holds(sky):
    sky.rows = [seen(3, "METEOR M2-4", payload=None, demoddata=files("clouds.png", "frame_g0"))]
    answer = run("heard", *SYDNEY)
    [one] = answer["recordings"]
    assert (one["sound"], one["pictures"], one["data_frames"], one["signal_confirmed"]) == (False, 1, 1, True)
    assert (one["station"], one["km"]) == ("STH_CBR_TRACKER", 200)
    assert "CC BY-SA" in answer["source"]


def test_only_stations_that_are_alive_and_near_are_asked(sky):
    assert run("heard", *SYDNEY)["stations_asked"] == [{"name": "STH_CBR_TRACKER", "km": 200}]
    [asked] = [params for path, params in sky.calls if path.endswith("/observations/")]
    assert (asked["ground_station"], asked["status"]) == (5389, "good")
    assert asked["start"] < asked["end"] <= ago()


def test_all_asks_for_every_rating(sky):
    run("heard", *SYDNEY, "--all")
    assert "status" not in sky.calls[-1][1]


def test_a_filter_that_the_server_ignored_lets_nothing_foreign_in(sky):
    sky.rows = [seen(1, "UWE-3", station=6)]
    assert run("heard", *SYDNEY)["recordings"] == []


def test_no_station_nearby_says_how_far_the_closest_is(sky):
    said = failure("heard", "--lat", "-31.95", "--lon", "115.86", "--km", "300")
    assert "I LOVE BALI, 2581 km away" in said and "--km 2582" in said


def test_the_station_list_is_read_once_a_day_and_all_its_pages(sky, monkeypatch):
    pages = iter([httpx.Response(200, json=sky.stations[:1], headers={"link": '<https://x.example/?cursor=abc&format=json>; rel="next"'}),
                  httpx.Response(200, json=sky.stations[1:])])
    asked = []
    monkeypatch.setattr(satnogs, "_ask", lambda url, **params: asked.append(params) or next(pages))
    first = satnogs._daily("stations", "https://x.example/")
    assert first == satnogs._daily("stations", "https://x.example/") == sky.stations
    assert asked == [{"format": "json"}, {"cursor": "abc", "format": "json"}]


def test_get_writes_the_files_and_the_credit(sky, tmp_path):
    sky.rows = [seen(7, "METEOR M2-4", demoddata=files("a_g0", "b_g0", "clouds.png"))]
    answer = run("get", "7", "--output", str(tmp_path), "--frames", "2")
    folder = tmp_path / "satnogs-7"
    assert answer["files"] == ["sound_7.ogg", "waterfall_7.png", "clouds.png", "a_g0"] and answer["data_left_out"] == 1
    assert (folder / "sound_7.ogg").read_bytes() == b"sound_7.ogg"
    credit = (folder / "credit.txt").read_text(encoding="utf-8")
    assert "METEOR M2-4" in credit and "STH_CBR_TRACKER" in credit and "CC BY-SA 4.0" in credit
    assert "is there already" in failure("get", "7", "--output", str(tmp_path))


def test_a_file_that_is_gone_does_not_lose_the_others(sky, tmp_path):
    sky.rows, sky.broken = [seen(7, "UWE-3", demoddata=files("a_g0"))], ("sound_7.ogg",)
    answer = run("get", "7", "--output", str(tmp_path))
    assert answer["files"] == ["waterfall_7.png", "a_g0"]
    assert answer["missing"][0].startswith("sound_7.ogg: ") and "404" in answer["missing"][0]


def test_the_sound_of_an_old_recording_is_in_the_archive(sky, tmp_path):
    sky.rows = [seen(8, "UNISAT-6", payload=None, archive_url="https://archive.example/8.ogg")]
    answer = run("get", "8", "--output", str(tmp_path))
    assert answer["sound_in_archive"] == "https://archive.example/8.ogg" and answer["recording"]["sound"] is True


def test_a_recording_that_is_still_to_come_writes_nothing(sky, tmp_path):
    sky.rows = [seen(9, "MARINA", status="future")]
    assert "still to come" in failure("get", "9", "--output", str(tmp_path))
    assert not (tmp_path / "satnogs-9").exists()


@pytest.mark.parametrize("answer,said", [(httpx.Response(429), "60 requests an hour"), (httpx.ConnectError("no"), "network.satnogs.org")])
def test_a_refusal_and_no_answer_are_explained(sky, monkeypatch, answer, said):
    def respond(*args, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(httpx, "request", respond)
    assert said in failure("heard", *SYDNEY)


@pytest.fixture
def at(monkeypatch):
    """Set the time that passes starts from."""
    def freeze(*when):
        class Then(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(*when, tzinfo=timezone.utc)

        monkeypatch.setattr(satnogs, "datetime", Then)
    return freeze


def test_a_pass_agrees_with_the_one_satnogs_recorded(sky, at):
    """SatNOGS recorded METEOR M2-4 in Bali, highest at 44.9 degrees, coming from 154 and going to 3 degrees."""
    at(2026, 12, 26, 6, 0)
    answer = run("passes", "--lat", "-8.7456", "--lon", "115.1605", "--satellite", "meteor", "--height", "40", "--hours", "2")
    [one] = answer["passes"]
    assert (one["highest_degrees"], one["comes_from"], one["goes_to"]) == (45, "SSE", "N")
    highest = datetime.fromisoformat(one["highest"])
    assert abs(highest - datetime(2026, 12, 26, 6, 50, tzinfo=timezone.utc)) < timedelta(seconds=5)
    assert datetime.fromisoformat(one["rises"]) < highest < datetime.fromisoformat(one["sets"])


def test_the_place_is_not_sent_for_passes(sky, at):
    at(2026, 12, 26, 6, 0)
    run("passes", *SYDNEY)
    assert sky.calls == [("/api/tle/", {"format": "json"})]


def test_an_orbit_that_is_too_old_is_not_trusted(sky, at):
    at(2027, 1, 20, 6, 0)
    assert run("passes", *SYDNEY, "--height", "10", "--hours", "24")["passes"] == []


def test_a_satellite_is_found_by_the_start_of_a_word(sky, at):
    at(2026, 12, 25, 0, 0)
    sky.orbits.append({**sky.orbits[0], "tle0": "0 SWISSCUBE"})
    names = {one["satellite"] for one in run("passes", *SYDNEY, "--satellite", "iss", "--height", "10", "--hours", "24")["passes"]}
    assert names == {"ISS (ZARYA)"}
    assert "no satellite with a word" in failure("passes", *SYDNEY, "--satellite", "Hubble")


def test_passes_without_the_library_names_the_install(sky, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "skyfield.api", None)
    assert "connectonion[satnogs]" in failure("passes", *SYDNEY)

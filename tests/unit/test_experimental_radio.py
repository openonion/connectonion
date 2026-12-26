"""`co radio` (#4334), offline: invented stations in the shape of Radio Browser's documentation, and a stand-in player."""

import json
import shutil
import socket
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, radio
from connectonion.cli.main import app

runner = CliRunner()
ID = "11111111-2222-4333-8444-555555555555"
STATION = {
    "stationuuid": ID, "name": " Tone FM ", "url": "https://radio.example/list.pls",
    "url_resolved": "https://radio.example/live", "homepage": "https://radio.example/", "tags": "jazz,smooth",
    "countrycode": "JP", "state": "Tokyo", "language": "japanese", "codec": "MP3", "bitrate": 0}


@pytest.fixture
def air(monkeypatch, tmp_path):
    """The directory, and a player that plays unless a test says otherwise. air.calls holds what was asked of both."""
    air = SimpleNamespace(calls=[], stations=[STATION], down=(), playing=False, starts=True, said="", song="Blue", killed=0)

    def respond(method, url, params=None, headers=None, **kwargs):
        air.calls.append((url, params, headers))
        if any(name in url for name in air.down):
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=air.stations if "stations/" in url else {"ok": "true"})

    def player(command, stdout=None, **kwargs):
        air.calls.append(("mpv", command, None))
        air.playing = air.starts
        stdout.write(air.said.encode())
        return SimpleNamespace(poll=lambda: None if air.starts else 2, kill=lambda: None, wait=lambda: None)

    def ask(*command):
        air.calls.append(("ask", command, None))
        if not air.playing:
            return None
        if command == ("quit",):
            air.playing = False
        return {"error": "success", "data": air.song if "icy-title" in command[-1] else 1.5}

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (0, 0, 0, "", ("192.0.2.1", 443)), (0, 0, 0, "", ("192.0.2.2", 443))])
    monkeypatch.setattr(socket, "getfqdn", lambda address: {
        "192.0.2.1": "xx1.api.radio-browser.info", "192.0.2.2": "xx2.api.radio-browser.info"}[address])
    monkeypatch.setattr(socket, "AF_UNIX", 1, raising=False)
    monkeypatch.setattr(shutil, "which", lambda name, **kwargs: name)
    monkeypatch.setattr(subprocess, "Popen", player)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    air.real_ask = radio._mpv
    monkeypatch.setattr(radio, "_mpv", ask)
    return air


def run(*args):
    result = runner.invoke(app, ["radio", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["radio", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def asked(air, part):
    return [call for call in air.calls if part in call[0]]


def test_a_search_asks_for_working_stations_and_says_who_is_asking(air):
    [station] = run("search", "--country", "Japan", "--tag", "Jazz")["stations"]
    assert (station["id"], station["name"], station["page"], station["kbps"]) == (
        ID, "Tone FM", "https://radio.example/", None)
    [(_, params, headers)] = asked(air, "stations/search")
    assert (params["country"], params["tag"], params["hidebroken"]) == ("Japan", "jazz", "true")
    assert headers["User-Agent"].startswith("connectonion/")


def test_two_letters_are_a_country_code(air):
    run("search", "--country", "JP")
    [(_, params, _)] = asked(air, "stations/search")
    assert params["countrycode"] == "JP" and "country" not in params


def test_a_search_says_when_there_are_more(air):
    air.stations = [STATION] * 3
    answer = run("search", "tone", "-n", "2")
    assert (len(answer["stations"]), answer["more"]) == (2, True)


def test_an_empty_search_is_refused_before_anything_is_asked(air):
    assert "Say what to look for" in failure("search")
    assert air.calls == []


def test_the_next_server_is_asked_when_one_is_down(air):
    air.down = ("xx1",)
    assert run("search", "tone")["stations"]


def test_no_server_at_all_is_said_plainly(air):
    air.down = ("xx1", "xx2")
    assert "None of the radio directory's servers" in failure("search", "tone")


def test_a_computer_without_internet_is_told_so(air, monkeypatch):
    def nowhere(*args, **kwargs):
        raise socket.gaierror("no name")

    monkeypatch.setattr(socket, "getaddrinfo", nowhere)
    assert "check the internet connection" in failure("search", "tone")


def test_play_starts_the_resolved_stream_and_counts_one_listener(air):
    answer = run("play", ID, "--minutes", "30")
    assert answer["playing"] is True and answer["station"]["name"] == "Tone FM"
    [(_, command, _)] = asked(air, "mpv")
    assert command[-2:] == ["--", "https://radio.example/live"] and "--length=1800" in command
    assert len(asked(air, f"/url/{ID}")) == 1


def test_playing_ends_by_itself_even_when_nobody_said_when(air):
    run("play", ID)
    assert "--length=3600" in asked(air, "mpv")[0][1]


def test_other_streams_in_a_stations_list_do_not_play_on_after_the_minutes(air):
    run("play", ID)
    assert ("ask", ("playlist-clear",), None) in air.calls


def test_a_second_play_ends_the_first(air):
    run("play", ID)
    air.calls.clear()
    run("play", ID)
    steps = [call[1] if call[0] == "ask" else call[0] for call in air.calls]
    assert steps.index(("quit",)) < steps.index("mpv")


def test_a_dead_station_is_told_in_the_players_words_and_not_counted(air):
    air.starts, air.said = False, "Failed to open https://radio.example/live.\n"
    said = failure("play", ID)
    assert "does not play now: Failed to open" in said and "co radio search" in said
    assert asked(air, "/url/") == []


def test_a_station_that_never_makes_a_sound_is_given_up(air, monkeypatch):
    monkeypatch.setattr(radio, "PATIENCE", 0)
    assert "no sound came" in failure("play", ID)


def test_a_computer_without_sound_is_not_blamed_on_the_station(air):
    air.starts, air.said = False, "Could not open/initialize audio device -> no sound.\n"
    assert "no way to play sound on this computer" in failure("play", ID)


def test_without_mpv_it_says_how_to_get_it_and_where_to_listen(air, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name, **kwargs: None)
    said = failure("play", ID)
    assert "install mpv" in said and said.split()[-1].startswith("https://radio.example/")


def test_windows_is_told_that_playing_is_not_there_yet(air, monkeypatch):
    monkeypatch.delattr(socket, "AF_UNIX")
    assert "macOS and Linux" in failure("play", ID)
    assert air.real_ask("quit") is None


@pytest.mark.parametrize("station", ["Tone FM", "../servers", "1234"])
def test_what_is_not_a_station_id_is_refused_before_anything_is_asked(air, station):
    assert "is not a station ID" in failure("play", station)
    assert air.calls == []


def test_a_stream_that_is_not_on_the_web_is_not_opened(air):
    air.stations = [{**STATION, "url_resolved": "file:///etc/hosts"}]
    assert "no web stream" in failure("play", ID)
    assert asked(air, "mpv") == []


def test_now_names_the_station_and_the_song(air):
    run("play", ID)
    answer = run("now")
    assert (answer["playing"], answer["station"]["name"], answer["song"]) == (True, "Tone FM", "Blue")


def test_now_after_the_player_died_says_what_was_on(air):
    run("play", ID)
    air.playing = False
    answer = run("now")
    assert answer["playing"] is False and answer["last"]["station"]["name"] == "Tone FM"


def test_stop_says_whether_there_was_something_to_stop(air):
    run("play", ID)
    assert run("stop") == {"stopped": True}
    assert run("stop") == {"stopped": False}


def test_the_players_answer_is_found_among_its_events(air, monkeypatch):
    lines = ['{"event": "metadata-update"}\n', '{"data": 2.5, "request_id": 1, "error": "success"}\n']
    line = SimpleNamespace(settimeout=lambda seconds: None, connect=lambda path: None, sendall=lambda data: None,
                           makefile=lambda **kwargs: iter(lines))

    class Socket:
        __init__ = __exit__ = lambda self, *args: None
        __enter__ = lambda self: line

    monkeypatch.setattr(socket, "socket", Socket)
    assert air.real_ask("get_property", "time-pos")["data"] == 2.5

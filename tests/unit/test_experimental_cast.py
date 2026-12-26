"""`co cast` (#4341), offline: a pretend TV, and a pretend catt that talks to it."""

import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import cast as command
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
ADDRESS = "192.168.1.30"
IDLE = {"display_name": "Backdrop", "session_id": "idle", "content_id": None, "player_state": "UNKNOWN",
        "idle_reason": None, "media_metadata": {}}


def on_screen(title, session="s1", content=None, state="PLAYING", **more):
    return {**IDLE, "display_name": "Default Media Receiver", "session_id": session, "player_state": state,
            "content_id": content or f"http://192.168.1.20:45000/{title}", "media_metadata": {"title": title}, **more}


@pytest.fixture
def home(monkeypatch, tmp_path):
    """One TV that shows home.now. What catt was asked is in home.asked; home.after is what a cast leads to."""
    home = SimpleNamespace(now=IDLE, after=on_screen("clip"), exits=None, said="", asked=[], killed=[], serving=True,
                           tvs={"Living Room TV": ADDRESS})

    def run(words, **kwargs):
        assert kwargs["env"]["NO_PROXY"] == "*"
        asked = [word for word in words[1:] if word not in ("-d", ADDRESS, "-j")]
        home.asked.append(" ".join(asked))
        out = ""
        if asked[0] == "scan":
            out = json.dumps({name: {"friendly_name": name, "host": host, "port": 32000 if "Speakers" in name else 8009,
                                     "model_name": "TV"} for name, host in home.tvs.items()})
        elif asked[0] == "info":
            out = json.dumps(home.now)
        elif asked[0] == "stop":
            home.now = IDLE
        elif asked[0] == "cast_site":
            home.now = {**IDLE, "display_name": "DashCast", "session_id": "page"}
        return subprocess.CompletedProcess(words, 0, out, "")

    class Catt:
        pid = 4242

        def __init__(self, words, stdout, **kwargs):
            home.asked.append(f"cast over {home.now['display_name']}")
            stdout.write(home.said)
            home.now = home.after

        def poll(self):
            return home.exits

        def kill(self):
            home.killed.append("catt")

    def head(url, **kwargs):
        if not home.serving:
            raise httpx.ConnectError("refused")
        return httpx.Response(200)

    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.setattr(command.shutil, "which", lambda name: "catt")
    monkeypatch.setattr(command.subprocess, "run", run)
    monkeypatch.setattr(command.subprocess, "Popen", Catt)
    monkeypatch.setattr(command.httpx, "head", head)
    monkeypatch.setattr(command.httpx, "get", lambda url, **kwargs: httpx.Response(200))
    monkeypatch.setattr(command.os, "kill", lambda pid, sign: home.killed.append(pid))
    monkeypatch.setattr(command.time, "sleep", lambda seconds: None)
    for name in ("clip.mp4", "chart.png", "notes.mov"):
        (tmp_path / name).write_bytes(b"x")
    home.file = lambda name: str(tmp_path / name)
    return home


def co(*words):
    return runner.invoke(app, ["cast", *words])


def answer(*words):
    result = co(*words)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refusal(*words):
    result = co(*words)
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def test_devices_lists_screens_and_leaves_out_groups_of_speakers(home):
    home.tvs["All Speakers"] = "192.168.1.31"
    assert answer("devices") == [{"name": "Living Room TV", "address": ADDRESS, "model": "TV"}]


def test_no_device_names_the_usual_reasons(home):
    home.tvs.clear()
    assert "mainland China" in co("devices").output
    assert "guest networks" in refusal("play", home.file("clip.mp4"))


def test_a_tv_is_found_by_part_of_its_name_whatever_the_dashes(home):
    home.tvs["Bedroom"] = "192.168.1.31"
    assert answer("play", home.file("clip.mp4"), "--to", "living-room")["on"] == ADDRESS


def test_two_tvs_without_a_choice_are_named_and_nothing_starts(home):
    home.tvs["Bedroom"] = "192.168.1.31"
    said = refusal("play", home.file("clip.mp4"))
    assert "Bedroom (192.168.1.31)" in said and home.asked == ["scan"]


def test_an_address_needs_no_search(home):
    answer("play", home.file("clip.mp4"), "--to", ADDRESS)
    assert "scan" not in home.asked


def test_play_says_what_it_replaced(home):
    home.now = on_screen("Family film", session="theirs")
    shown = answer("play", home.file("clip.mp4"), "--to", ADDRESS)
    assert shown["was_playing"] == {"app": "Default Media Receiver", "title": "Family film"}


def test_what_is_on_is_stopped_before_the_next_thing_starts(home):
    home.now = on_screen("Family film")
    answer("play", home.file("clip.mp4"), "--to", ADDRESS)
    assert "cast over Backdrop" in home.asked


def test_a_format_the_tv_cannot_play_gives_the_reason_and_the_way_out(home):
    home.after, home.exits = on_screen("clip", state="IDLE", idle_reason="ERROR"), 1
    home.said = "Casting local file\nError: Chromecast failed to load media (error code 104)..\n"
    said = refusal("play", home.file("clip.mp4"), "--to", ADDRESS)
    assert "error code 104" in said and "ffmpeg" in said and home.killed == ["catt"]


def test_a_sound_shorter_than_the_first_look_still_counts_as_played(home):
    home.after, home.exits = on_screen("ping", state="IDLE", idle_reason="FINISHED"), 0
    assert answer("play", home.file("clip.mp4"), "--to", ADDRESS)["showing"].endswith("clip.mp4")


def test_catt_ending_early_without_playing_is_a_failure(home):
    home.after, home.exits = on_screen("clip", state="IDLE", idle_reason="INTERRUPTED"), 0
    assert "did not show" in refusal("play", home.file("clip.mp4"), "--to", ADDRESS)


def test_a_picture_is_done_when_the_tv_has_fetched_it(home):
    home.exits = 0
    assert answer("show", home.file("chart.png"), "--to", ADDRESS)["showing"].endswith("chart.png")


@pytest.mark.parametrize("words", [("play", "notes.mov"), ("play", "chart.png"), ("show", "clip.mp4"), ("play", "gone.mp4")])
def test_a_file_that_cannot_work_is_refused_before_the_tv_is_touched(home, words):
    refusal(words[0], home.file(words[1]), "--to", ADDRESS)
    assert home.asked == []


@pytest.mark.parametrize("url", ["http://localhost:8000", "http://127.0.0.1/x", "192.168.1.20:8000", "file:///x.html"])
def test_a_page_the_tv_could_never_open_is_refused(home, url):
    refusal("page", url, "--to", ADDRESS)
    assert home.asked == []


def test_a_page_that_does_not_open_from_here_is_not_sent(home, monkeypatch):
    def refused(url, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(command.httpx, "get", refused)
    assert "0.0.0.0" in refusal("page", "http://192.168.1.20:8000/", "--to", ADDRESS)
    assert home.asked == []


def test_stop_ends_the_video_and_the_serving(home):
    answer("play", home.file("clip.mp4"), "--to", ADDRESS)
    assert answer("stop")["stopped"] is True
    assert home.killed == [4242] and home.now == IDLE


def test_stop_kills_nothing_when_the_file_is_no_longer_served(home):
    answer("play", home.file("clip.mp4"), "--to", ADDRESS)
    home.serving = False
    answer("stop")
    assert home.killed == []


def test_stop_on_another_network_kills_nothing(home, monkeypatch):
    # The process number may belong to another program by then.
    answer("play", home.file("clip.mp4"), "--to", ADDRESS)

    def silence(url, **kwargs):
        raise httpx.ConnectTimeout("no answer")

    monkeypatch.setattr(command.httpx, "head", silence)
    answer("stop")
    assert home.killed == []


def test_stop_leaves_somebody_elses_film_alone_unless_forced(home):
    answer("page", "http://192.168.1.20:8000/", "--to", ADDRESS)
    home.now = on_screen("Family film", session="theirs")
    left = answer("stop")
    assert left["stopped"] is False and left["now_playing"]["title"] == "Family film" and home.now != IDLE
    assert answer("stop", "--to", ADDRESS, "--force")["stopped"] is True and home.now == IDLE


def test_a_tv_that_does_not_answer_is_not_a_crash(home):
    home.now = {}
    assert f"No TV answers at {ADDRESS}" in refusal("play", home.file("clip.mp4"), "--to", ADDRESS)


def test_a_missing_catt_says_how_to_get_it(home, monkeypatch):
    monkeypatch.setattr(command.shutil, "which", lambda name: None)
    assert "uv tool install catt" in refusal("devices")

"""co gopro against a camera in memory that answers as GoPro's OpenAPI file says, and takes a moment to change."""

import contextlib
import json
from urllib.parse import urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import gopro
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app


class Camera:
    def __init__(self):
        self.state = {"8": 0, "10": 0, "13": 0, "33": 0, "34": 900, "35": 7200, "54": 61000000, "70": 83, "96": 1000}
        self.files = [{"n": "GX010041.MP4", "cre": "1766700000", "s": "5"}, {"n": "GOPR0040.JPG", "cre": "1766600000", "s": "3"}]
        self.asked, self.later, self.missing, self.answers = [], [], set(), {}
        self.pieces = [b"abc", b"de"]

    def change(self):
        for one in self.later[:1]:
            self.later.pop(0)
            one()

    def shoot(self, *names):
        self.state["10"] = 0
        self.files += [{"n": name, "cre": "1766800000", "s": "5"} for name in names]

    def request(self, method, url, params=None, **_):
        where = urlparse(url)
        self.asked.append((where.hostname, where.path, dict(params or {})))
        if where.path in self.missing:
            return httpx.Response(404, json={})
        return httpx.Response(200, **self.answers[where.path]) if where.path in self.answers else self.answer(where.path, params)

    def answer(self, path, params):
        if path == "/gopro/camera/state":
            self.change()
            return httpx.Response(200, json={"status": dict(self.state), "settings": {}})
        if path == "/gopro/media/list":
            return httpx.Response(200, json={"id": "1", "media": [{"d": "100GOPRO", "fs": self.files}]})
        if path == "/gopro/media/last_captured":
            return httpx.Response(200, json={"folder": "100GOPRO", "file": self.files[-1]["n"]})
        if path == "/gopro/camera/presets/set_group":
            self.state["96"] = params["id"]
        if path == "/gopro/camera/shutter/start":
            start = [lambda: self.state.update({"10": 1})]
            # after the answer the camera still says that it is idle, once
            self.later = [lambda: None, *start, *([lambda: self.shoot("GOPR0042.JPG")] if self.state["96"] == 1001 else [])]
        if path == "/gopro/camera/shutter/stop" and self.state["10"]:
            self.later = [lambda: None, lambda: self.shoot("GX020042.MP4", "GX010042.MP4")]
        return httpx.Response(200, json={})

    @contextlib.contextmanager
    def stream(self, method, url, **_):
        self.asked.append((urlparse(url).hostname, urlparse(url).path, {}))
        yield httpx.Response(200, content=iter(self.pieces), headers={"content-length": "5"})


@pytest.fixture
def camera(monkeypatch):
    one = Camera()
    monkeypatch.setenv("GOPRO_SERIAL", "C3501324645789")
    monkeypatch.setattr(gopro.httpx, "request", one.request)
    monkeypatch.setattr(gopro.httpx, "stream", one.stream)
    monkeypatch.setattr(gopro.time, "sleep", lambda _: None)
    return one


def run(*args):
    result = CliRunner().invoke(app, ["gopro", *map(str, args)])
    line = next((one for one in result.output.splitlines() if one.startswith("{")), None)
    return result, json.loads(line) if line else None


def problem(*args):
    result, _ = run(*args)
    assert isinstance(result.exception, ExperimentError)
    return str(result.exception)


def test_status_names_what_the_numbers_mean(camera):
    camera.state.update({"33": 2, "96": 1001, "6": 1})
    said = run("status")[1]
    assert (said["battery_percent"], said["mode"], said["storage"], said["free_gb"]) == (83, "photo", "no card", 61.0)
    assert said["video_minutes_left"] == 120 and said["too_hot"] and not said["recording"]


def test_the_address_on_the_cable_comes_from_the_serial_number(camera):
    run("status")
    assert camera.asked[0][0] == "172.27.189.51"


def test_without_a_serial_number_it_asks_the_cameras_own_wifi(camera, monkeypatch):
    monkeypatch.setenv("GOPRO_SERIAL", "")
    run("record", "start")
    assert {host for host, _, _ in camera.asked} == {"10.5.5.9"}
    assert "/gopro/camera/control/wired_usb" not in [path for _, path, _ in camera.asked]


@pytest.mark.parametrize("serial", ["abc", "12", "C35/../789", "1.2.3.789"])
def test_a_wrong_serial_number_is_refused_before_anything_is_asked(camera, monkeypatch, serial):
    monkeypatch.setenv("GOPRO_SERIAL", serial)
    assert "must end in three digits" in problem("status")
    assert camera.asked == []


def test_a_photo_is_waited_for_although_the_camera_still_looks_idle(camera, tmp_path):
    said = run("photo", "--output", tmp_path / "shot.jpg")[1]
    assert said["on_camera"][0]["name"] == "GOPR0042.JPG"
    assert (tmp_path / "shot.jpg").read_bytes() == b"abcde"


def test_no_photo_is_taken_when_its_file_exists_here(camera, tmp_path):
    (tmp_path / "shot.jpg").write_text("mine")
    assert "exists already" in problem("photo", "--output", tmp_path / "shot.jpg")
    assert camera.asked == [] and (tmp_path / "shot.jpg").read_text() == "mine"


def test_a_missing_card_stops_the_photo(camera, tmp_path):
    camera.state["33"] = 2
    assert "no card" in problem("photo", "--output", tmp_path / "shot.jpg")
    assert "/gopro/camera/shutter/start" not in [path for _, path, _ in camera.asked]


def test_a_recording_that_does_not_begin_is_an_error(camera, monkeypatch):
    camera.answers["/gopro/camera/shutter/start"] = {"json": {}}
    clock = iter(range(0, 1000, 4))
    monkeypatch.setattr(gopro.time, "monotonic", lambda: next(clock))
    assert "did not start to record within 10 seconds" in problem("record", "start")


def test_a_recording_starts_in_video_mode_and_only_once(camera):
    camera.state["96"] = 1001
    assert run("record", "start")[1]["recording"] is True
    assert camera.state["96"] == 1000
    assert "recording already" in problem("record", "start")


def test_stop_names_every_chapter_of_the_video(camera):
    camera.state["10"] = 1
    assert [row["name"] for row in run("record", "stop")[1]["files"]] == ["GX010042.MP4", "GX020042.MP4"]


def test_stop_succeeds_on_a_camera_that_cannot_name_its_last_file(camera):
    camera.state["10"] = 1
    camera.missing.add("/gopro/media/last_captured")
    result, said = run("record", "stop")
    assert result.exit_code == 0 and said["recording"] is False and "co gopro files" in said["note"]


def test_stop_is_sent_even_when_nothing_seems_to_run(camera):
    assert "not recording" in run("record", "stop")[1]["note"]
    assert "/gopro/camera/shutter/stop" in [path for _, path, _ in camera.asked]


def test_an_error_about_control_that_is_there_already_is_no_failure(camera):
    camera.missing.add("/gopro/camera/control/wired_usb")
    assert run("record", "start")[1]["recording"] is True


def test_files_says_how_many_it_leaves_out(camera):
    said = run("files", "-n", 1)[1]
    assert [row["name"] for row in said["files"]] == ["GX010041.MP4"] and said["older_not_shown"] == 1


def test_the_name_of_a_burst_brings_every_picture_that_is_left(camera, tmp_path):
    camera.files.append({"n": "G0010008.JPG", "cre": "1766500000", "g": "1", "b": "8", "l": "11", "m": ["10"], "s": "3", "t": "b"})
    assert run("get", "G0010008.JPG", "--output", tmp_path)[0].exit_code == 0
    assert sorted(one.name for one in tmp_path.iterdir()) == ["G0010008.JPG", "G0010009.JPG", "G0010011.JPG"]


def test_a_copy_that_breaks_off_leaves_nothing_behind(camera, tmp_path):
    def broken():
        yield b"abc"
        raise httpx.RemoteProtocolError("peer closed connection")

    camera.pieces = broken()
    assert "still on the card" in problem("get", "GX010041.MP4", "--output", tmp_path) and list(tmp_path.iterdir()) == []


def test_a_file_larger_than_the_free_space_is_not_begun(camera, tmp_path, monkeypatch):
    monkeypatch.setattr(gopro.shutil, "disk_usage", lambda _: type("Disk", (), {"free": 4}))
    assert "larger than the space left" in problem("get", "GX010041.MP4", "--output", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_name_that_is_a_path_is_refused(camera):
    camera.files[0]["n"] = "../../evil.sh"
    assert "unknown shape" in problem("files")


@pytest.mark.parametrize("answer", [{"text": "<html>hello</html>"}, {"json": []}, {"json": {"status": 3}}])
def test_something_else_at_the_address_is_said_to_be_no_gopro(camera, answer):
    camera.answers["/gopro/camera/state"] = answer
    assert "a GoPro" in problem("status")


def test_a_camera_that_is_off_gets_a_next_step(camera, monkeypatch):
    def nobody(*_, **__):
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(gopro.httpx, "request", nobody)
    assert "switch it on" in problem("status")

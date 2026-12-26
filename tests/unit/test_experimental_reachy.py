"""`co reachy` (#4272), offline: a small stand-in for the robot's HTTP service, which moves in no time."""

import json
import math
import sys
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, reachy
from connectonion.cli.main import app

runner = CliRunner()


class Robot:
    """Knows one move at a time, clamps like the maker's service, and answers 200 to everything."""

    def __init__(self):
        self.calls, self.settings, self.clock = [], {}, 0.0
        self.head = {"yaw": 0.0, "pitch": 0.0, "roll": 0.0}
        self.antennas, self.body, self.motors = [-0.1745, 0.1745], 0.0, "enabled"
        self.running, self.ends, self.media, self.stopped_at = [], 0.0, True, None
        self.coming = []  # what a play in another terminal sends after a stop

    def sleep(self, seconds):
        self.clock += seconds

    def goto(self, body):
        move = {"uuid": f"move-{len(self.calls)}"}
        self.running, self.ends = [move], self.clock + body["duration"]
        self.head = {name: max(-1.2, min(1.2, value)) for name, value in body["head_pose"].items()}
        self.antennas, self.body = body.get("antennas", self.antennas), body.get("body_yaw", self.body)
        return move

    def moving(self):
        if self.running and (self.clock >= self.ends or (self.stopped_at and self.clock >= self.stopped_at)):
            self.running = []
        return self.running

    def answer(self, method, url, **kwargs):
        path = url.split("/api/")[1]
        self.calls.append((method, url, kwargs))
        if path == "move/goto":
            return self.goto(kwargs["json"])
        if path == "move/stop":
            self.running = self.coming.pop(0) if self.coming else []
        if path == "motors/set_mode/enabled":
            self.motors = "enabled"
        return {"move/running": self.moving(), "motors/status": {"mode": self.motors},
                "media/status": {"available": self.media},
                "state/full": {"head_pose": self.head, "antennas_position": self.antennas, "body_yaw": self.body,
                               "control_mode": self.motors}}.get(path, {"status": "ok"})

    def sent(self, path):
        return [kwargs.get("json") for method, url, kwargs in self.calls if method == "POST" and url.endswith(path)]


@pytest.fixture
def robot(monkeypatch):
    robot = Robot()
    monkeypatch.setattr(httpx, "request", lambda method, url, **kw: httpx.Response(200, json=robot.answer(method, url, **kw)))
    monkeypatch.setattr(reachy, "time", SimpleNamespace(sleep=robot.sleep, monotonic=lambda: robot.clock))
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: robot.settings.get(name))
    return robot


def co(*args, **kwargs):
    result = runner.invoke(app, ["reachy", *map(str, args)], **kwargs)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args, **kwargs):
    error = runner.invoke(app, ["reachy", *map(str, args)], **kwargs).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_look_turns_left_and_up_in_the_robots_own_directions(robot):
    answer = co("look", "--left", 20, "--up", 10, "--yes")
    [sent] = robot.sent("move/goto")
    assert sent["head_pose"]["yaw"] == pytest.approx(math.radians(20))
    assert sent["head_pose"]["pitch"] == pytest.approx(-math.radians(10))
    assert answer["arrived"] and (answer["now"]["left"], answer["now"]["up"]) == (20, 10)


def test_without_yes_nothing_is_sent_and_the_way_to_stop_is_named(robot):
    for command in (["look", "--left", 20], ["rest"]):
        assert "co reachy stop" in co(*command)["note"]
    assert robot.calls == []


def test_a_pose_the_head_cannot_reach_is_reported_though_the_service_says_ok(robot):
    answer = co("look", "--left", 170, "--yes")
    assert answer["arrived"] is False
    assert "left" in answer["note"] and answer["now"]["left"] < 170


def test_a_second_move_is_refused_because_the_robot_would_drop_it(robot):
    robot.running, robot.ends = [{"uuid": "somebody"}], 99
    assert "co reachy stop" in failure("look", "--left", 5, "--yes")
    assert robot.sent("move/goto") == []


def test_motors_that_are_off_are_named_before_anything_is_sent(robot):
    robot.motors = "disabled"
    assert "co reachy rest --yes" in failure("look", "--yes")
    assert robot.sent("move/goto") == []


def test_rest_turns_the_motors_on_and_sets_head_body_and_antennas(robot):
    robot.motors, robot.body = "disabled", 0.5
    answer = co("rest", "--yes")
    [sent] = robot.sent("move/goto")
    assert sent["body_yaw"] == 0 and sent["antennas"] == pytest.approx([-0.1745, 0.1745], abs=0.001)
    assert answer["now"]["motors"] == "enabled" and answer["now"]["antennas"] == [10, 10]


def test_play_sends_the_steps_in_order_with_the_left_antenna_first(robot, tmp_path):
    nod = tmp_path / "nod.json"
    nod.write_text('[{"up": -20, "seconds": 0.5}, {"up": 15}, {"antennas": [90, 0]}]', encoding="utf-8")
    answer = co("play", nod, "--yes")
    sent = robot.sent("move/goto")
    assert [round(-math.degrees(one["head_pose"]["pitch"])) for one in sent] == [-20, 15, 0]
    assert [one["duration"] for one in sent] == [0.5, 1, 1]
    assert answer["now"]["antennas"] == [90, 0]


@pytest.mark.parametrize("step", ['{"up": 60}', '{"nod": 1}', '{"left": "20"}', '{"antennas": [10]}', '{"antennas": 5}',
                                  '{"up": 5, "seconds": 0}', '{"up": true}', "{}", "3"])
def test_one_wrong_step_stops_the_play_before_the_robot_moves(robot, step):
    assert "Step 2" in failure("play", "-", "--yes", input='[{"up": 5}, ' + step + "]")
    assert robot.calls == []


def test_play_needs_a_list(robot):
    assert "list" in failure("play", "-", input='{"up": 5}')


def test_a_stopped_play_does_not_go_on_with_its_next_step(robot):
    robot.stopped_at = 2
    assert "ended early" in failure("play", "-", "--yes", input='[{"left": 60, "seconds": 14}, {"left": -60}]')
    assert len(robot.sent("move/goto")) == 1


def test_stop_ends_every_move_and_the_sound_without_asking(robot):
    robot.running, robot.ends = [{"uuid": "one"}], 99
    assert co("stop")["stopped_moves"] == 1
    assert robot.sent("move/stop") == [{"uuid": "one"}] and len(robot.sent("media/stop_sound")) == 1


def test_stop_also_ends_the_step_that_a_play_sends_right_after_the_one_it_stopped(robot):
    robot.running, robot.ends, robot.coming = [{"uuid": "this step"}], 99, [[{"uuid": "next step"}]]
    assert co("stop")["stopped_moves"] == 2
    assert robot.sent("move/stop") == [{"uuid": "this step"}, {"uuid": "next step"}]


def test_a_move_that_ends_by_itself_does_not_keep_stop_from_the_sound(robot, monkeypatch):
    robot.running, robot.ends = [{"uuid": "one"}], 0.05

    def answer(method, url, **kwargs):
        return httpx.Response(500 if url.endswith("move/stop") else 200, json=robot.answer(method, url, **kwargs))

    monkeypatch.setattr(httpx, "request", answer)
    co("stop")
    assert len(robot.sent("media/stop_sound")) == 1


def test_stop_says_so_when_another_program_keeps_moving_the_robot(robot, monkeypatch):
    monkeypatch.setattr(robot, "moving", lambda: [{"uuid": "again"}])
    assert "another program" in failure("stop")
    assert len(robot.sent("media/stop_sound")) == 1


def test_say_uploads_the_file_and_plays_it_by_name(robot, tmp_path):
    sound = tmp_path / "hello.wav"
    sound.write_bytes(b"RIFF")
    assert co("say", sound, "--yes")["playing"] == "hello.wav"
    assert robot.sent("media/play_sound") == [{"file": "hello.wav"}]


def test_say_does_not_claim_to_speak_when_the_service_has_no_sound(robot, tmp_path):
    sound = tmp_path / "hello.wav"
    sound.write_bytes(b"RIFF")
    robot.media = False
    assert "without camera and sound" in failure("say", sound, "--yes")
    assert robot.sent("media/play_sound") == []


def test_no_service_names_the_command_that_starts_one(robot, monkeypatch):
    def refuse(*args, **kwargs):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "request", refuse)
    assert "reachy-mini-daemon --sim" in failure("state")


def test_a_wireless_robot_is_found_by_its_saved_address(robot):
    robot.settings["REACHY_URL"] = "http://reachy-mini.local:8000"
    co("state")
    assert robot.calls[0][1] == "http://reachy-mini.local:8000/api/state/full"


def fake_package(monkeypatch, frames):
    """The maker's package, whose camera hands out these frames."""
    class Mini:
        def __init__(self, **kwargs):
            self.media = SimpleNamespace(get_frame=lambda: next(frames, None))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setitem(sys.modules, "reachy_mini", SimpleNamespace(ReachyMini=Mini))
    monkeypatch.setattr("logging.disable", lambda level: None)


def test_photo_saves_the_third_picture_with_red_and_blue_the_right_way_round(robot, monkeypatch, tmp_path):
    numpy = pytest.importorskip("numpy")
    from PIL import Image

    def solid(blue_green_red):
        return numpy.full((4, 6, 3), blue_green_red, dtype=numpy.uint8)

    fake_package(monkeypatch, iter([None, solid((9, 9, 9)), solid((9, 9, 9)), solid((0, 0, 255))]))
    path = tmp_path / "now.png"
    assert co("photo", "-o", path) == {"picture": str(path), "width": 6, "height": 4}
    assert Image.open(path).getpixel((0, 0)) == (255, 0, 0)


def test_a_simulator_without_a_camera_is_explained_after_ten_seconds(robot, monkeypatch, tmp_path):
    fake_package(monkeypatch, iter([]))
    assert "--headless" in failure("photo", "-o", tmp_path / "now.png")


def test_photo_without_the_makers_package_says_how_to_install_it(robot, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "reachy_mini", None)
    assert "pip install reachy-mini" in failure("photo", "-o", tmp_path / "now.png")


def test_photo_never_replaces_a_file(robot, tmp_path):
    path = tmp_path / "now.png"
    path.write_bytes(b"mine")
    assert "new .png" in failure("photo", "-o", path)
    assert path.read_bytes() == b"mine"

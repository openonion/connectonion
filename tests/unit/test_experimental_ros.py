"""`co ros` (#4201), offline: what co asks the robot side, what it prints, and that the robot stops when co does.

A small Python script stands in for the robot side, so the pipe, the beats and the signals between them are real.
The robot side itself needs ROS 2: tests/e2e/cli/test_ros_journey.py runs it against a simulator.
"""

import base64
import json
import math
import os
import sys
import time
from array import array
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, ros, ros_side
from connectonion.cli.main import app

runner = CliRunner()

FAKE = """
import json, os, sys, time
folder = sys.argv[1]
request = json.loads(sys.argv[-1])
open(folder + "/request.json", "w").write(sys.argv[-1])
{act}
print("Welcome to the robot")
print(json.dumps({{"co_ros": {reply}}}))
"""


@pytest.fixture
def robot(monkeypatch, tmp_path):
    """robot.says(answer) sets what the robot side answers; robot.asked() is what it was asked."""
    script = tmp_path / "fake.py"

    def says(answer=None, act="", **out):
        script.write_text(FAKE.format(act=act, reply=repr(out or {"answer": answer})), encoding="utf-8")

    monkeypatch.setattr(ros, "_python", lambda: [sys.executable, str(script), str(tmp_path)])
    return SimpleNamespace(says=says, asked=lambda: json.loads((tmp_path / "request.json").read_text()),
                           untouched=lambda: not (tmp_path / "request.json").exists(), folder=tmp_path)


def run(*args):
    return runner.invoke(app, ["ros", *args])


def failure(*args):
    error = run(*args).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


# -- Reading --------------------------------------------------------------------------

def test_topics_prints_the_answer_and_skips_what_a_login_shell_said(robot):
    robot.says([{"topic": "/odom", "publishers": 1}])
    assert json.loads(run("topics").stdout) == [{"topic": "/odom", "publishers": 1}]
    assert robot.asked() == {"do": "topics"}


def test_read_asks_for_one_message_with_a_limit_on_long_lists(robot):
    robot.says({"x": 1.5})
    assert json.loads(run("read", "turtle1/pose").stdout) == {"x": 1.5}
    assert robot.asked() == {"do": "read", "topic": "/turtle1/pose", "field": None, "most": 100, "timeout": 5.0}
    run("read", "/scan", "--field", "ranges", "--full", "--timeout", "2")
    assert robot.asked() == {"do": "read", "topic": "/scan", "field": "ranges", "most": 0, "timeout": 2.0}


def test_an_error_from_the_robot_side_keeps_its_next_step(robot):
    robot.says(error="Nothing publishes on /cmd_vel.", next="co ros topics")
    assert failure("read", "/cmd_vel") == "Nothing publishes on /cmd_vel. Next: co ros topics"


def test_a_robot_side_that_dies_says_its_last_words_and_names_stop(robot):
    robot.says(act='sys.exit("Error response from daemon: No such container: sim")')
    message = failure("topics")
    assert "No such container: sim" in message
    assert "co ros stop" in message


# A row is padded to 8 bytes, as cameras do: two pixels, then two bytes that are not part of the picture.
@pytest.mark.parametrize("encoding, row", [("rgb8", [255, 0, 0, 0, 0, 255, 9, 9]),
                                           ("bgr8", [0, 0, 255, 255, 0, 0, 9, 9]),
                                           ("bgra8", [0, 0, 255, 0, 255, 0, 0, 0])])
def test_look_saves_a_raw_picture_in_the_right_colours(robot, tmp_path, encoding, row):
    from PIL import Image

    robot.says({"encoding": encoding, "width": 2, "height": 1, "step": 8,
                "data": base64.b64encode(bytes(row)).decode()})
    result = run("look", "/camera", "--output", str(tmp_path / "view.png"))
    assert result.stdout == f"Screenshot saved to: {tmp_path / 'view.png'}\n"
    assert "Next:" not in result.stderr, "co ai looks at the picture only when the path stands alone"
    picture = Image.open(tmp_path / "view.png")
    assert (picture.getpixel((0, 0)), picture.getpixel((1, 0))) == ((255, 0, 0), (0, 0, 255))


def test_look_saves_a_compressed_picture_and_refuses_depth(robot, tmp_path):
    import io

    from PIL import Image

    jpeg = io.BytesIO()
    Image.new("RGB", (4, 3), "red").save(jpeg, "JPEG")
    robot.says({"format": "rgb8; jpeg compressed bgr8", "data": base64.b64encode(jpeg.getvalue()).decode()})
    assert run("look", "/camera/compressed", "-o", str(tmp_path / "c.png")).exit_code == 0
    assert Image.open(tmp_path / "c.png").size == (4, 3)
    robot.says({"encoding": "32FC1", "width": 1, "height": 1, "step": 4, "data": "AAAAAA=="})
    assert "32FC1" in failure("look", "/depth", "-o", str(tmp_path / "d.png"))


def test_look_replaces_no_file_and_asks_nothing_of_the_robot(robot, tmp_path):
    (tmp_path / "view.png").write_text("mine")
    assert "already there" in failure("look", "/camera", "-o", str(tmp_path / "view.png"))
    assert ".png or .jpg" in failure("look", "/camera", "-o", str(tmp_path / "view.gif"))
    assert robot.untouched()


# -- Moving ---------------------------------------------------------------------------

def test_goal_previews_and_says_what_the_fields_mean(robot):
    robot.says({"action": "/turn", "goal": {"theta": 1.0}, "goal_fields": "# in radians\nfloat32 theta"})
    preview = json.loads(run("goal", "/turn", "{theta: 1}").stdout)
    assert robot.asked()["yes"] is False
    assert preview["goal_fields"].startswith("# in radians")
    assert "co ros stop" in preview["note"] and "--yes" in preview["next"]


def test_goal_sends_with_yes_and_fails_when_it_is_not_reached(robot):
    robot.says({"status": "succeeded"})
    assert run("goal", "turn", '{"theta": 1}', "--yes", "--limit", "7").exit_code == 0
    assert robot.asked() == {"do": "goal", "action": "/turn", "goal": {"theta": 1}, "limit": 7.0, "yes": True,
                             "most": 100}
    robot.says({"status": "still moving"})
    result = run("goal", "/turn", "{theta: 1}", "--yes")
    assert result.exit_code == 1 and "Next: co ros stop" in result.stderr
    assert json.loads(result.stdout) == {"status": "still moving"}


@pytest.mark.parametrize("text", ["1.57", "{theta: ", "[1]"])
def test_goal_refuses_what_is_not_fields(robot, text):
    assert "fields" in failure("goal", "/turn", text)
    assert robot.untouched()


def test_drive_previews_how_far_it_would_go_and_who_else_steers(robot):
    robot.says({"topic": "/cmd_vel", "type": "geometry_msgs/msg/Twist", "other_publishers": 1})
    preview = json.loads(run("drive", "/cmd_vel", "--seconds", "2", "--forward", "0.5", "--turn", "0.7854").stdout)
    assert robot.asked()["yes"] is False
    assert (preview["metres"], preview["turn_degrees"], preview["speed"]) == (1.0, 90, {"forward": 0.5, "turn": 0.7854})
    assert "1 other program" in preview["note"]


def test_drive_needs_a_speed_and_an_end(robot):
    assert "speed other than zero" in failure("drive", "/cmd_vel", "--seconds", "2")
    assert "speed other than zero" in failure("drive", "/cmd_vel", "--seconds", "2", "--forward", "nan")
    assert run("drive", "/cmd_vel", "--forward", "1").exit_code == 2
    assert run("drive", "/cmd_vel", "--forward", "1", "--seconds", "61").exit_code == 2
    assert robot.untouched()


def test_stop_needs_no_yes_and_fails_when_a_goal_may_still_run(robot):
    stopped = {"goals_cancelled": {"/turn": 1}, "zero_speed_sent_to": ["/cmd_vel"], "would_not_cancel": [],
               "did_not_answer": []}
    robot.says(stopped)
    assert json.loads(run("stop").stdout) == stopped
    robot.says({**stopped, "did_not_answer": ["/arm"]})
    assert "/arm did not confirm" in failure("stop")
    robot.says({"goals_cancelled": {}, "zero_speed_sent_to": [], "would_not_cancel": [], "did_not_answer": []})
    assert "nothing to stop" in failure("stop")


# -- The robot stops when co does -----------------------------------------------------

def test_co_sends_beats_for_as_long_as_the_command_runs(robot):
    robot.says({"status": "succeeded"}, act="time.sleep(1.4); assert len(os.read(0, 64)) >= 2")
    assert run("goal", "/turn", "{}", "--yes").exit_code == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signal another program can catch")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT", "SIGHUP"])
def test_a_stopped_co_asks_for_a_stop_and_waits_for_the_answer(robot, name):
    robot.says({"status": "cancelled"}, act=f"import signal; os.kill(os.getppid(), signal.{name})\n"
                                             "while os.read(0, 64): pass  # ends only when co closes the pipe")
    result = run("goal", "/turn", "{}", "--yes")
    assert "Stopping." in result.stderr
    assert json.loads(result.stdout) == {"status": "cancelled"}


def test_the_robot_side_counts_co_as_gone_when_the_pipe_closes_or_goes_quiet(monkeypatch):
    monkeypatch.setattr(ros_side, "SILENCE", 0.3)
    ours, theirs = os.pipe()
    beats = ros_side.Beats(ours)
    for _ in range(4):
        time.sleep(0.15)
        os.write(theirs, b".")
        time.sleep(0.05)
        assert beats.alive()
    time.sleep(0.4)
    assert not beats.alive(), "quiet for longer than SILENCE"
    os.write(theirs, b".")
    time.sleep(0.05)
    assert beats.alive()
    os.close(theirs)
    time.sleep(0.05)
    assert not beats.alive(), "closed"


# -- Where ROS 2 is -------------------------------------------------------------------

@pytest.fixture
def shell(monkeypatch):
    settings = {}
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", settings.get)
    monkeypatch.setattr(ros.shutil, "which", lambda name: f"/usr/bin/{name}")
    return settings


def test_a_container_gets_the_program_as_words_and_ssh_as_one_line(shell):
    shell["ROS_SHELL"] = "docker exec -i sim /ros_entrypoint.sh"
    command = ros._command({"do": "topics"})
    assert command[:7] == ["docker", "exec", "-i", "sim", "/ros_entrypoint.sh", "python3", "-c"]
    assert json.loads(command[-1]) == {"do": "topics"}
    shell["ROS_SHELL"] = "ssh robot source /opt/ros/jazzy/setup.bash &&"
    *start, line = ros._command({"do": "topics", "goal": "it's; rm -rf"})
    assert start == ["ssh", "robot", "source", "/opt/ros/jazzy/setup.bash", "&&"]
    import shlex

    words = shlex.split(line)
    assert words[:2] == ["python3", "-c"] and json.loads(words[-1])["goal"] == "it's; rm -rf"


def test_on_this_computer_the_ros2_script_names_the_python(shell, monkeypatch, tmp_path):
    (tmp_path / "ros2").write_bytes(b"#!/usr/bin/python3\n# rest")
    monkeypatch.setattr(ros.shutil, "which", lambda name: str(tmp_path / "ros2"))
    assert ros._python() == ["/usr/bin/python3"]
    monkeypatch.setattr(ros.shutil, "which", lambda name: None)
    with pytest.raises(api.ExperimentError, match="There is no ros2 command"):
        ros._python()
    shell["ROS_SHELL"] = "podman exec -i sim /ros_entrypoint.sh"
    with pytest.raises(api.ExperimentError, match="There is no podman"):
        ros._command({"do": "topics"})


# -- Messages as JSON -----------------------------------------------------------------

class Message:
    def __init__(self, **fields):
        self.__dict__.update(fields)

    def get_fields_and_field_types(self):
        return dict.fromkeys(self.__dict__)


def test_a_message_becomes_json_that_any_parser_reads():
    scan = Message(header=Message(frame="base"), ranges=array("f", [1.5, math.inf, math.nan]), ok=True, raw=b"\x01\x02")
    out = ros_side.plain(scan, 100)
    assert out == {"header": {"frame": "base"}, "ranges": [1.5, "inf", "nan"], "ok": True, "raw": [1, 2]}
    json.loads(json.dumps(out), parse_constant=pytest.fail)


def test_a_long_list_says_how_long_it_was():
    assert ros_side.plain(Message(ranges=list(range(360))), 2) == {
        "ranges": [0, 1, "... 360 in all; --full prints them"]}
    assert len(ros_side.plain(Message(ranges=list(range(360))), 0)["ranges"]) == 360


def test_one_part_of_a_message():
    odom = Message(pose=Message(x=2.0), ranges=[5, 6])
    assert ros_side.pick(odom, "pose.x") == 2.0
    assert ros_side.pick(odom, "ranges.1") == 6
    assert ros_side.pick(odom, None) is odom
    with pytest.raises(ros_side.RosError, match="only x"):
        ros_side.pick(odom, "pose.z")
    with pytest.raises(ros_side.RosError):
        ros_side.pick(odom, "ranges.9")

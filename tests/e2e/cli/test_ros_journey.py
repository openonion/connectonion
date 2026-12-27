"""`co ros` (#4201) with a real ROS 2 and its turtle simulator: look, move, and stop in every way a command can end.

It needs a running simulator, so it runs only on request. CO_ROS_E2E is the ROS_SHELL that reaches it:

    docker run -d --name turtle -e QT_QPA_PLATFORM=offscreen osrf/ros:jazzy-desktop ros2 run turtlesim turtlesim_node
    CO_ROS_E2E='docker exec -i turtle /ros_entrypoint.sh' pytest tests/e2e/cli/test_ros_journey.py
"""

import json
import os
import signal
import subprocess
import sys
import time

import pytest

SHELL = os.environ.get("CO_ROS_E2E")
TURN = "/turtle1/rotate_absolute"

pytestmark = [pytest.mark.skipif(not SHELL, reason="needs a ROS 2 simulator; set CO_ROS_E2E"), pytest.mark.timeout(240)]


def start(*args):
    return subprocess.Popen([sys.executable, "-m", "connectonion.cli.main", "ros", *args], text=True,
                            env={**os.environ, "ROS_SHELL": SHELL}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def co(*args):
    command = start(*args)
    out, error = command.communicate(timeout=60)
    return Result(command.returncode, out, error)


class Result:
    def __init__(self, code, out, error):
        self.code, self.error = code, error
        self.answer = json.loads(out) if out.strip() else None


def heading():
    return co("read", "/turtle1/pose", "--field", "theta").answer


def wait_until_it_turns():
    while heading() < 0.05:
        pass


def assert_still():
    before = heading()
    time.sleep(1)
    assert heading() == pytest.approx(before, abs=1e-6), "the turtle is still turning"


@pytest.fixture(autouse=True)
def facing_east():
    assert co("goal", TURN, "{theta: 0}", "--yes").answer["status"] == "succeeded"


def test_look_then_reach_a_goal():
    assert "/turtle1/cmd_vel" in [one["topic"] for one in co("topics").answer]
    assert co("actions").answer[0]["goal"] == {"theta": 0.0}
    preview = co("goal", TURN, "{theta: 1}").answer
    assert "radians" in preview["goal_fields"]
    assert heading() == pytest.approx(0, abs=0.05), "a preview moves nothing"
    assert co("goal", TURN, "{theta: 1}", "--yes").answer["status"] == "succeeded"
    assert heading() == pytest.approx(1, abs=0.05)


def test_a_silent_topic_and_a_wrong_field_say_what_to_do():
    assert "Next: co ros topics" in co("read", "/turtle1/cmd_vel").error
    assert '{"theta": 0.0}' in co("goal", TURN, "{thet: 1}").error


def test_a_goal_over_its_limit_is_cancelled():
    result = co("goal", TURN, "{theta: 3}", "--yes", "--limit", "1")
    assert (result.code, result.answer["status"]) == (1, "cancelled")
    assert_still()


@pytest.mark.parametrize("name", ["SIGTERM", "SIGKILL"])
@pytest.mark.parametrize("move", [("goal", TURN, "{theta: 3.1}"),
                                  ("drive", "/turtle1/cmd_vel", "--seconds", "30", "--turn", "0.3")])
def test_the_robot_stops_when_co_is_killed(name, move):
    for _ in range(5):  # a turn lasts 3 seconds, so on a busy computer it can be over before the kill
        moving = start(*move, "--yes")
        wait_until_it_turns()
        moving.send_signal(getattr(signal, name))
        moving.communicate(timeout=20)
        time.sleep(0.5)
        if heading() < 3:
            break
        assert co("goal", TURN, "{theta: 0}", "--yes").answer["status"] == "succeeded"
    else:
        pytest.fail("the turtle turned to the end every time")
    assert_still()


def test_stop_ends_what_another_command_started():
    driving = start("drive", "/turtle1/cmd_vel", "--seconds", "30", "--turn", "0.3", "--yes")
    wait_until_it_turns()
    assert "/turtle1/cmd_vel" in co("stop").answer["zero_speed_sent_to"]
    assert "co ros stop" in json.loads(driving.communicate(timeout=20)[0])["ended"]
    assert_still()

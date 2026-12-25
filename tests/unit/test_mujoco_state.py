"""Where the robot is, checked against poses whose answer is known."""

import math
from importlib.util import find_spec
from pathlib import Path

import pytest

from connectonion.mujoco_sim import simulation
from connectonion.mujoco_sim.state import Describer

pytestmark = pytest.mark.skipif(find_spec("mujoco") is None, reason="needs the mujoco extra")
HOPPER = Path(__file__).parents[1] / "fixtures/mujoco/hopper.xml"


@pytest.fixture
def sim(tmp_path):
    return simulation.create(HOPPER, tmp_path / "a.sim")


def now(sim):
    return Describer(sim).describe(sim.now())


def turned(sim, axis, degrees):
    half = math.radians(degrees) / 2
    sim.data.qpos[3:7] = [math.cos(half), *(math.sin(half) * part for part in axis)]
    return now(sim)["base"]


def test_the_robot_is_the_body_with_joints_and_the_ball_is_an_object(sim):
    found = now(sim)
    assert found["base"]["body"] == "torso" and list(found["objects"]) == ["ball"]
    assert found["joints"] == {"left_hip": 0.0, "right_hip": 0.0}
    assert found["control_ranges"] == {"left_hip": [-0.8, 0.8], "right_hip": [-0.8, 0.8]}
    assert len(found["sensors"]["gyro"]) == 3 and found["sites"]["head"][2] == pytest.approx(0.36)


@pytest.mark.parametrize("axis, degrees, tilt, heading", [
    ((1, 0, 0), 30, 30, 0), ((0, 1, 0), 90, 90, None), ((1, 0, 0), 180, 180, None), ((0, 0, 1), 45, 0, 45),
    ((0, 0, 1), -120, 0, -120)])
def test_tilt_and_heading(sim, axis, degrees, tilt, heading):
    base = turned(sim, axis, degrees)
    assert base["tilt_degrees"] == pytest.approx(tilt, abs=0.1)
    if heading is not None:
        assert base["heading_degrees"] == pytest.approx(heading, abs=0.1)


def test_velocity_is_in_the_world_and_not_in_the_body(sim):
    sim.data.qvel[:3] = [0.5, 0, 0]
    half = math.radians(90) / 2
    sim.data.qpos[3:7] = [math.cos(half), 0, 0, math.sin(half)]
    assert now(sim)["base"]["velocity"] == [0.5, 0.0, 0.0]


def test_a_standing_robot_rests_its_weight_on_the_ground(sim):
    sim.advance(1000)
    on_ground = {pair["body"]: pair["newtons"] for pair in now(sim)["touching"] if pair["on"] == "world"}
    assert set(on_ground) == {"left_leg", "right_leg", "ball"}
    assert on_ground["left_leg"] + on_ground["right_leg"] == pytest.approx(1.5 * 9.81, rel=0.02)


def test_a_robot_that_is_bolted_down_has_no_base_and_nameless_parts_get_a_number(tmp_path):
    (tmp_path / "arm.xml").write_text(
        '<mujoco><worldbody><body><joint type="hinge" axis="0 1 0"/><geom size="0.1"/><body pos="0 0 .3">'
        '<joint name="wrist" type="ball"/><geom size="0.05"/></body></body></worldbody></mujoco>')
    found = now(simulation.create(tmp_path / "arm.xml", tmp_path / "a.sim"))
    assert "base" not in found and found["objects"] == {}
    assert found["joints"] == {"joint0": 0.0, "wrist": [1.0, 0.0, 0.0, 0.0]}
    assert found["controls"] == {}


def test_a_pose_that_leans_is_not_upright(tmp_path):
    robot = tmp_path / "robot.xml"
    robot.write_text(HOPPER.read_text().replace("0 0 0.31 1 0 0 0 0.3 0.3", "0 0 0.31 0.9659 0 0.2588 0 0.3 0.3"))
    assert now(simulation.create(robot, tmp_path / "a.sim", "bent"))["base"]["tilt_degrees"] == pytest.approx(30, abs=0.1)


def test_it_says_what_each_control_asks_for(tmp_path):
    robot = tmp_path / "robot.xml"
    robot.write_text(HOPPER.read_text().replace("</actuator>", """
      <motor name="push" joint="left_hip"/><velocity name="spin" joint="left_hip" kv="3"/>
      <general name="odd" joint="left_hip" gaintype="affine" gainprm="1 2 3"/></actuator>"""))
    assert now(simulation.create(robot, tmp_path / "a.sim"))["control_means"] == {
        "left_hip": "position of left_hip", "right_hip": "position of right_hip", "push": "force on left_hip",
        "spin": "speed of left_hip", "odd": "see the robot file, for left_hip"}

"""A simulation in a file: it comes back exactly, goes back in time, and is never half-written or silently wrong."""

import shutil
from importlib.util import find_spec
from pathlib import Path

import pytest

from connectonion.mujoco_sim import SimulationError, simulation

pytestmark = pytest.mark.skipif(find_spec("mujoco") is None, reason="needs the mujoco extra")
HOPPER = Path(__file__).parents[1] / "fixtures/mujoco/hopper.xml"


@pytest.fixture
def robot(tmp_path):
    return Path(shutil.copy(HOPPER, tmp_path / "hopper.xml"))


@pytest.fixture
def sim(robot, tmp_path):
    made = simulation.create(robot, tmp_path / "a.sim")
    made.save()
    return made


@pytest.fixture(autouse=True, scope="module")
def _numpy():
    global numpy
    numpy = pytest.importorskip("numpy")


def test_two_short_steps_end_where_one_long_step_does(sim, tmp_path):
    other = simulation.create(HOPPER, tmp_path / "b.sim")
    other.hold({"left_hip": 0.5})
    other.advance(400)
    sim.hold({"left_hip": 0.5})
    sim.advance(130)
    sim.save()
    again = simulation.read(sim.path)
    again.advance(270)
    assert numpy.array_equal(again.vector(), other.vector())


def test_reading_the_state_does_not_change_what_happens_next(sim, tmp_path):
    other = simulation.create(HOPPER, tmp_path / "b.sim")
    for _ in range(40):
        sim.now()
        sim.advance(10)
    other.advance(400)
    assert numpy.array_equal(sim.vector(), other.vector())


def test_a_copy_of_the_file_is_its_own_simulation(sim, tmp_path):
    copy = Path(shutil.copy(sim.path, tmp_path / "copy.sim"))
    moved = simulation.read(copy)
    moved.advance(100)
    moved.save()
    assert simulation.read(sim.path).time == 0
    assert simulation.read(copy).time == pytest.approx(0.2)


def test_rewind_goes_to_the_frame_before_and_the_same_future_follows(sim):
    sim.hold({"left_hip": 0.6})
    sim.advance(500)
    end, count = sim.vector(), len(sim.frames)
    sim.rewind(0.5)
    assert 0.46 < sim.time < 0.5001 and len(sim.frames) < count
    sim.advance(round((1.0 - sim.time) / 0.002))
    assert numpy.allclose(sim.vector(), end, atol=1e-12)


@pytest.mark.parametrize("moment", [1.5, 99])
def test_there_is_no_way_forward_with_rewind(sim, moment):
    sim.advance(100)
    with pytest.raises(SimulationError, match="0.00 to 0.20 s"):
        sim.rewind(moment)


def test_only_the_last_two_minutes_of_frames_are_kept(sim, monkeypatch):
    monkeypatch.setattr(simulation, "MAX_FRAMES", 5)
    sim.advance(500)
    assert len(sim.frames) == 5 and sim.times()[-1] > 0.9


def test_a_pose_named_home_is_the_start_and_others_have_to_be_asked_for(robot, tmp_path):
    assert simulation.create(robot, tmp_path / "x.sim").key == ""
    bent = simulation.create(robot, tmp_path / "y.sim", "bent")
    assert bent.data.ctrl.tolist() == [0.3, 0.3]
    robot.write_text(robot.read_text().replace('key name="bent"', 'key name="home"'))
    assert simulation.create(robot, tmp_path / "z.sim").key == "home"
    with pytest.raises(SimulationError, match="It has home"):
        simulation.create(robot, tmp_path / "w.sim", "sitting")


def test_a_control_out_of_range_is_limited_and_said(sim):
    assert sim.hold({"left_hip": 3, "right_hip": 0.1}) == {"left_hip": (3.0, -0.8, 0.8)}
    assert sim.data.ctrl.tolist() == [0.8, 0.1]


@pytest.mark.parametrize("controls, words", [
    ({"left_hp": 1}, "Did you mean left_hip"), ({"arm": 1}, "It has left_hip, right_hip"),
    ({"left_hip": "fast"}, "must be a number"), ({"left_hip": float("nan")}, "finite")])
def test_a_wrong_control_says_what_would_be_right(sim, controls, words):
    with pytest.raises(SimulationError, match=words):
        sim.hold(controls)


def test_a_simulation_that_blows_up_says_so_instead_of_starting_again(sim, monkeypatch):
    monkeypatch.chdir(sim.path.parent)
    sim.data.qvel[:] = 1e12
    with pytest.raises(SimulationError, match="blew up at 0.000 s"):
        sim.advance(50)
    assert not list(sim.path.parent.glob("MUJOCO_LOG*"))


def test_load_never_replaces_a_simulation(sim, robot):
    with pytest.raises(SimulationError, match="Next: co mujoco reset"):
        simulation.create(robot, sim.path)


def test_an_edited_robot_needs_a_reset_and_reset_reads_it(sim, robot):
    sim.advance(100)
    sim.save()
    robot.write_text(robot.read_text().replace('kp="20"', 'kp="40"'))
    with pytest.raises(SimulationError, match="Next: co mujoco reset"):
        simulation.read(sim.path)
    fresh = simulation.restart(sim.path)
    fresh.save()
    assert simulation.read(sim.path).model.actuator_gainprm[0][0] == 40 and fresh.time == 0


def test_two_writers_do_not_lose_each_others_work(sim):
    first, second = simulation.read(sim.path), simulation.read(sim.path)
    first.advance(10)
    first.save()
    second.advance(20)
    with pytest.raises(SimulationError, match="Another command changed"):
        second.save()
    assert simulation.read(sim.path).time == pytest.approx(0.02)


def test_a_failed_save_leaves_the_old_file_and_no_scraps(sim, monkeypatch):
    before = sim.path.read_bytes()
    monkeypatch.setattr(simulation.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    sim.advance(10)
    with pytest.raises(OSError):
        sim.save()
    assert sim.path.read_bytes() == before
    assert [file.name for file in sim.path.parent.glob(".*")] == []


@pytest.mark.parametrize("content", [b"", b"not a zip", b"PK\x03\x04broken"])
def test_something_else_in_the_file_is_refused(tmp_path, content):
    (tmp_path / "odd.sim").write_bytes(content)
    with pytest.raises(SimulationError, match="is not a simulation"):
        simulation.read(tmp_path / "odd.sim")


def test_a_file_that_would_run_code_when_unpickled_is_refused(tmp_path):
    with open(tmp_path / "evil.sim", "wb") as file:
        numpy.savez(file, about=numpy.array([print], dtype=object), state=[0], frames=[[0]])
    with pytest.raises(SimulationError, match="is not a simulation"):
        simulation.read(tmp_path / "evil.sim")


def test_missing_and_broken_robot_files(tmp_path):
    with pytest.raises(SimulationError, match="mujoco_menagerie"):
        simulation.create(tmp_path / "none.xml", tmp_path / "a.sim")
    (tmp_path / "bad.xml").write_text("<mujoco><worldbody><geom/></worldbody></mujoco>")
    with pytest.raises(SimulationError, match="MuJoCo can't read"):
        simulation.create(tmp_path / "bad.xml", tmp_path / "a.sim")
    with pytest.raises(SimulationError, match="Next: co mujoco load"):
        simulation.read(tmp_path / "none.sim")

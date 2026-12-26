"""Driving a robot with a function from a file: what it is given, what it may return, and how a mistake reads."""

from importlib.util import find_spec
from pathlib import Path

import pytest

from connectonion.mujoco_sim import SimulationError, controller, simulation

pytestmark = pytest.mark.skipif(find_spec("mujoco") is None, reason="needs the mujoco extra")
HOPPER = Path(__file__).parents[1] / "fixtures/mujoco/hopper.xml"


@pytest.fixture
def sim(tmp_path):
    return simulation.create(HOPPER, tmp_path / "a.sim")


def drive(sim, tmp_path, code, seconds=0.5, rate=50):
    (tmp_path / "gait.py").write_text(code)
    return controller.run(sim, controller.load(tmp_path / "gait.py"), seconds, rate)


def test_it_is_called_at_the_rate_and_sees_the_state(sim, tmp_path):
    seen = tmp_path / "seen"
    drive(sim, tmp_path, f"""
def control(state):
    with open({str(seen)!r}, "a") as file:
        file.write(f"{{state['time']}} {{sorted(state['joints'])}}\\n")
    return {{"left_hip": 0.2}}
""", seconds=0.1)
    assert seen.read_text().splitlines() == [f"{t} ['left_hip', 'right_hip']" for t in (0.0, 0.02, 0.04, 0.06, 0.08)]
    assert sim.time == pytest.approx(0.1) and sim.data.ctrl[0] == 0.2


@pytest.mark.parametrize("rate, real", [(50, 50), (60, 62.5), (2000, 500)])
def test_it_says_the_rate_it_really_ran_at(sim, tmp_path, rate, real):
    assert drive(sim, tmp_path, "def control(state): return {}", rate=rate)["control_rate"] == real


def test_none_stops_the_run(sim, tmp_path):
    found = drive(sim, tmp_path, "def control(state):\n    return {} if state['time'] < 0.1 else None\n")
    assert found["stopped_by_controller"] and found["to"] == pytest.approx(0.1)


def test_a_fall_is_in_the_summary(sim, tmp_path):
    found = drive(sim, tmp_path, "def control(state):\n    kick = 0.8 if state['time'] < 0.5 else -0.8\n"
                  "    return {'left_hip': kick, 'right_hip': kick}", seconds=2)
    assert found["most_tilt"]["degrees"] > 60 and 0 < found["tilt_passed_60_degrees_at"] < 2
    assert found["lowest_height"]["metres"] < 0.2
    assert found["share_of_time_touching"]["ball on world"] > 0.9


def test_out_of_range_is_limited_and_counted(sim, tmp_path):
    found = drive(sim, tmp_path, "def control(state): return {'left_hip': -9 if state['time'] < 0.1 else 0}", seconds=0.2)
    assert found["asked_out_of_range"] == {"left_hip": {"furthest": -9, "share_of_time": 0.5}}


def test_a_file_next_to_the_controller_can_be_imported_and_print_goes_to_stderr(sim, tmp_path, capsys):
    (tmp_path / "mujoco_test_helper.py").write_text("SPEED = 0.1\n")
    drive(sim, tmp_path, "from mujoco_test_helper import SPEED\nprint('hello')\ndef control(state): return {'left_hip': SPEED}")
    assert sim.data.ctrl[0] == 0.1
    said = capsys.readouterr()
    assert said.out == "" and "hello" in said.err


@pytest.mark.parametrize("code, words", [
    ("def control(state):\n    x = 1\n    return state['knee']\n", r"At 0.000 s gait.py, line 3: KeyError: 'knee'"),
    ("def control(state) return 1", r"gait.py, line 1: SyntaxError"),
    ("import nothing_like_this", r"gait.py, line 1: ModuleNotFoundError"),
    ("def walk(state): return {}", r"no control function"),
    ("def control(state): return 0.3", r"must return a dict .* It returned float"),
    ("def control(state): return {'left_hipp': 1}", r"Did you mean left_hip")])
def test_a_mistake_names_the_line_or_the_fix(sim, tmp_path, code, words):
    with pytest.raises(SimulationError, match=words):
        drive(sim, tmp_path, code)


def test_a_missing_controller_shows_the_form(tmp_path):
    with pytest.raises(SimulationError, match="def control"):
        controller.load(tmp_path / "none.py")

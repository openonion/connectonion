"""The co mujoco commands as an agent meets them: one JSON object on stdout, words and Next: on stderr, exit codes."""

import json
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest
from click import unstyle
from typer.testing import CliRunner

from connectonion.cli.commands import command_tips
from connectonion.cli.main import app

HOPPER = Path(__file__).parents[1] / "fixtures/mujoco/hopper.xml"
simulator = pytest.mark.skipif(find_spec("mujoco") is None, reason="needs the mujoco extra")


@pytest.fixture
def co(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(command_tips, "success_tips_enabled", lambda: True)   # Windows shows them in a terminal only
    shutil.copy(HOPPER, "robot.xml")
    return lambda *args: CliRunner().invoke(app, ["mujoco", *args])


@pytest.fixture
def loaded(co):
    assert co("load", "robot.xml", "a.sim").exit_code == 0
    return co


@simulator
def test_load_prints_what_a_controller_needs_and_names_the_next_command(co):
    done = co("load", "robot.xml", "a.sim")
    found = json.loads(done.stdout)
    assert found["control_ranges"] == {"left_hip": [-0.8, 0.8], "right_hip": [-0.8, 0.8]}
    assert found["poses"] == ["bent"] and found["pose"] is None and found["cameras"] == ["side"]
    assert "Next: co mujoco look a.sim" in done.stderr
    again = co("load", "robot.xml", "a.sim")
    assert again.exit_code == 1 and again.stdout == "" and "Next: co mujoco reset a.sim" in again.stderr


@simulator
def test_step_holds_a_control_until_it_is_set_again(loaded):
    assert json.loads(loaded("step", "a.sim", "left_hip=-0.3", "--for", "0.1").stdout)["controls"]["left_hip"] == -0.3
    found = json.loads(loaded("step", "a.sim", "--for", "0.1", "right_hip=0.2").stdout)
    assert found["controls"] == {"left_hip": -0.3, "right_hip": 0.2} and found["time"] == 0.2


@simulator
@pytest.mark.parametrize("words, code, said", [
    (["left_hip=2", "--for", "1"], 1, "left_hip takes -0.8 to 0.8, not 2"), (["left_hip", "--for", "1"], 1, "CONTROL=VALUE"),
    (["knee=1", "--for", "1"], 1, "It has left_hip, right_hip"), (["--for", "0"], 2, "more than 0"),
    (["--for", "601"], 2, "at most 600"), ([], 2, "--for")])
def test_a_refused_step_changes_nothing(loaded, words, code, said):
    before = Path("a.sim").read_bytes()
    done = loaded("step", "a.sim", *words)
    assert done.exit_code == code and said in unstyle(done.stderr) and done.stdout == ""
    assert Path("a.sim").read_bytes() == before


@simulator
def test_state_is_what_a_controller_is_given(loaded):
    Path("gait.py").write_text("import json\ndef control(state):\n    open('seen.json', 'w').write(json.dumps(state))\n")
    printed = json.loads(loaded("state", "a.sim").stdout)
    assert loaded("run", "a.sim", "gait.py", "--for", "1").exit_code == 0
    assert json.loads(Path("seen.json").read_text()) == printed


@simulator
def test_run_then_draw_the_part_that_ran(loaded):
    loaded("step", "a.sim", "--for", "0.5")
    Path("gait.py").write_text("def control(state): return {'left_hip': 0.1}")
    done = loaded("run", "a.sim", "gait.py", "--for", "0.5")
    found = json.loads(done.stdout)
    assert (found["from"], found["to"], found["state"]["time"]) == (0.5, 1.0, 1.0)
    assert "Next: co mujoco frames a.sim --start 0.5" in done.stderr


@simulator
def test_a_controller_that_fails_saves_nothing(loaded):
    before = Path("a.sim").read_bytes()
    Path("gait.py").write_text("def control(state): return {'left_hip': 1 / (0.1 - state['time'])} if state['time'] < 0.2 else {}")
    done = loaded("run", "a.sim", "gait.py", "--for", "1", "--rate", "10")
    assert done.exit_code == 1 and "ZeroDivisionError" in done.stderr and "Nothing was saved" in done.stderr
    assert Path("a.sim").read_bytes() == before


@simulator
def test_reset_goes_back(loaded):
    loaded("step", "a.sim", "--for", "1")
    assert json.loads(loaded("rewind", "a.sim", "0.5").stdout)["time"] == pytest.approx(0.5, abs=0.04)
    assert loaded("rewind", "a.sim", "0.9").exit_code == 1   # that second is gone
    assert json.loads(loaded("reset", "a.sim", "--pose", "bent").stdout)["joints"]["left_hip"] == 0.3
    assert json.loads(loaded("reset", "a.sim").stdout)["joints"]["left_hip"] == 0.3   # a chosen pose stays chosen


@simulator
@pytest.mark.parametrize("words, code, said", [
    (["look", "a.sim", "--out", "a.jpg"], 1, "must end in .png"), (["look", "a.sim", "--size", "big"], 2, "960x720"),
    (["film", "a.sim", "none/a.gif"], 1, "no such folder"), (["film", "a.sim", "a.png"], 1, ".gif or .mp4"), (["look", "a.sim", "--from", "below"], 1, "No view")])
def test_a_picture_that_cannot_be_made(loaded, words, code, said):
    done = loaded(*words)
    assert done.exit_code == code and said in unstyle(done.stderr)


@simulator
def test_a_path_with_a_space_can_be_copied_from_the_next_line(co):
    Path("my robots").mkdir()
    done = co("load", "robot.xml", "my robots/a.sim")
    assert f'Next: co mujoco look "{Path("my robots/a.sim")}"' in done.stderr


def test_without_mujoco_it_says_how_to_get_it(co, monkeypatch):
    monkeypatch.setitem(sys.modules, "mujoco", None)
    monkeypatch.setitem(sys.modules, "numpy", None)
    for words in (["load", "robot.xml", "a.sim"], ["state", "a.sim"], ["reset", "a.sim"]):
        done = co(*words)
        assert done.exit_code == 1 and "pip install 'connectonion[mujoco]'" in done.stderr


@simulator
def test_a_disk_error_is_one_line(loaded, monkeypatch):
    from connectonion.mujoco_sim import simulation
    monkeypatch.setattr(simulation.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("No space left on device")))
    done = loaded("step", "a.sim", "--for", "0.1")
    assert done.exit_code == 1 and done.stderr.splitlines()[0] == "No space left on device"

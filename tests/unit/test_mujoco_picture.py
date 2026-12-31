"""Pictures of a simulation, drawn for real. A computer that can't draw without a screen skips them."""

import shutil
from importlib.util import find_spec
from pathlib import Path

import pytest
from PIL import Image

from connectonion.mujoco_sim import SimulationError, picture, simulation

pytestmark = pytest.mark.skipif(find_spec("mujoco") is None, reason="needs the mujoco extra")
HOPPER = Path(__file__).parents[1] / "fixtures/mujoco/hopper.xml"


@pytest.fixture
def sim(tmp_path):
    made = simulation.create(HOPPER, tmp_path / "a.sim")
    try:
        with picture.Painter(made, "corner", 64, 64):
            pass
    except SimulationError as error:
        pytest.skip(str(error))
    return made


def orange(image) -> list:
    """Where the torso's orange is: the pixels' x and y."""
    return [(x, y) for x in range(image.width) for y in range(image.height)
            if (lambda r, g, b: r > 60 and r - b > 40)(*image.getpixel((x, y))[:3])]


@pytest.mark.parametrize("view", [*picture.VIEWS, "side"])
def test_the_robot_is_in_the_middle_of_every_view(sim, tmp_path, view):
    picture.look(sim, view, 160, 120, tmp_path / "a.png")
    image = Image.open(tmp_path / "a.png")
    seen = orange(image)
    assert image.size == (160, 120) and len(seen) > 40
    if view != "side":   # the robot file's own camera points where it wants
        assert abs(sum(x for x, _ in seen) / len(seen) - 80) < 25


def test_the_camera_follows_a_robot_that_went_away(sim, tmp_path):
    sim.data.qpos[0] = 3
    picture.look(sim, "left", 160, 120, tmp_path / "a.png")
    assert len(orange(Image.open(tmp_path / "a.png"))) > 40


def test_a_sheet_has_the_first_and_last_frame(sim, tmp_path):
    sim.advance(500)
    times = picture.frames(sim, "left", 80, 64, tmp_path / "a.png", 0, sim.time, 6)
    assert len(times) == 6 and times[0] == 0 and times[-1] > 0.95
    assert Image.open(tmp_path / "a.png").size == (4 * 80, 2 * 64)


def test_a_gif_plays_as_fast_as_the_simulation_did(sim, tmp_path):
    sim.advance(500)
    picture.film(sim, "left", 80, 64, tmp_path / "a.gif", 0, 1)
    with Image.open(tmp_path / "a.gif") as film:
        length = 0
        for frame in range(film.n_frames):
            film.seek(frame)
            length += film.info["duration"]
    assert length == pytest.approx(1000, abs=120)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_an_mp4(sim, tmp_path):
    sim.advance(100)
    picture.film(sim, "left", 81, 65, tmp_path / "a.mp4", 0, 1)
    assert b"ftyp" in (tmp_path / "a.mp4").read_bytes()[:16]
    with pytest.raises(SimulationError, match="ffmpeg couldn't write"):
        picture.film(sim, "left", 81, 65, tmp_path / "none" / "a.mp4", 0, 1)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_film_that_cannot_be_drawn_does_not_leave_ffmpeg_waiting(sim, tmp_path):
    with pytest.raises(SimulationError, match="No view"):
        picture.film(sim, "behind", 80, 64, tmp_path / "a.mp4", 0, 1)


def test_without_ffmpeg_it_names_what_works(sim, tmp_path, monkeypatch):
    monkeypatch.setattr(picture.shutil, "which", lambda name: None)
    with pytest.raises(SimulationError, match="A .gif works"):
        picture.film(sim, "left", 80, 64, tmp_path / "a.mp4", 0, 1)


def test_a_view_or_a_time_that_is_not_there(sim, tmp_path):
    with pytest.raises(SimulationError, match="Use side, corner, front"):
        picture.look(sim, "behind", 80, 64, tmp_path / "a.png")
    with pytest.raises(SimulationError, match="0.00 to 0.00 s"):
        picture.film(sim, "left", 80, 64, tmp_path / "a.gif", 5, 6)

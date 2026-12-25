"""
Purpose: Draw a simulation: one moment, its past as one sheet of frames, or a film
LLM-Note:
  Dependencies: imports from [shutil, subprocess, numpy, Pillow, mujoco (extra), mujoco_sim/simulation.py, state.py] | imported by [cli/commands/mujoco_commands.py] | tested by [tests/unit/test_mujoco_picture.py]
  Data flow: Simulation → camera from a view → MuJoCo's offscreen renderer → Pillow image → file
  State/Effects: writes the picture; MP4 runs ffmpeg; opens no window
  Errors: SimulationError naming what is missing when this computer can't draw
"""

import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import SimulationError
from .simulation import FRAMES_PER_SECOND, engine, names
from .state import Describer, base_body

# Where the camera stands, as MuJoCo's (azimuth, elevation). x is forward, y is left, z is up.
VIEWS = {"corner": (135, -20), "front": (180, -10), "back": (0, -10), "left": (-90, -10), "right": (90, -10),
         "top": (90, -89)}
CANT_DRAW = {
    "linux": "On Debian or Ubuntu run: apt-get install -y libegl1 libgl1-mesa-dri  (without a graphics driver: "
             "libosmesa6, with MUJOCO_GL=osmesa set)",
    "darwin": "It may be a virtual Mac without a graphics card. Try it with MUJOCO_GL=glfw set.",
    "win32": "It needs a graphics driver with OpenGL, which a remote or virtual Windows often lacks.",
}


def _cannot_draw(error) -> SimulationError:
    system = "linux" if sys.platform.startswith("linux") else sys.platform
    return SimulationError(f"This computer can't draw 3D here: {str(error).strip().rstrip('.')}. "
                           f"{CANT_DRAW.get(system, '')}\nEverything but look, frames and film works without it.")


class Painter:
    """Draws moments of one simulation from one view. Use it in a `with`, because a renderer holds graphics memory."""

    def __init__(self, simulation, view: str, width: int, height: int):
        self.simulation, self.model, self.base = simulation, simulation.model, base_body(simulation.model)
        self.view, self.size = self._view(view), (width, height)

    def _view(self, view):
        cameras = names(self.model, "cam")
        if view not in cameras and view not in VIEWS:
            raise SimulationError(f"No view {view!r}. Use {', '.join([*cameras, *VIEWS])}.")
        return view

    def __enter__(self):
        mujoco = engine()
        window = mujoco.GLContext.__module__.endswith("glfw")
        if (window and sys.platform.startswith("linux") and not os.environ.get("DISPLAY")
                and not os.environ.get("WAYLAND_DISPLAY")):
            raise _cannot_draw("it has neither a screen nor EGL or OSMesa")   # MuJoCo would crash
        width, height = self.size
        screen = self.model.vis.global_
        screen.offwidth, screen.offheight = max(screen.offwidth, width), max(screen.offheight, height)
        try:
            # The two attributes let a renderer that failed halfway be thrown away without a second error on stderr.
            half_built = {"_gl_context": None, "_mjr_context": None}
            self.renderer = type("Renderer", (mujoco.Renderer,), half_built)(self.model, height, width)
        except Exception as error:   # each graphics library fails with an exception class of its own
            raise _cannot_draw(error) from None
        return self

    def __exit__(self, *_):
        self.renderer.close()

    def _camera(self, data):
        if self.view in names(self.model, "cam"):
            return names(self.model, "cam").index(self.view)
        mujoco = engine()
        camera = mujoco.MjvCamera()
        camera.type = mujoco.mjtCamera.mjCAMERA_FREE
        camera.azimuth, camera.elevation = VIEWS[self.view]
        centre, radius = self._robot(data)
        camera.lookat[:] = centre
        camera.distance = radius / math.sin(math.radians(self.model.vis.global_.fovy) / 2) * 1.1
        return camera

    def _robot(self, data):
        """The middle of the robot and how far it reaches, without the floor and without other things."""
        import numpy
        mujoco = engine()
        shapes = [geom for geom in range(self.model.ngeom)
                  if self.model.geom_type[geom] != mujoco.mjtGeom.mjGEOM_PLANE
                  and (self.base is None or self.model.body_rootid[self.model.geom_bodyid[geom]]
                       == self.model.body_rootid[self.base])]
        if not shapes:
            return self.model.stat.center, max(self.model.stat.extent, 1e-3)
        places, reach = data.geom_xpos[shapes], self.model.geom_rbound[shapes]
        centre = (numpy.min(places - reach[:, None], axis=0) + numpy.max(places + reach[:, None], axis=0)) / 2
        return centre, max(float(numpy.max(numpy.linalg.norm(places - centre, axis=1) + reach)), 1e-3)

    def paint(self, vector):
        from PIL import Image
        data = self.simulation.at(vector)
        self.renderer.update_scene(data, camera=self._camera(data))
        return Image.fromarray(self.renderer.render())


def _label(image, words: str):
    from PIL import ImageDraw, ImageFont
    size = max(11, image.width // 28)
    draw, font = ImageDraw.Draw(image), ImageFont.load_default(size)
    box = draw.textbbox((size // 2, size // 3), words, font=font)
    draw.rectangle((0, 0, box[2] + size // 2, box[3] + size // 3), fill="black")
    draw.text((size // 2, size // 3), words, fill="white", font=font)
    return image


def look(simulation, view: str, width: int, height: int, out: Path) -> None:
    """One picture of now."""
    with Painter(simulation, view, width, height) as painter:
        _write(out, lambda: painter.paint(simulation.vector()).save(out))


def frames(simulation, view: str, width: int, height: int, out: Path, start: float, end: float, count: int) -> list:
    """The past between two times on one sheet, in reading order. Returns the times drawn."""
    from PIL import Image
    kept = _spread(_between(simulation, start, end), count)
    columns = min(4, len(kept))
    sheet = Image.new("RGB", (columns * width, math.ceil(len(kept) / columns) * height), "white")
    for index, image in enumerate(_painted(simulation, view, width, height, kept)):
        sheet.paste(image, (index % columns * width, index // columns * height))
    _write(out, lambda: sheet.save(out))
    return [round(float(vector[0]), 3) for vector in kept]


def film(simulation, view: str, width: int, height: int, out: Path, start: float, end: float) -> tuple:
    """The past between two times as a .gif or an .mp4 at its own speed. Returns the first and last time."""
    kept = _between(simulation, start, end)
    if out.suffix.lower() == ".gif":
        kept = kept[::2]   # 15 a second: half the size, and still smooth
        _gif(_painted(simulation, view, width, height, kept), out)
    else:
        _mp4(_painted(simulation, view, width, height, kept), width, height, out)
    return round(float(kept[0][0]), 3), round(float(kept[-1][0]), 3)


def _between(simulation, start, end) -> list:
    times = simulation.times()
    kept = [vector for vector, time in zip(simulation.frames, times) if start - 1e-9 <= time <= end + 1e-9]
    if not kept:
        raise SimulationError(f"Nothing between {start:g} and {end:g} s. This simulation has "
                              f"{times[0]:.2f} to {times[-1]:.2f} s.")
    return kept


def _painted(simulation, view, width, height, kept):
    """Each moment drawn and labelled, one at a time: a long film doesn't fit in memory."""
    describer = Describer(simulation)
    with Painter(simulation, view, width, height) as painter:
        for vector in kept:
            yield _label(painter.paint(vector), _words(describer, simulation, vector))


def _spread(kept: list, count: int) -> list:
    if count >= len(kept):
        return kept
    if count == 1:
        return kept[-1:]
    return [kept[round(index * (len(kept) - 1) / (count - 1))] for index in range(count)]


def _words(describer, simulation, vector) -> str:
    data = simulation.at(vector)
    words = f"{data.time:.2f} s"
    if describer.base is not None:
        pose = describer.pose(data)
        words += f"   x {pose['position'][0]:.2f} m   tilt {pose['tilt_degrees']:.0f}°"
    return words


def _gif(images, out):
    small = (image.quantize(128) for image in images)
    first = next(small)
    _write(out, lambda: first.save(out, save_all=True, append_images=small, loop=0,
                                   duration=round(2000 / FRAMES_PER_SECOND)))


def _mp4(images, width, height, out):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SimulationError(f"{out}: an .mp4 needs ffmpeg, which isn't installed. A .gif works without it.")
    command = [ffmpeg, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
               "-r", str(FRAMES_PER_SECOND), "-i", "-", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
               str(out)]
    with tempfile.TemporaryFile() as said:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=said)
        try:
            with process.stdin:
                for image in images:
                    process.stdin.write(image.tobytes())
        except BrokenPipeError:   # it gave up; what it said comes below
            pass
        except BaseException:
            process.kill()
            raise
        finally:
            failed = process.wait()
        said.seek(0)
        if failed:
            raise SimulationError(f"ffmpeg couldn't write {out}: {said.read().decode('utf-8', 'replace').strip()[:300]}")


def _write(out, save):
    try:
        save()
    except (OSError, ValueError) as error:
        raise SimulationError(f"Can't write {out}: {error}.") from None

"""co blender (#4199): look into a 3D file, change it with a script and render it, in the user's own Blender.

Blender is not a dependency. Each command starts it once without a window, hands blender_side.py one request, and
prints what that answers. Nothing keeps running afterwards.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from enum import Enum
from pathlib import Path
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from ..command_tips import say_next
from .api import CONTACT, ISSUES, ExperimentError, emit

blender_app = typer.Typer(
    cls=_OneSuggestion,
    no_args_is_help=True,
    help="Experimental: look into a Blender file, change it with a script and render it, without opening Blender. "
         f"Problems? Write to {CONTACT} or open {ISSUES}. Scripts inside a .blend file never run. A script you pass "
         "to run has full access to this computer. No file is replaced without --yes. Setup: Blender 4.0 or later on this computer, from https://www.blender.org/download/. If co "
         "does not find it: co env set BLENDER_PATH <path>.",
    short_help="Experimental: look into a Blender file, change it with a script and render it.",
    epilog="Example: co blender inspect scene.blend  |  co blender render scene.blend --output scene.png",
)

FILE = typer.Argument(..., help="A .blend file on this computer")


class Engine(str, Enum):
    eevee = "eevee"
    cycles = "cycles"
    workbench = "workbench"


# -- The user's Blender ---------------------------------------------------------------

def _version(path: Path) -> list:
    return [int(number) for number in re.findall(r"\d+", str(path))]


def _installed() -> list:
    """Where Blender's own installers put it, oldest first."""
    if sys.platform == "darwin":
        folders = Path("/Applications"), Path.home() / "Applications"
        return [app / "Contents/MacOS/Blender" for folder in folders for app in sorted(folder.glob("Blender*.app"))]
    if sys.platform == "win32":
        folder = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
        return sorted(folder.glob("Blender */blender.exe"), key=_version)
    return []


def _blender() -> str:
    from ....environment import load_environment, setting

    load_environment()
    if chosen := setting("BLENDER_PATH"):
        path = Path(chosen).expanduser()
        path = path / "Contents/MacOS/Blender" if path.suffix == ".app" else path
        if not path.is_file():
            raise ExperimentError(f"BLENDER_PATH names {path}, and there is no such program. "
                                  "Next: co env set BLENDER_PATH <path to Blender>")
        return str(path)
    if found := shutil.which("blender"):
        return found
    if installed := [path for path in _installed() if path.is_file()]:
        return str(installed[-1])
    raise ExperimentError("Blender was not found on this computer. Install it from "
                          "https://www.blender.org/download/, or say where it is. "
                          "Next: co env set BLENDER_PATH <path to Blender>")


def _ask(do: str, **request) -> dict:
    """Run one request in Blender and return its answer."""
    program = _blender()
    with tempfile.TemporaryDirectory(prefix="co-blender-") as folder:
        answer, log = Path(folder) / "answer.json", Path(folder) / "log.txt"
        command = [program, "--background", "--disable-autoexec", "--python-exit-code", "1",
                   "--python", str(Path(__file__).with_name("blender_side.py")),
                   "--", json.dumps({"do": do, "answer": str(answer), **request})]
        with log.open("wb") as said:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT)
        if not answer.exists():
            raise _stopped(do, done.returncode, log.read_text(encoding="utf-8", errors="replace"), request.get("engine"))
        found = json.loads(answer.read_text(encoding="utf-8"))
    if "refused" in found:
        raise ExperimentError(found["refused"])
    return found


def _stopped(do: str, code: int, log: str, engine: Optional[str] = None) -> ExperimentError:
    lines = list(dict.fromkeys(line.strip() for line in log.splitlines() if line.strip()))
    # A crash on a computer without a graphics card is the usual reason, and Cycles is the way round it.
    way = ("EEVEE and Workbench need a graphics driver, which many servers lack; Cycles does not. "
           "Next: repeat with --engine cycles") if do == "render" else "Next: co blender --help"
    if engine == "cycles":
        way = ("In Blender 5 the file's compositing nodes can need a graphics driver too. Next: turn them off in a copy, "
               "with a script that sets bpy.context.scene.render.use_compositing = False, and render the copy")
    return ExperimentError(f"Blender stopped before it finished (exit code {code}). Its last lines: "
                           f"{' / '.join(lines[-4:])[-600:].rstrip('.') or 'none'}. {way}")


# -- Files ----------------------------------------------------------------------------

def _there(file: Path, suffix: str) -> str:
    path = file.expanduser().absolute()
    if not path.is_file():
        raise ExperimentError(f"There is no file {path}. Next: check the path")
    if path.suffix.lower() != suffix:
        how = (". To bring in another format, import it in a script, such as "
               "bpy.ops.wm.stl_import(filepath=...). Next: co blender run <script.py> --save <new.blend>"
               if suffix == ".blend" else ". Next: co blender run --help")
        raise ExperimentError(f"{path.name} is not a {suffix} file{how}")
    return str(path)


def _new(file: Path, option: str, suffixes: tuple, yes: bool) -> str:
    """Where to save, refused before Blender starts so that no work is lost."""
    path = file.expanduser().absolute()
    if path.suffix.lower() not in suffixes:
        raise ExperimentError(f"{option} must end in {' or '.join(suffixes[:2])}. Next: check the name")
    if not path.parent.is_dir():
        raise ExperimentError(f"{option}: there is no folder {path.parent}. Next: make it, or give another path")
    if path.exists() and not yes:
        raise ExperimentError(f"{path} is already there and stays as it is. "
                              f"Next: give another {option}, or repeat with --yes to replace it")
    return str(path)


def _q(path: str) -> str:
    return path if re.fullmatch(r"[\w./:\\+-]+", path) else f'"{path}"'


# -- Commands -------------------------------------------------------------------------

@blender_app.command("inspect", epilog="Example: co blender inspect scene.blend  |  co blender inspect city.blend --limit 20")
def blender_inspect(
    file: Path = FILE,
    limit: int = typer.Option(100, "--limit", "-n", min=1, help="Most objects, and most materials, to describe"),
):
    """Read what is in a .blend file: objects with their place and size, cameras, lights, materials, missing files. Read-only.

    Places and bounds are in world units, with Z up. bounds is the box an object fills once its modifiers are applied.
    """
    path = _there(file, ".blend")
    emit(_ask("inspect", file=path, limit=limit))
    say_next(f"co blender render {_q(path)} --output picture.png")


@blender_app.command("run", epilog="Example: co blender run add_chair.py --file scene.blend --save new.blend  |  "
                                   "co blender run make_table.py --save table.blend")
def blender_run(
    script: Path = typer.Argument(..., help="A Python script that uses bpy, Blender's own Python module"),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="Open this .blend file first. Without it, the script "
                                        "starts from Blender's default scene: a cube, a light and a camera"),
    save: Optional[Path] = typer.Option(None, "--save", "-s", help="Save the result as this .blend file. Without it, "
                                        "what the script changed is not kept"),
    yes: bool = typer.Option(False, "--yes", help="Replace the --save file if it is already there"),
):
    """Runs a Python script in Blender, at once, and prints which objects it added and removed and what it printed.

    The script has full access to this computer. When it fails, co names the line and saves nothing.
    """
    source = _there(script, ".py")
    opened = _there(file, ".blend") if file else None
    saved = _new(save, "--save", (".blend",), yes) if save else None
    found = _ask("run", script=source, file=opened, save=saved)
    emit(found)
    if saved:
        say_next(f"co blender render {_q(saved)} --output picture.png")
    else:
        say_next("the changes were not kept; to keep them, repeat with --save <new.blend>")


@blender_app.command("render", epilog="Example: co blender render scene.blend --output scene.png  |  "
                                      "co blender render scene.blend --frame 40 --percent 25 --samples 16 -o quick.png")
def blender_render(
    file: Path = FILE,
    output: Path = typer.Option(..., "--output", "-o", help="The picture to make, ending in .png or .jpg"),
    frame: Optional[int] = typer.Option(None, "--frame", help="Which frame. Default: the one the file was saved at"),
    camera: Optional[str] = typer.Option(None, "--camera", help="A camera's name from inspect. Default: the file's own"),
    engine: Optional[Engine] = typer.Option(None, "--engine", help="eevee is fast, cycles is realistic and slow, "
                                            "workbench is a plain preview. Default: the file's own"),
    percent: Optional[int] = typer.Option(None, "--percent", min=1, max=100, help="Size, as a percentage of the file's own "
                                          "width and height"),
    samples: Optional[int] = typer.Option(None, "--samples", min=1, help="Fewer is faster and grainier"),
    yes: bool = typer.Option(False, "--yes", help="Replace the picture if it is already there"),
):
    """Creates a picture of one frame and prints its path. Does not change the .blend file.

    A large scene can take minutes or hours at its own settings. Try --percent 25 --samples 16 first.
    """
    path = _there(file, ".blend")
    picture = _new(output, "--output", (".png", ".jpg", ".jpeg"), yes)
    found = _ask("render", file=path, output=picture, frame=frame, camera=camera, percent=percent, samples=samples,
                 engine=engine.value if engine else None)
    if found["scripts_not_run"]:
        typer.echo("This file has scripts or driver expressions of its own. They were not run, so the picture may "
                   "differ from what its maker sees.", err=True)
    # These exact words, alone, are how co ai knows to look at the picture.
    print(f"Screenshot saved to: {found['saved']}")

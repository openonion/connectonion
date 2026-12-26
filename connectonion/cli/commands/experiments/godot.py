"""Godot (#4296): check, run, picture, film and export a game project with Godot's own command line, no editor open.

Godot ends with exit code 0 when a script is broken, so these commands read what it printed and report that.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group

godot_app = group(
    "godot",
    "Check, run, picture, film and export a Godot game project.",
    "install Godot 4 from godotengine.org or a package manager, so that godot is on the PATH, or co env set GODOT_PATH "
    "<the program>. A project is plain text files, so write its scenes and scripts yourself. These commands run the "
    "project's own code on this computer, as opening it in Godot would",
    "shot ./game --output now.png",
    writes="run and check change nothing but Godot's import cache in the project; shot, film and export write the "
           "file you name.",
)

MAC = "/Applications/Godot.app/Contents/MacOS/Godot"
GAME_FPS, FILM_FPS = 60, 30
# "SCRIPT ERROR: what", maybe more lines, then "   at: where" and a backtrace, all of it indented. A message ends where the
# next one starts, so a line "ERROR: ..." that the game printed itself does not swallow what follows it.
SAID = re.compile(r"^(?:\w+ )*(ERROR|WARNING): (.*(?:\n(?!(?:\w+ )*(?:ERROR|WARNING): |\s+at: ).*){0,50})"
                  r"\n(\s+at: .*(?:\n +(?:GDScript backtrace|\[\d+\]).*)*)\n?", re.M)
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
# Loads every scene, script and resource inside the running project, where its autoloads exist. Godot's own
# --check-only does not know them and calls a correct script broken.
CHECK = """extends SceneTree

func _process(_delta: float) -> bool:
	for file in find("res://"):
		print("co-file ", file)
		var loaded := ResourceLoader.load(file)
		var node: Node = loaded.instantiate() if loaded is PackedScene else null
		if node:
			node.free()
	return true

func find(folder: String) -> PackedStringArray:
	var found: PackedStringArray = []
	for file in DirAccess.get_files_at(folder):
		if file.get_extension() in ["tscn", "scn", "gd", "tres", "res", "gdshader"]:
			found.append(folder.path_join(file))
	for inner in DirAccess.get_directories_at(folder):
		if not inner.begins_with("."):
			found.append_array(find(folder.path_join(inner)))
	return found
"""

PROJECT = typer.Argument(..., help="The folder that holds project.godot")
SCENE = typer.Option(None, "--scene", help="A scene in the project, such as levels/one.tscn; by default its main scene")
SECONDS = typer.Option(5, "--seconds", "-s", min=0.1, max=600, help="How much game time")
TIMEOUT = typer.Option(300, "--timeout", min=5, max=3600, help="Stop Godot after this many real seconds")


def _program() -> str:
    from ....environment import load_environment, setting

    load_environment()
    found = setting("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4") or (MAC if Path(MAC).exists() else "")
    if not found or not shutil.which(found):
        raise ExperimentError(f"Godot was not found{f' at {found}' if found else ''}. Next: install Godot 4 from "
                              "https://godotengine.org/download, then co env set GODOT_PATH <path to the program>")
    return found


def _project(folder: Path) -> Path:
    folder = folder.expanduser().absolute()
    if not (folder / "project.godot").is_file():
        raise ExperimentError(f"{folder} holds no project.godot. Next: give the folder of a Godot 4 project")
    return folder


def _scene(project: Path, scene: Optional[str]) -> list:
    if not scene:
        if "run/main_scene" not in (project / "project.godot").read_text(encoding="utf-8"):
            raise ExperimentError("The project has no main scene. Next: name one with --scene, or set run/main_scene "
                                  "in project.godot")
        return []
    inside = scene.removeprefix("res://")
    if not (project / inside).is_file():
        raise ExperimentError(f"The project has no scene {inside}. Next: give its path inside {project}")
    return [f"res://{inside}"]


def _godot(project: Path, *args, timeout: int, draw: bool = False) -> tuple:
    """Godot's exit code and everything it said, in order."""
    command = [*(_display() if draw else []), _program(), *([] if draw else ["--headless"]), "--path",
               str(project), *args]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=True) as running:
        try:
            said = running.communicate(timeout=timeout)[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            raise ExperimentError(f"Godot was still busy after {timeout} seconds and was stopped. Next: look for a loop "
                                  "that never ends in the scripts, or give a longer --timeout") from None
        finally:
            if running.poll() is None:  # the whole group, because xvfb-run leaves its screen and Godot behind
                os.killpg(running.pid, signal.SIGTERM) if os.name == "posix" else running.kill()
    return running.returncode, COLOUR.sub("", said).replace("\r\n", "\n")


def _display() -> list:
    """Godot draws nothing with --headless, so pictures need a screen; on a Linux server xvfb is one."""
    if not sys.platform.startswith("linux") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return []
    if not shutil.which("xvfb-run"):
        raise ExperimentError("Godot needs a screen to draw on. Next: apt-get install -y xvfb libgl1-mesa-dri")
    return ["xvfb-run", "-a"]


def _errors(said: str) -> list:
    """Each error once, with the line in the project when Godot names one."""
    found = []
    for kind, message, where in SAID.findall(said):
        place = re.search(r"res://[^\s\"]+:\d+", f"{where} {message}")
        error = {"error": " ".join(message.split()), "at": place.group() if place else None}
        if kind == "ERROR" and error not in found:
            found.append(error)
    return found


def _prints(said: str) -> list:
    """The last 100 lines that the game printed itself."""
    lines = SAID.sub("", said).splitlines()
    return [line for line in lines if line.strip() and not line.startswith("Godot Engine v")][-100:]


def _report(answer: dict, errors: list, code: int = 0) -> None:
    if code and not errors:
        errors = [{"error": f"Godot ended with exit code {code}", "at": None}]
    emit({"ok": not errors, **answer, "errors": errors})
    if errors:
        raise typer.Exit(1)


def _record(project: Path, scene: Optional[str], path: Path, seconds: float, timeout: int) -> list:
    """Film from the start of the game into path, or its last picture for a .png, and return the errors that came up."""
    frames = str(max(2, round(seconds * FILM_FPS)))
    _godot(project, "--import", timeout=timeout)  # a picture or model added since the last time is unknown until then
    with tempfile.TemporaryDirectory() as folder:
        _, said = _godot(project, "--write-movie", f"{folder}/film{path.suffix}", "--fixed-fps", str(FILM_FPS),
                         "--quit-after", frames, *_scene(project, scene), timeout=timeout, draw=True)
        made = sorted(Path(folder).glob(f"film*{path.suffix}"))
        if not made:
            raise ExperimentError(f"Godot drew nothing: {' '.join(said.split())[-300:]} Next: co godot run")
        shutil.move(made[-1], path)
    # Before this line Godot tries graphics drivers, and says error for each one this computer lacks.
    return _errors(said.partition("Movie Maker mode enabled")[2])


def _new_file(output: Path, suffix: str) -> Path:
    path = output.expanduser().absolute()
    if path.suffix != suffix or path.exists() or not path.parent.is_dir():
        raise ExperimentError(f"{path} must be a new {suffix} file in a folder that exists. Next: give another --output")
    return path


@godot_app.command("check", epilog="Example: co godot check ./game")
def check(project: Path = PROJECT, timeout: int = TIMEOUT):
    """Load every scene, script and resource, and list what is broken with its file and line. Changes only the import cache.

    Ends with exit code 1 when something is broken. It finds mistakes in the files; run finds those that show in play.
    """
    project = _project(project)
    _godot(project, "--import", timeout=timeout)
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder, "check.gd")
        script.write_text(CHECK, encoding="utf-8")
        code, said = _godot(project, "--script", str(script), timeout=timeout)
    parts = re.split(r"^co-file (.*)\n?", said, flags=re.M)  # what came first, then a file, what it said, a file, ...
    errors = _errors(parts[0])
    for file, about in zip(parts[1::2], parts[2::2]):
        errors += [{**error, "at": error["at"] or file} for error in _errors(about)]
    _report({"files": len(parts) // 2}, errors, code)


@godot_app.command("run", epilog="Example: co godot run ./game --seconds 10  |  co godot run ./game --scene test.tscn")
def run(project: Path = PROJECT, scene: Optional[str] = SCENE, seconds: float = SECONDS, timeout: int = TIMEOUT):
    """Runs the game without a window for some seconds, and prints what it printed and every error with its line.

    Game time runs as fast as the computer allows. Ends with exit code 1 when there was an error.
    """
    project = _project(project)
    _godot(project, "--import", timeout=timeout)
    code, said = _godot(project, "--fixed-fps", str(GAME_FPS), "--quit-after", str(max(2, round(seconds * GAME_FPS))),
                        *_scene(project, scene), timeout=timeout)
    _report({"printed": _prints(said)}, _errors(said), code)


@godot_app.command("shot", epilog="Example: co godot shot ./game --output now.png  |  co godot shot ./game --at 5 -o later.png")
def shot(
    project: Path = PROJECT,
    output: Path = typer.Option(..., "--output", "-o", help="New .png file"),
    at: float = typer.Option(1, "--at", min=0.1, max=600, help="After how many seconds of game time"),
    scene: Optional[str] = SCENE, timeout: int = TIMEOUT,
):
    """Runs the game and saves what the player sees at one moment. Writes a new picture; a game window may open briefly."""
    from PIL import Image

    project, path = _project(project), _new_file(output, ".png")
    errors = _record(project, scene, path, at, timeout)
    with Image.open(path) as picture:
        size, flat = picture.size, all(low == high for low, high in picture.convert("RGB").getextrema())
    note = {"note": "The picture is one plain colour. A 3D scene needs a Camera3D and a light."} if flat else {}
    _report({"picture": str(path), "width": size[0], "height": size[1], **note}, errors)


@godot_app.command("film", epilog="Example: co godot film ./game --seconds 10 --output play.avi")
def film(
    project: Path = PROJECT,
    output: Path = typer.Option(..., "--output", "-o", help="New .avi file"),
    seconds: float = SECONDS, scene: Optional[str] = SCENE, timeout: int = TIMEOUT,
):
    """Runs the game and films it with its sound, 30 pictures a second. Writes a new file; a game window may open."""
    project, path = _project(project), _new_file(output, ".avi")
    errors = _record(project, scene, path, seconds, timeout)
    _report({"film": str(path), "megabytes": round(path.stat().st_size / 1e6, 1)}, errors)


@godot_app.command("export", epilog='Example: co godot export ./game --preset Web --output build/index.html')
def export(
    project: Path = PROJECT,
    preset: str = typer.Option(..., "--preset", help="A preset's name in the project's export_presets.cfg"),
    output: Path = typer.Option(..., "--output", "-o", help="The file to make, such as build/index.html or build/game.exe"),
    timeout: int = TIMEOUT,
):
    """Build the game that players get, from one of the project's presets. Writes the output, and replaces an older one."""
    project, path = _project(project), output.expanduser().absolute()
    file = project / "export_presets.cfg"
    known = re.findall(r'^name="(.*)"', file.read_text(encoding="utf-8"), re.M) if file.exists() else []
    if preset not in known:
        raise ExperimentError(f"The project has no export preset {preset}. It has: {', '.join(known) or 'none'}. "
                              "Next: add one in Godot under Project > Export, which writes export_presets.cfg")
    path.parent.mkdir(parents=True, exist_ok=True)
    code, said = _godot(project, "--export-release", preset, str(path), timeout=timeout)
    if "No export template found" in said:
        raise ExperimentError("Godot has no export templates for its version yet. Next: in Godot, Editor > "
                              "Manage Export Templates > Download and Install")
    _report({"output": str(path) if path.exists() else None}, _errors(said), code)

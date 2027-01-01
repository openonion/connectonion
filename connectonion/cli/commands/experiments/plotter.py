"""co plotter (#4275): draw with a real pen on an AxiDraw, through axicli, the maker's own command line.

axicli saves how far a drawing got in a copy of the SVG. That copy stays next to the original.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

# axicli's number for each model, and how far it reaches in mm: along its long rail, and across
MODELS = {"a4": (1, 300, 218), "a3": (2, 430, 297), "xlx": (3, 595, 218), "minikit": (4, 160, 101.6),
          "a1": (5, 864, 594), "a2": (6, 594, 432), "b6": (7, 190, 140)}
MM = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6, "px": 25.4 / 96, "": 25.4 / 96}
INSTALL = "python -m pip install https://cdn.evilmadscientist.com/dl/ad/public/AxiDraw_API.zip"

plotter_app = group(
    "plotter",
    "AxiDraw pen plotter: check a drawing without the machine, draw it in ink, pause it and go on later.",
    f"install the maker's axicli ({INSTALL}), then say which AxiDraw you have, for example co env set AXIDRAW_MODEL a4 "
    f"({', '.join(MODELS)}; a4 and a3 also stand for the V3). Line the paper up first, because the machine cannot see "
    "it: run co plotter align, push the arm by hand to its home corner, put the paper's corner under the pen with its "
    "long side along the long rail, and set the pen height with co plotter pen",
    "check card.svg",
    writes="draw and resume move a real pen and preview until --yes. align, pen and pause act at once.",
)

FILE = typer.Argument(..., help="An SVG file whose width and height are the size of the paper, such as 148mm by 105mm")
MODEL = typer.Option(None, "--model", help=f"Your AxiDraw: {', '.join(MODELS)}. Default: AXIDRAW_MODEL")
YES = typer.Option(False, "--yes", help="Move the pen; without it, only show what would be drawn")


def _program() -> str:
    program = shutil.which("axicli")
    if not program:
        raise ExperimentError(f"axicli, the AxiDraw maker's program, is not installed. Next: {INSTALL}")
    return program


def _axicli(*words) -> subprocess.CompletedProcess:
    return subprocess.run([_program(), *map(str, words)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _model(given: Optional[str]) -> str:
    from ....environment import load_environment, setting

    load_environment()
    model = (given or setting("AXIDRAW_MODEL") or "").lower()
    if model not in MODELS:
        raise ExperimentError(f"Which AxiDraw is it? The size it can reach depends on that: {', '.join(MODELS)}. "
                              "Next: co env set AXIDRAW_MODEL a4")
    return model


def _page(file: Path) -> list:
    """The paper size in mm, as the drawing states it."""
    try:
        root = ET.parse(file).getroot()
    except FileNotFoundError:
        raise ExperimentError(f"{file}: no such file. Next: check the path") from None
    except (ET.ParseError, UnicodeDecodeError, OSError) as error:
        raise ExperimentError(f"{file} cannot be read as SVG ({error}). Next: save the drawing as an SVG file") from None
    sizes = [re.fullmatch(r"\s*([\d.]+)\s*([a-z]*)\s*", root.get(side, "")) for side in ("width", "height")]
    if not root.tag.endswith("svg") or not all(sizes) or any(size[2] not in MM for size in sizes):
        raise ExperimentError(f"{file} does not say how big its paper is. Next: give its <svg> tag a width and a height, "
                              'such as width="148mm" height="105mm"')
    return [round(float(size[1]) * MM[size[2]], 1) for size in sizes]


def _notes(said: str) -> list:
    """axicli's own notes and warnings, one line each."""
    return [" ".join(part.split()) for part in said.split("\n\n") if part.strip().startswith(("Note", "Warning"))]


def _preview(file: Path, model: str, *more) -> tuple:
    """What axicli says of a drawing it only simulates: metres of ink, its estimate of the time, everything it said."""
    done = _axicli(file, "--preview", "--report_time", "--model", MODELS[model][0], *more)
    if done.returncode or not (ink := re.search(r"Length of path to draw: ([\d.]+)", done.stdout)):
        raise ExperimentError(f"axicli could not read the drawing: {' '.join(done.stdout.split())[-300:]}")
    return float(ink[1]), re.search(r"print time: (.+)", done.stdout)[1], done.stdout


def _check(file: Path, model: str, picture: Optional[Path] = None) -> dict:
    page = _page(file)
    if picture and picture.exists():
        raise ExperimentError(f"{picture} is already there, and no file is replaced. Next: give another --picture")
    more = ["--rendering", 3, "--output_file", picture] if picture else []
    ink, time, said = _preview(file, model, *more)
    with tempfile.TemporaryDirectory() as folder:  # axicli cuts at the page edge without a word, so measure uncut too
        uncut = Path(folder) / "uncut.py"
        uncut.write_text("clip_to_page = False\n", encoding="utf-8")
        whole, _, whole_said = _preview(file, model, "--config", uncut)
    problems = _notes(said)
    if not ink:
        problems.append("Nothing in this file can be drawn with a pen.")
    if whole > ink or "(bounds)" in whole_said and "(bounds)" not in said:
        problems.append("Some lines lie outside the page and will not be drawn.")
    return {"file": str(file), "page_mm": page, "model": model, "reach_mm": MODELS[model][1:], "time": time,
            "ink_m": ink, "turned": page[1] > page[0], "problems": problems, **({"picture": str(picture)} if picture else {})}


def _state_file() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "plotter.json"


def _drawing_now() -> Optional[dict]:
    """The drawing under way. It is axicli's own process, so it is found even when the co that began it has gone."""
    if sys.platform == "win32" or not _state_file().exists():
        return None
    state = json.loads(_state_file().read_text(encoding="utf-8"))
    process = subprocess.run(["ps", "-o", "command=", "-p", str(state["pid"])], capture_output=True, text=True)
    return state if "axicli" in process.stdout else None


def _progress(file: Path) -> tuple:
    """(the copy axicli keeps, millimetres of ink already on the paper, or None when nothing is left to do)."""
    copy = file.with_name(f"{file.stem}.progress.svg")
    data = ET.parse(copy).getroot().find("{*}plotdata") if copy.exists() else None
    done = -1 if data is None else int(data.get("pause_dist", -1))
    return copy, None if done < 0 else done / 1000


def _draw(source: Path, file: Path, model: str, mode: str) -> None:
    _need_free()
    copy, state, log = _progress(file)[0], _state_file(), _state_file().with_name("plotter.log")
    state.parent.mkdir(parents=True, exist_ok=True)
    words = [_program(), str(source), "--mode", mode, "--model", str(MODELS[model][0]), "--output_file", str(copy)]
    with open(log, "w", encoding="utf-8") as said:
        # Its own session: when this command is cut off, the pen finishes its line instead of stopping in the paper.
        process = subprocess.Popen(words, stdout=said, stderr=subprocess.STDOUT, start_new_session=True)
    state.write_text(json.dumps({"pid": process.pid, "file": str(file.absolute())}), encoding="utf-8")
    while process.returncode is None:
        try:
            process.wait()
        except KeyboardInterrupt:
            if sys.platform != "win32":  # there Ctrl-C has reached axicli too
                process.send_signal(signal.SIGINT)
    _report(file, process.returncode, log.read_text(encoding="utf-8", errors="replace"))


def _report(file: Path, failed: int, said: str) -> None:
    copy, done_mm = _progress(file)
    if done_mm is None:
        copy.unlink(missing_ok=True)
    if "(voltage)" in said:
        raise ExperimentError("The AxiDraw's motors have no power, so the pen did not follow the drawing. Next: plug in "
                              f"its power supply, run co plotter align, then draw {file} again")
    if failed and (done_mm is None or "Failed to connect" in said):
        _no_machine(said)
    if done_mm is None:
        emit({"finished": True, "file": str(file), "notes": _notes(said)})
        return
    emit({"finished": False, "ink_drawn_mm": round(done_mm), "said": said.strip().split("\n")[0], "progress": str(copy),
          "next": f"Leave the paper, the arm and the plotter's power as they are, then run co plotter resume {file} --yes"})


def _no_machine(said: str) -> None:
    raise ExperimentError(f"The plotter was not reached. {' '.join(said.split())[:300]} Next: check its USB cable and "
                          "power, then run co plotter pen up")


def _need_free() -> None:
    if now := _drawing_now():
        raise ExperimentError(f"The plotter is drawing {now['file']} right now. Next: wait for it, or co plotter pause")


def _at_once(*words) -> None:
    _need_free()
    done = _axicli(*words)
    if done.returncode:
        _no_machine(done.stdout)


@plotter_app.command("check", epilog="Example: co plotter check card.svg --picture path.svg")
def check(file: Path = FILE, model: Optional[str] = MODEL,
          picture: Optional[Path] = typer.Option(None, help="Also save an SVG of the pen's path, moves in the air in pink")):
    """Say how long a drawing takes, what paper it needs, and what the pen would leave out. Needs no plotter. Read-only, but for --picture."""
    emit(_check(file, _model(model), picture))


@plotter_app.command("draw", epilog="Example: co plotter draw card.svg  |  co plotter draw card.svg --yes")
def draw(file: Path = FILE, model: Optional[str] = MODEL, yes: bool = YES):
    """Draw an SVG with the pen in the machine. Starts only with --yes, and waits until the drawing is finished or paused."""
    model = _model(model)
    plan = _check(file, model)
    copy, done_mm = _progress(file)
    if done_mm is not None:
        raise ExperimentError(f"{file} was paused after {done_mm:.0f} mm of ink. Next: co plotter resume {file}, or "
                              f"delete {copy} to start again on new paper")
    if not plan["ink_m"]:
        raise ExperimentError(f"{file}: {' '.join(plan['problems'])} Next: turn its shapes and text into paths")
    note = (f"Ink on paper for about {plan['time']}, which nothing undoes. The paper must lie ready, with the arm in its "
            "home corner. If this command is cut off, the pen draws on; co plotter pause or the machine's button stops it.")
    note += " This page is taller than wide, so it is drawn turned a quarter anticlockwise." if plan["turned"] else ""
    if mutation(yes, "draw with a pen", plan, note=note):
        _draw(file, file, model, "plot")


@plotter_app.command("resume", epilog="Example: co plotter resume card.svg --yes")
def resume(file: Path = FILE, model: Optional[str] = MODEL, yes: bool = YES):
    """Go on with a paused drawing where the pen stopped. Starts only with --yes. Name the file you gave to draw."""
    model = _model(model)
    copy, done_mm = _progress(file)
    if done_mm is None:
        raise ExperimentError(f"No paused drawing of {file} is saved. Next: co plotter draw {file}")
    plan = {"file": str(file), "ink_drawn_mm": round(done_mm), "time_left": _preview(copy, model, "--mode", "res_plot")[1]}
    if mutation(yes, "go on drawing", plan, note="Only for the same paper, still in place, with an arm that nobody "
                "moved by hand and a plotter that kept its power. Otherwise the new lines miss the old ones."):
        _draw(copy, file, model, "res_plot")


@plotter_app.command("pause", epilog="Example: co plotter pause")
def pause():
    """Stops the drawing under way, from any terminal: the pen lifts, and the place is saved for co plotter resume."""
    if sys.platform == "win32":
        raise ExperimentError("This does not work on Windows. Next: press the button on the AxiDraw, which "
                              "pauses it the same way")
    if not (now := _drawing_now()):
        raise ExperimentError("Nothing is being drawn. Next: co plotter draw --help")
    os.kill(now["pid"], signal.SIGINT)  # axicli's own pause: it lifts the pen and saves its place
    emit({"pausing": now["file"], "next": f"co plotter resume {now['file']}"})


@plotter_app.command("pen", epilog="Example: co plotter pen up  |  co plotter pen down")
def pen(where: str = typer.Argument(..., help="up or down")):
    """Lift or lower the pen now, to set its height. Changes nothing else, but a pen left down makes a blot."""
    if where not in ("up", "down"):
        raise ExperimentError(f"The pen goes up or down, not {where}. Next: co plotter pen up")
    _at_once("--mode", "manual", "--manual_cmd", "raise_pen" if where == "up" else "lower_pen")
    emit({"pen": where})


@plotter_app.command("align", epilog="Example: co plotter align")
def align():
    """Stops the motors with the pen up, so a person can push the arm to its home corner and lay the paper."""
    _at_once("--mode", "align")
    emit({"motors": "off", "next": "Push the arm to its home corner, lay the paper's corner under the pen, then draw"})

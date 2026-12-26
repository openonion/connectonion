"""Circuit boards (#4303): check one, look at it, and pack the files a factory needs. KiCad's own command does the work."""

import csv
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group

pcb_app = group(
    "pcb",
    "check a KiCad circuit board and get it ready to order.",
    "install KiCad 10 or newer: brew install --cask kicad, winget install KiCad.KiCad, or on Ubuntu "
    "sudo add-apt-repository ppa:kicad/kicad-10.0-releases && sudo apt install kicad",
    "check board.kicad_pro",
    writes="Creates files on this computer and never changes the board. It orders nothing.",
)

BOARD = typer.Argument(..., help="The .kicad_pro, .kicad_pcb or .kicad_sch file. The others are found beside it")
OUTSIDE = "F.Mask B.Mask F.SilkS B.SilkS F.Paste B.Paste Edge.Cuts".split()  # added to the board's own copper layers
SHOWN = 5  # errors of one rule listed without --all
MAC = Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
WINDOWS = Path("C:/Program Files/KiCad")


def _program() -> str:
    found = shutil.which("kicad-cli") or next(
        (str(path) for path in [MAC, *sorted(WINDOWS.glob("*/bin/kicad-cli.exe"), reverse=True)] if path.exists()), None)
    if not found:
        raise ExperimentError("KiCad is not installed, or kicad-cli is not on PATH. Next: co pcb --help shows how to get it")
    version = subprocess.run([found, "version"], capture_output=True, text=True).stdout.strip()
    # KiCad 9 cannot refill copper areas from the command line, so an edited board loses its ground without a word.
    if not re.match(r"\d+\.", version) or int(version.split(".")[0]) < 10:
        raise ExperimentError(f"This needs KiCad 10 or newer and found {version or 'no version'} at {found}. "
                              "Next: co pcb --help shows how to get it")
    return found


def _kicad(program: str, *args) -> None:
    done = subprocess.run([program, *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        said = [line for line in (done.stderr + "\n" + done.stdout).splitlines() if line.strip()]
        raise ExperimentError(f"KiCad could not do {' '.join(args[:3])}: {' '.join(said[-2:])[:300]}\n"
                              "Next: open the file in KiCad, which says more, and save it there if it is from an old version")


def _files(path: str) -> tuple:
    """(board, schematic), None for one that is not there."""
    given = Path(path).expanduser()
    if given.suffix not in (".kicad_pro", ".kicad_pcb", ".kicad_sch"):
        raise ExperimentError(f"{path} is not a KiCad file. Next: give the .kicad_pro, .kicad_pcb or .kicad_sch file. "
                              "For a project from KiCad 5 (.pro, .sch), open and save it in KiCad first")
    if not given.exists():
        raise ExperimentError(f"{path}: no such file. Next: check the path")
    board, schematic = given.with_suffix(".kicad_pcb"), given.with_suffix(".kicad_sch")
    return (board if board.exists() else None), (schematic if schematic.exists() else None)


def _need_board(path: str) -> tuple:
    board, schematic = _files(path)
    if not board:
        raise ExperimentError(f"There is no .kicad_pcb file beside {path}, so there is no board yet. "
                              f"Next: co pcb check {path} checks the schematic alone")
    return board, schematic


def _problem(found: dict, where: str) -> dict:
    at = [f"{item['description']} at {item['pos']['x']:g}, {item['pos']['y']:g} mm" for item in found["items"]]
    return {"severity": found["severity"], "where": where, "rule": found["type"], "problem": found["description"], "at": at}


def _check(program: str, board: Optional[Path], schematic: Optional[Path]) -> list:
    """Every problem in both files, errors first."""
    problems = []
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        if schematic:
            _kicad(program, "sch", "erc", "--format", "json", "--output", report, schematic)
            for sheet in json.loads(report.read_text(encoding="utf-8"))["sheets"]:
                problems += [_problem(one, f"schematic {sheet['path']}") for one in sheet["violations"]]
        if board:
            parity = ["--schematic-parity"] if schematic else []
            _kicad(program, "pcb", "drc", "--refill-zones", *parity, "--format", "json", "--output", report, board)
            drc = json.loads(report.read_text(encoding="utf-8"))
            for part in ("violations", "unconnected_items", "schematic_parity"):
                problems += [_problem(one, "board") for one in drc.get(part, [])]
    return sorted(problems, key=lambda one: one["severity"] != "error")


def _summary(problems: list) -> dict:
    """How often each rule was broken, and the first few errors of each rule: one habit can break one rule 180 times."""
    kinds = {"error": Counter(), "warning": Counter()}
    shown = []
    for one in problems:
        kinds[one["severity"]][one["rule"]] += 1
        if one["severity"] == "error" and kinds["error"][one["rule"]] <= SHOWN:
            shown.append(one)
    return {"errors": sum(kinds["error"].values()), "warnings": sum(kinds["warning"].values()),
            "error_rules": dict(kinds["error"]), "warning_rules": dict(kinds["warning"]), "problems": shown}


@pcb_app.command("check", epilog="Example: co pcb check board.kicad_pro  |  co pcb check board.kicad_pro --all")
def check(board: str = BOARD, every: bool = typer.Option(False, "--all", help="List every error and warning, not only the first errors of each rule")):
    """Run KiCad's rules on the schematic and the board: how often each was broken, and which parts are wrong, where. Read-only."""
    layout, schematic = _files(board)
    if not layout and not schematic:
        raise ExperimentError(f"There is no .kicad_pcb or .kicad_sch file beside {board}. Next: check the path")
    problems = _check(_program(), layout, schematic)
    answer = {"schematic": schematic and str(schematic), "board": layout and str(layout), **_summary(problems)}
    emit({**answer, "problems": problems} if every else answer)


@pcb_app.command("picture", epilog="Example: co pcb picture board.kicad_pcb --side bottom --output bottom.png")
def picture(
    board: str = BOARD,
    side: str = typer.Option("top", help="top, bottom, left, right, front or back"),
    output: Optional[str] = typer.Option(None, "--output", "-o", help="A .png or .jpg file. Without it, <board>-<side>.png here"),
):
    """Draw the finished board in 3D, to look at before ordering. Creates one picture and changes nothing else."""
    if side not in ("top", "bottom", "left", "right", "front", "back"):
        raise ExperimentError(f"{side} is not a side. Next: --side top, bottom, left, right, front or back")
    layout, _ = _need_board(board)
    target = Path(output or f"{layout.stem}-{side}.png").expanduser()
    if target.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise ExperimentError(f"{target} is not a picture name. Next: --output {target.stem}.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    _kicad(_program(), "pcb", "render", "--side", side, "--output", target, layout)
    emit({"picture": str(target), "side": side,
          "note": "Parts show only where KiCad's 3D models are installed. An empty place here does not mean a missing part."})


def _parts(program: str, schematic: Path, field: str, target: Path) -> int:
    """Write the parts list with JLCPCB's column names. Returns how many of its lines have no part number."""
    _kicad(program, "sch", "export", "bom", "--exclude-dnp", "--ref-range-delimiter", "", "--group-by",
           f"Value,Footprint,{field}", "--fields", f"Value,Reference,Footprint,{field},${{QUANTITY}}",
           "--labels", "Comment,Designator,Footprint,LCSC Part #,Quantity", "--output", target, schematic)
    with target.open(encoding="utf-8", newline="") as file:
        return sum(not row["LCSC Part #"] for row in csv.DictReader(file))


def _positions(program: str, layout: Path, target: Path) -> None:
    _kicad(program, "pcb", "export", "pos", "--format", "csv", "--units", "mm", "--exclude-dnp", "--output", target, layout)
    header, _, rows = target.read_text(encoding="utf-8").partition("\n")
    for ours, theirs in {"Ref": "Designator", "PosX": "Mid X", "PosY": "Mid Y", "Rot": "Rotation", "Side": "Layer"}.items():
        header = header.replace(ours, theirs)
    target.write_text(f"{header}\n{rows}", encoding="utf-8")


def _factory_zip(program: str, layout: Path, target: Path) -> dict:
    """Gerber and drill files in one zip, and what the order form asks: size, layers, thickness."""
    # Older files write the names without quotes, and a script may write the whole list on one line.
    copper = re.findall(r'\(\s*\d+\s+"?([\w.]+\.Cu)\b', layout.read_text(encoding="utf-8"))
    if not {"F.Cu", "B.Cu"} <= set(copper):
        raise ExperimentError(f"The list of copper layers in {layout} could not be read, so no zip was made. "
                              "Next: open the board in KiCad and save it there")
    with tempfile.TemporaryDirectory() as folder:
        _kicad(program, "pcb", "export", "gerbers", "--check-zones", "--layers", ",".join(copper + OUTSIDE), "--output", folder, layout)
        _kicad(program, "pcb", "export", "drill", "--excellon-separate-th", "--output", folder, layout)
        made = sorted(Path(folder).iterdir())
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as pack:
            for file in made:
                pack.write(file, _plain(file.name))
        job = json.loads(next(file for file in made if file.suffix == ".gbrjob").read_text(encoding="utf-8"))
    specs = job["GeneralSpecs"]
    return {"size_mm": [specs["Size"]["X"], specs["Size"]["Y"]], "copper_layers": specs["LayerNumber"],
            "thickness_mm": specs.get("BoardThickness"), "in_zip": len(made)}


def _plain(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name)  # JLCPCB asks for file names without spaces or special characters


@pcb_app.command("pack", epilog="Example: co pcb pack board.kicad_pro --for jlcpcb --output order")
def pack(
    board: str = BOARD,
    factory: str = typer.Option("jlcpcb", "--for", help="Whose file names and columns to use. Only jlcpcb so far"),
    output: str = typer.Option("order", "--output", "-o", help="Folder for the files, replacing those of an earlier pack"),
    part_field: str = typer.Option("LCSC", help="The schematic field that holds JLCPCB's part numbers"),
):
    """Check the board, then write the zip to upload, the parts list and the part positions. Creates files here and orders nothing."""
    if factory != "jlcpcb":
        raise ExperimentError(f"{factory} is not known here. Next: --for jlcpcb. Many factories take the same zip")
    layout, schematic = _need_board(board)
    program = _program()
    problems = _check(program, layout, schematic)
    folder, name = Path(output).expanduser(), _plain(layout.stem)
    folder.mkdir(parents=True, exist_ok=True)
    upload, positions, parts = (folder / f"{name}-{end}" for end in ("gerbers.zip", "positions.csv", "parts.csv"))
    answer = {"upload": str(upload), **_factory_zip(program, layout, upload), "positions": str(positions), "parts": None}
    _positions(program, layout, positions)
    if schematic:
        answer |= {"parts": str(parts), "parts_without_number": _parts(program, schematic, part_field, parts)}
    emit({**answer, "check": _summary(problems),
          "note": "The zip is made even when the check found errors: judge them before ordering. The parts and positions "
                  "files are only for a factory that also places the parts, and are uploaded apart from the zip."})

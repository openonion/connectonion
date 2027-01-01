"""A room scanned with an iPhone (#4405): its sizes, a floor plan, and whether a piece of furniture fits.

Apple's RoomPlan writes a scan as JSON (CapturedRoom) or as USDZ, a zip of small text files. All lengths are metres and
a floor position is (x, z), which is also a view from above: x to the right, z down the page.
"""

import json
import math
import re
import zipfile
import zlib
from pathlib import Path
from typing import List, Optional

import typer

from . import room_fit
from .api import ExperimentError, emit, group

room_app = group(
    "room",
    "Room: sizes, a floor plan and \"does the sofa fit\" from a room scanned with an iPhone.",
    "none. Scan the room with any iPhone or iPad app that uses Apple RoomPlan (the device needs the LiDAR sensor) and "
    "export JSON or USDZ. The file is read on this computer and sent nowhere",
    'fit living-room.json --item "sofa 220x95x85"',
    writes="Read-only, except that a plan writes the new file named by --out.",
)

SCAN = typer.Argument(..., help="The scan: a RoomPlan .json or .usdz file")
OUT_HELP = "A new .svg file for the floor plan"
KINDS = {"walls": "wall", "doors": "door", "openings": "opening", "windows": "window", "objects": None, "floors": "floor"}
NUMBER = r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?"
MOST_BYTES = 50_000_000
EXPORT = "Next: export the scan again from the app, as JSON or USDZ"


def _part(kind: str, size, place, corners=None, sure=None) -> dict:
    """One wall, door or piece of furniture. place is Apple's 4x4 matrix as 16 numbers, column after column."""
    triples = all(isinstance(corner, (list, tuple)) and len(corner) == 3 for corner in corners or [])
    numbers = [*size, *place, *(n for corner in corners or [] for n in corner)] if triples else []
    if len(size) != 3 or len(place) != 16 or not numbers or (kind != "floor" and size[0] <= 0) \
            or not all(isinstance(n, (int, float)) and math.isfinite(n) for n in numbers):
        raise ExperimentError(f"The scan gives a {kind} without a size and a position. {EXPORT}")
    (width, height, depth), m = size, place

    def seen_from_above(u, v, w):
        return m[12] + u * m[0] + v * m[4] + w * m[8], m[14] + u * m[2] + v * m[6] + w * m[10]

    part = {"kind": kind, "width": width, "height": height, "depth": depth, "bottom": m[13] - height / 2, "sure": sure,
            "ends": [seen_from_above(-width / 2, 0, 0), seen_from_above(width / 2, 0, 0)]}
    if kind == "floor":
        part.update(outline=[seen_from_above(*corner) for corner in corners or []], bottom=m[13])
    elif depth:
        part["corners"] = [seen_from_above(u * width / 2, 0, w * depth / 2) for u, w in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return part


def _from_json(path: Path) -> list:
    try:
        scan = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise ExperimentError(f"{path.name} is not JSON. {EXPORT}") from None
    if not isinstance(scan, dict) or not isinstance(scan.get("walls"), list):
        raise ExperimentError(f"{path.name} is not a RoomPlan scan of one room: it has no list of walls. {EXPORT}")
    return [_part(kind or _word(one.get("category")) or "thing", one.get("dimensions") or [], one.get("transform") or [],
                  one.get("polygonCorners"), _word(one.get("confidence")))
            for name, kind in KINDS.items() for one in scan.get(name) or [] if isinstance(one, dict)]


def _word(value):
    """Apple writes a choice as {"sofa": {}}."""
    return next(iter(value), None) if isinstance(value, dict) else value


def _numbers(text: str, field: str) -> list:
    line = re.search(rf"{field} = (.*)", text)
    return [float(number) for number in re.findall(NUMBER, line[1])] if line else []


def _from_usdz(path: Path) -> list:
    if not zipfile.is_zipfile(path):
        raise ExperimentError(f"{path.name} is not a USDZ file. {EXPORT}")
    with zipfile.ZipFile(path) as scan:
        entries = [entry for entry in scan.infolist() if entry.filename.endswith(".usda")]
        if sum(entry.file_size for entry in entries) > MOST_BYTES:
            raise ExperimentError(f"{path.name} unpacks to more than {MOST_BYTES // 10**6} MB, too much for one room.")
        try:
            texts = [scan.read(entry).decode("utf-8", "replace") for entry in entries]
        except (zipfile.BadZipFile, zlib.error):
            raise ExperimentError(f"{path.name} is damaged. {EXPORT}") from None
    named = [(re.search(r'string Category = "(\w+)', text), text) for text in texts]
    parts = [_usd_part(category[1].lower(), text) for category, text in named if category]
    if not parts:
        raise ExperimentError(f"{path.name} holds no walls named by RoomPlan. It may be a 3D photo of the room instead. "
                              "Next: export the scan from an app that uses Apple RoomPlan")
    return parts


def _usd_part(kind: str, text: str) -> dict:
    flat = _numbers(text, r"point3f\[\] points")
    points = list(zip(flat[::3], flat[1::3], flat[2::3])) or [(0, 0, 0)]
    size = [max(p[axis] for p in points) - min(p[axis] for p in points) for axis in range(3)]
    corners = None
    if kind == "floor":
        triangles = [int(index) for index in _numbers(text, r"int\[\] faceVertexIndices")]
        if max(triangles, default=0) >= len(points):
            raise ExperimentError(f"The floor in this USDZ is damaged. {EXPORT}")
        corners = [(*corner, 0) for corner in room_fit.shrink(room_fit.outline(points, triangles), size[2])]
    if kind in ("wall", "door", "window"):
        size[2] = 0
    return _part(kind, size, _numbers(text, "matrix4d xformOp:transform"), corners)


def read(path: str) -> dict:
    """The room as {outline, walls, doors, openings, windows, objects}, whichever of the two files it came from."""
    file = Path(path).expanduser()
    if not file.is_file():
        raise ExperimentError(f"{path}: no such file. Next: check the path of the scan")
    if file.suffix.lower() not in (".json", ".usdz") or file.stat().st_size > MOST_BYTES:
        raise ExperimentError(f"{file.name} is not a room scan: co room reads RoomPlan's .json or .usdz. {EXPORT}")
    from_usdz = file.suffix.lower() == ".usdz"
    parts = _from_usdz(file) if from_usdz else _from_json(file)
    floors = [part for part in parts if part["kind"] == "floor" and len(part["outline"]) > 2]
    if len(floors) != 1:
        raise ExperimentError(f"The scan has {len(floors)} floors and co room needs exactly one. {EXPORT}, one room on "
                              "one storey, scanned with iOS 17 or later")
    room = {"file": file.name, "outline": floors[0]["outline"], "ground": floors[0]["bottom"], "from_usdz": from_usdz,
            "objects": []}
    for kind in ("wall", "door", "opening", "window"):
        room[kind + "s"] = [part for part in parts if part["kind"] == kind]
    for part in parts:
        if part["kind"] not in KINDS.values():
            room["objects"].append(part)
            part["name"] = f"{part['kind']} {sum(o['kind'] == part['kind'] for o in room['objects'])}"
    if from_usdz:
        room_fit.trim_walls(room["walls"], room["outline"])
    room["gaps"] = room_fit.gaps(room["walls"], room["outline"])
    return room


def _cm(metres: float) -> int:
    return round(metres * 100)


def _listed(parts: list, *sizes) -> list:
    rows = []
    for number, part in enumerate(parts, 1):
        row = {"name": part.get("name", f"{part['kind']} {number}")}
        row.update({f"{size}_cm": _cm(part[size]) for size in sizes})
        rows.append({**row, "scan_is_unsure": True} if part.get("sure") == "low" else row)
    return rows


def _new_svg(out: str) -> Path:
    file = Path(out).expanduser()
    if file.suffix.lower() != ".svg" or file.exists() or not file.parent.is_dir():
        raise ExperimentError(f"--out {out}: give a new .svg file in a folder that exists. Next: choose another name")
    return file


@room_app.command("show", epilog="Example: co room show living-room.json")
def show(scan: str = SCAN):
    """List the walls, doors, windows and furniture of a scanned room with their sizes in centimetres. Read-only."""
    room = read(scan)
    answer = {"floor_m2": round(room_fit.area(room["outline"]), 1), "walls": _listed(room["walls"], "width", "height"),
              "doors": _listed(room["doors"], "width", "height"),
              "openings": _listed(room["openings"], "width", "height"),
              "windows": _listed(room["windows"], "width", "height"),
              "gaps": _listed(room["gaps"], "width"),
              "furniture": _listed(room["objects"], "width", "depth", "height"),
              "note": "A scan is a few centimetres off. A gap is a side of the floor where the scan has no wall."}
    if room["from_usdz"]:
        answer["note"] += " USDZ leaves out openings without a door, and its floor can miss a niche. JSON has both."
    emit(answer)


@room_app.command("plan", epilog="Example: co room plan living-room.json --out plan.svg")
def plan(scan: str = SCAN, out: str = typer.Option(..., "--out", help=OUT_HELP)):
    """Draw the floor plan with wall lengths, doors, windows and furniture. Writes one new SVG file, sent nowhere."""
    file = _new_svg(out)
    file.write_text(room_fit.svg(read(scan)), encoding="utf-8")
    emit({"written": str(file)})


@room_app.command("fit", epilog='Example: co room fit living-room.json --item "sofa 220x95x85" --without "sofa 1"')
def fit(
    scan: str = SCAN,
    item: str = typer.Option(..., "--item", help='Name and size in cm, width x depth x height: "sofa 220x95x85"'),
    without: Optional[List[str]] = typer.Option(None, "--without", help="Furniture that goes out first, named as in co "
                                                "room show; repeat for more"),
    out: Optional[str] = typer.Option(None, "--out", help=OUT_HELP + ", with the item in its place"),
):
    """Say whether a thing of this size can stand in the room with its doors free and about 70 cm to walk, where, and whether it gets in through the widest door. Read-only without --out."""
    size = re.fullmatch(r"\s*(.*?)\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)(?:\s*[x×]\s*(\d+(?:\.\d+)?))?\s*(?:cm)?\s*", item)
    if not size or not all(1 <= float(n) <= 1000 for n in size.groups()[1:] if n):
        raise ExperimentError(f'--item "{item}": give a name and a size in cm, each side 1 to 1000. '
                              'Next: --item "sofa 220x95x85"')
    width, depth, height = (float(n) / 100 if n else None for n in size.groups()[1:])
    file, room = _new_svg(out) if out else None, read(scan)
    names = [thing["name"] for thing in room["objects"]]
    if set(without or []) - set(names):
        raise ExperimentError(f"--without must name furniture in this scan: {', '.join(names) or 'there is none'}")
    room["objects"] = [thing for thing in room["objects"] if thing["name"] not in (without or [])]
    answer, rect = room_fit.answer(room, width, depth, height)
    if file:
        file.write_text(room_fit.svg(room, rect, size[1] or "item"), encoding="utf-8")
        answer["written"] = str(file)
    emit({"item": size[1] or "item", **answer})

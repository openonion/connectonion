"""`co room` (#4405), offline: sizes, a plan and "does it fit" from a RoomPlan scan.

The room is invented: 4 by 3 metres with a door in wall 1, turned by 20 degrees, because no phone scans a room square.
"""

import json
import math
import zipfile

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
TURN = math.radians(20)
CORNERS = [(0, 0), (4, 0), (4, 3), (0, 3)]
SOFA = ["--item", "sofa 200x90x70"]


def place(x, z, angle=0.0, up=1.25):
    """Apple's 4x4 matrix, column after column, for something at (x, z) in the unturned room."""
    c, s = math.cos(TURN + angle), math.sin(TURN + angle)
    wx, wz = x * math.cos(TURN) - z * math.sin(TURN), x * math.sin(TURN) + z * math.cos(TURN)
    return [c, 0, s, 0, 0, 1, 0, 0, -s, 0, c, 0, wx, up, wz, 1]


def flat(kind, a, b, height=2.5, **more):
    x, z = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    return {"category": {kind: {}}, "dimensions": [math.dist(a, b), height, 0], "confidence": {"high": {}},
            "transform": place(x, z, math.atan2(b[1] - a[1], b[0] - a[0]), height / 2), **more}


def thing(kind, x, z, width, depth, height, bottom=0.0, sure="high"):
    return {"category": {kind: {}}, "dimensions": [width, height, depth], "confidence": {sure: {}},
            "transform": place(x, z, 0, bottom + height / 2)}


def scan(**more):
    floor = {"category": {"floor": {}}, "dimensions": [4, 3, 0], "transform": place(0, 0, 0, 0),
             "polygonCorners": [[x, 0, z] for x, z in CORNERS]}
    walls = [flat("wall", a, b) for a, b in zip(CORNERS, CORNERS[1:] + CORNERS[:1])]
    return {"walls": walls, "doors": [flat("door", (0.2, 0), (1.0, 0), 2.05)], "openings": [], "windows": [],
            "objects": [], "floors": [floor], **more}


@pytest.fixture
def room(tmp_path):
    def run(command, *args, **more):
        file = tmp_path / "room.json"
        file.write_text(json.dumps(scan(**more)), encoding="utf-8")
        return answer(command, str(file), *args)

    return run


def answer(*args):
    result = runner.invoke(app, ["room", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["room", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def usda(kind, points, matrix, triangles=()):
    rows = ", ".join(f"({', '.join(map(str, matrix[i:i + 4]))})" for i in range(0, 16, 4))
    return (f'def Xform "{kind}0" (\n customData = {{\n  string Category = "{kind}"\n }}\n)\n'
            f"int[] faceVertexIndices = {list(triangles)}\npoint3f[] points = {points}\n"
            f"matrix4d xformOp:transform = ( {rows} )\n")


def usdz(file, *parts):
    with zipfile.ZipFile(file, "w") as packed:
        for number, part in enumerate(parts):
            packed.writestr(f"assets/{number}.usda", part)
    return str(file)


def test_show_gives_sizes_in_cm_and_marks_what_the_scan_is_unsure_of(room):
    told = room("show", objects=[thing("sofa", 3, 2.5, 2, 0.9, 0.8), thing("sofa", 1, 2.5, 1.5, 0.9, 0.8, sure="low")])
    assert told["floor_m2"] == 12.0
    assert [wall["width_cm"] for wall in told["walls"]] == [400, 300, 400, 300]
    assert told["doors"] == [{"name": "door 1", "width_cm": 80, "height_cm": 205}]
    assert told["furniture"] == [
        {"name": "sofa 1", "width_cm": 200, "depth_cm": 90, "height_cm": 80},
        {"name": "sofa 2", "width_cm": 150, "depth_cm": 90, "height_cm": 80, "scan_is_unsure": True}]


def test_a_usdz_floor_and_wall_lose_the_16_cm_they_reach_past_the_room(tmp_path):
    grown = [(-0.16, 0, -0.16), (4.16, 0, -0.16), (4.16, 0, 3.16), (-0.16, 0, 3.16)]
    top = [(x, z, 0) for x, _, z in grown] + [(x, z, -0.16) for x, _, z in grown]
    laid = place(0, 0, 0, 0)
    laid = laid[:4] + laid[8:12] + laid[4:8] + laid[12:]  # a USDZ floor is drawn upright and laid down by its matrix
    wall = [(-2, -1.25, 0), (2.16, 1.25, 0), (-2, 1.25, -0.16)]
    told = answer("show", usdz(tmp_path / "room.usdz", usda("Floor", top, laid, [0, 1, 2, 0, 2, 3, 4, 5, 6]),
                               usda("Wall", wall, place(2, 0))))
    assert told["floor_m2"] == 12.0
    assert told["walls"][0]["width_cm"] == 400
    assert "JSON has both" in told["note"]


def test_a_sofa_goes_against_a_wall_and_away_from_the_door(room):
    # seen from above, wall 4 runs up the left side and the door is at its top: who faces it has the free end on the left
    told = room("fit", *SOFA)
    assert told["answer"] == told["stands"]["answer"] == told["gets_in"]["answer"] == "fits"
    assert told["stands"]["place"].startswith("Long side against wall 4, starting 0 cm from the left end")


@pytest.mark.parametrize("length,said", [(390, "fits"), (398, "measure by hand"), (410, "does not fit")])
def test_less_than_5_cm_to_spare_is_for_the_tape_measure(room, length, said):
    assert room("fit", "--item", f"shelf {length}x30x40")["stands"]["answer"] == said


def test_what_only_stands_in_front_of_the_door_is_in_the_way(room):
    full = [thing("storage", 2.6, 1.5, 2.6, 2.9, 2)]
    told = room("fit", "--item", "box 110x250x50", objects=full)
    assert told["answer"] == "only in the way" and "where a door opens" in told["stands"]["why"]


def test_an_item_that_shuts_off_the_way_to_the_cupboard_is_in_the_way(room):
    narrow = [[0, 0, 0], [4, 0, 0], [4, 0, 1.5], [0, 0, 1.5]]
    hall = {**scan()["floors"][0], "polygonCorners": narrow}
    walls = [flat("wall", a[::2], b[::2]) for a, b in zip(narrow, narrow[1:] + narrow[:1])]
    cupboard = [thing("storage", 3.7, 0.75, 0.6, 1.4, 2)]
    told = room("fit", "--item", "desk 160x95x75", floors=[hall], walls=walls, objects=cupboard)
    assert told["answer"] == "only in the way" and "70 cm" in told["stands"]["why"]


def test_the_old_sofa_can_go_out_first(room):
    old = [thing("sofa", 2.5, 2.4, 2.9, 1.1, 0.8), thing("table", 2.6, 1.2, 2.6, 0.9, 0.7)]
    assert room("fit", "--item", "sofa 250x90x70", objects=old)["answer"] == "only in the way"
    told = room("fit", "--item", "sofa 250x90x70", "--without", "sofa 1", objects=old)
    assert told["answer"] == "fits" and "wall 3" in told["stands"]["place"]


def test_a_low_bench_may_stand_under_a_cupboard_that_hangs(room):
    hanging = [thing("storage", 2, 1.5, 3.9, 2.9, 0.7, bottom=1.5)]
    assert room("fit", "--item", "bench 120x40x45", objects=hanging)["stands"]["answer"] == "fits"
    assert room("fit", "--item", "bench 120x40", objects=hanging)["stands"]["answer"] == "does not fit"


def test_the_door_is_measured_with_the_item_on_its_best_side(room):
    narrow = [flat("door", (0.2, 0), (0.8, 0), 2.05)]
    assert room("fit", "--item", "sofa 200x90x50", doors=narrow)["gets_in"]["answer"] == "fits"
    assert room("fit", "--item", "sofa 200x90x62", doors=narrow)["gets_in"]["answer"] == "measure by hand"
    assert room("fit", "--item", "sofa 200x90x80", doors=narrow)["answer"] == "does not fit"
    assert "Without a height" in room("fit", "--item", "sofa 200x90", doors=narrow)["gets_in"]["why"]


def test_a_side_without_a_wall_is_told_and_kept_free(room):
    three = scan()["walls"][:3]
    told = room("show", walls=three)
    assert told["gaps"] == [{"name": "gap 1", "width_cm": 300}]
    assert "wall 2" in room("fit", *SOFA, walls=three)["stands"]["place"]


def test_the_plan_is_written_once_and_never_over_another_file(room, tmp_path):
    out = tmp_path / "plan.svg"
    room("plan", "--out", str(out), objects=[thing("<sofa>", 3, 2.4, 1.5, 0.9, 0.8)])
    drawn = out.read_text(encoding="utf-8")
    assert "1: 400" in drawn and "&lt;sofa&gt; 1" in drawn
    assert "choose another name" in failure("plan", str(tmp_path / "room.json"), "--out", str(out))
    room("fit", *SOFA, "--out", str(tmp_path / "sofa.svg"))
    assert ">sofa</text>" in (tmp_path / "sofa.svg").read_text(encoding="utf-8")


@pytest.mark.parametrize("item", ["sofa", "sofa 220", "sofa 0x90", "sofa 220x9000"])
def test_an_item_without_a_size_is_refused_before_the_scan_is_read(item):
    assert '--item "sofa 220x95x85"' in failure("fit", "nothing-here.json", "--item", item)


def test_an_unknown_piece_of_furniture_lists_the_known_ones(room, tmp_path):
    room("show", objects=[thing("bed", 3, 2, 1, 1, 0.5)])
    assert "bed 1" in failure("fit", str(tmp_path / "room.json"), *SOFA, "--without", "couch")


@pytest.mark.parametrize("text,said", [
    ("hello", "not JSON"),
    ('{"rooms": []}', "no list of walls"),
    ('{"walls": []}', "0 floors"),
    ('{"walls": [{"dimensions": [1, 2]}]}', "without a size"),
    ('{"walls": [], "floors": [{"dimensions": [1, 1, 0], "transform": [], "polygonCorners": [3]}]}', "without a size"),
])
def test_a_file_that_is_no_scan_of_a_room_says_what_to_export(tmp_path, text, said):
    (tmp_path / "bad.json").write_text(text, encoding="utf-8")
    told = failure("show", str(tmp_path / "bad.json"))
    assert said in told and "Next:" in told


def test_a_usdz_that_is_damaged_or_no_room_says_so(tmp_path):
    (tmp_path / "text.usdz").write_text("hello", encoding="utf-8")
    assert "not a USDZ" in failure("show", str(tmp_path / "text.usdz"))
    assert "no walls named by RoomPlan" in failure("show", usdz(tmp_path / "chair.usdz", "#usda 1.0"))
    good = usdz(tmp_path / "good.usdz", usda("Wall", [(0, 0, 0), (1, 1, 0)], place(0, 0)))
    packed = bytearray(open(good, "rb").read())
    packed[60:70] = b"x" * 10
    (tmp_path / "broken.usdz").write_bytes(packed)
    assert "damaged" in failure("show", str(tmp_path / "broken.usdz"))


def test_a_missing_file_and_a_picture_are_refused(tmp_path):
    assert "no such file" in failure("show", str(tmp_path / "gone.json"))
    (tmp_path / "room.png").write_bytes(b"png")
    assert ".json or .usdz" in failure("show", str(tmp_path / "room.png"))

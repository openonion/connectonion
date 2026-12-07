"""The knowledge graph is 3D wherever 3D can run, with no second map to choose (#3603 point 3).

Owner, 2026-12-01: «知识图谱那边默认就是 3D 的，你把 2D 的直接去掉不就行了». The flat map stays only as what is
drawn where 3D cannot run (a phone, a snapshot with no Host, no WebGL, an engine that failed to load, reduced
motion); it is never offered beside 3D and no saved choice can bring it back.
"""

import re
from pathlib import Path

UI = Path(__file__).resolve().parents[2] / "connectonion" / "rem" / "reader_ui"
GRAPH = (UI / "scripts" / "knowledge_graph.js").read_text(encoding="utf-8")
EVERYTHING = "".join(path.read_text(encoding="utf-8") for path in sorted(UI.rglob("*")) if path.suffix in (".js", ".css", ".html"))


def test_the_reader_carries_no_2d_3d_switch():
    for gone in ("gx-dims", "data-dim", "Show the map in 2D", "Show the map in 3D", "graphChooseDim"):
        assert gone not in EVERYTHING, gone


def test_no_saved_choice_decides_the_map():
    assert "co-rem-graph-dim" not in EVERYTHING
    chooser = re.search(r"function graphDimFor\(\) \{(.*?)\n?\}", GRAPH, re.S).group(1)
    assert "localStorage" not in chooser and "chosen" not in chooser


def test_3d_is_drawn_wherever_it_can_run_and_the_flat_map_only_where_it_cannot():
    chooser = re.search(r"function graphDimFor\(\) \{(.*?)\}", GRAPH, re.S).group(1)
    assert chooser.strip() == 'return graph3dCan() && !graphReduced() ? "3d" : "2d";'
    can = re.search(r"function graph3dCan\(\) \{(.*?)\}", GRAPH, re.S).group(1)
    for needed in ("liveHere()", "REM.graph_3d", "!graphState.no3d", "!graphPhone()", "graphWebGL()"):
        assert needed in can, needed

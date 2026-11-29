"""Every place stays inside its density and speed budget (#2995), in a real browser.

Opt in with CO_REM_BROWSER_TEST=1; needs installed Chrome. The numbers come from scripts/measure_rem_reader_places.py,
which also says exactly what a block is; the budgets are written in docs/cli/rem-visual-system.md
("Density and speed budgets"). Both invented notebooks are measured at 1440x900 and at 390x844.

Block counts are exact: the page is built from fixed pages at a fixed size, so a count that moves is a change to the
page. The clocks are not exact, so their budget is wide: a place is there in tens of milliseconds and the limit is a second.
"""

import os
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                       reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome"),
    pytest.mark.timeout(300),  # one notebook is some forty places, each left and come back to
]

REPO = Path(__file__).resolve().parents[3]
PLACE_BLOCKS, RECORD_BLOCKS = 8, 9   # first screen of a place of the rail; first screen of one record's page
CONTROLS = 80                        # links, buttons and fields on a first screen
INTERACTIVE_MS = 1000                # from choosing a place to a page that answers
NODES = 5000                         # elements in the document with the place drawn
# What is over the block budget today, by (notebook, place, size): the count as measured, which may only go down.
# Delete a line in the change that brings its place inside the budget; never add one for a place that was inside.
# Today, Organisations and the person record belong to other issues (#3090, #3095, #3091); they were measured
# here and left as they are.
OVER = {
    ("reader", "Today", "desktop"): 13, ("reader", "Today", "phone"): 12, ("graph", "Today", "phone"): 10,
    ("graph", "Person record", "desktop"): 12, ("graph", "Person record", "phone"): 10,
}


@pytest.fixture(scope="module", params=["reader", "graph"])
def measured(request, tmp_path_factory):
    sys.path.insert(0, str(REPO / "scripts"))
    import measure_rem_reader_places as places
    from connectonion.rem import service
    from connectonion.rem.reader import render
    was, service.mail_available = service.mail_available, lambda kind: False
    directory = tmp_path_factory.mktemp(request.param)
    path = directory / "reader.html"
    try:
        path.write_text(render(places.fixture(request.param, directory), local=True), encoding="utf-8")
    finally:
        service.mail_available = was
    return request.param, places.measure(path, runs=1)


def _places(measured):
    notebook, sizes = measured
    return [(notebook, name, size, numbers) for size, found in sizes.items() for name, numbers in found.items()
            if isinstance(numbers, dict)]


def test_every_place_and_one_record_of_each_kind_was_measured_at_both_sizes(measured):
    import measure_rem_reader_places as places
    notebook, sizes = measured
    assert set(sizes) == {"desktop", "phone"}
    for found in sizes.values():
        assert set(places.PLACES) <= set(found)
        assert {"Person record", "Organisation record", "Project record"} <= set(found)
    if notebook == "graph":
        assert "Entry record" in sizes["desktop"] and "Entry record" in sizes["phone"]


def test_the_first_screen_of_a_place_holds_no_more_blocks_than_its_budget(measured):
    over = {}
    for notebook, name, size, numbers in _places(measured):
        budget = OVER.get((notebook, name, size), RECORD_BLOCKS if name.endswith("record") else PLACE_BLOCKS)
        if numbers["blocks"] > budget:
            over[(notebook, name, size)] = (numbers["blocks"], budget, numbers["names"])
    assert not over, f"(found, budget, the blocks) {over}. See docs/cli/rem-visual-system.md, Density and speed budgets"


def test_a_place_that_came_inside_the_budget_loses_its_allowance(measured):
    stale = {key: (numbers["blocks"], OVER[key]) for notebook, name, size, numbers in _places(measured)
             if (key := (notebook, name, size)) in OVER and numbers["blocks"] < OVER[key]}
    assert not stale, f"(found, allowed) went down: lower or delete these lines of OVER: {stale}"


def test_choosing_a_place_answers_within_a_second_and_the_page_stays_small(measured):
    for notebook, name, size, numbers in _places(measured):
        where = f"{notebook} {name} {size}"
        assert numbers["rendered_ms"] <= numbers["interactive_ms"] < INTERACTIVE_MS, (where, numbers)
        assert numbers["nodes"] < NODES, (where, numbers["nodes"])
        assert numbers["controls"] <= CONTROLS, (where, numbers["controls"])


def test_no_place_scrolls_sideways(measured):
    wide = {(notebook, name, size): numbers["overflow_px"] for notebook, name, size, numbers in _places(measured)
            if numbers["overflow_px"] > 0}
    assert not wide, wide


def test_the_count_tells_a_list_from_its_rows_and_a_container_from_its_parts(tmp_path):
    """The three rules of a block, on a page small enough to count by eye."""
    import measure_rem_reader_places as places
    path = tmp_path / "blocks.html"
    path.write_text("""<!doctype html><style>body{margin:0}#main{height:900px}.row,.cell{height:20px}.wide{height:400px}
      .gone{display:none}.below{margin-top:2000px;height:20px}</style><main id="main">
      <h1>One <a href="#x">link inside the line</a></h1>
      <p class="row">a</p><p class="row">b</p><ul class="short"><li>a list too small to be a container</li></ul>
      <section class="wide"><p class="cell">first part</p><p class="other">second part</p></section>
      <p class="gone">not drawn</p><p class="below">under the first screen</p></main>""", encoding="utf-8")
    with places.chromium() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(path.as_uri())
        found = page.evaluate(places.BLOCKS, isolated_context=False)
        browser.close()
    assert found["names"] == ["h1", "p.row x2", "ul.short", "p.cell", "p.other"]
    assert (found["blocks"], found["controls"], found["words"]) == (5, 1, 19)

"""People, the knowledge graph and Organisations give one number for one thing (#3538), in a real browser (opt in).

The owner saw People at 1323 (its two source chips), the graph at 1359 (every node it drew) and 1352 pages on disk;
Organisations said 51 where the graph said 73. One notebook here, the invented reader notebook with Fernhill
University and its units (tests/fixtures/rem_org_tree_notebook.py), plus a support desk and a held page linked to the
university: neither is one of the people known, so neither may swell the graph. Each surface is read off the page.
"""

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

UNI = "orgs/fernhill-university.md"
# A tag on two organisation pages, so Organisations can be read under a tag filter.
TAGGED_ORGS = ("orgs/fernhill-university.md", "orgs/team-osprey.md")
TAGS = {"partner": {"label": "partner", "kind": "topic", "aliases": []}}
LINK = "- Company: [Fernhill University](../orgs/fernhill-university.md) [1]\n"


def _notebook(root, now):
    from rem_org_tree_notebook import build
    from connectonion.rem import tags
    from connectonion.rem.files import Notebook, state_path, write_json
    build(root, now)
    book = Notebook(root)
    for record in TAGGED_ORGS:
        book.write(record, tags.with_tags(book.read(record), [{"tag": "partner", "citation": ""}]))
    write_json(state_path(root, "tags.json"), {"tags": TAGS})
    for record, name, address in (("people/fernhill-helpdesk.md", "Fernhill Helpdesk", "support@fernhill.example"),
                                  ("people/maybe-someone.md", "Maybe Someone", "maybe@fernhill.example")):
        book.stub_person(record, name, [address], email=address)
        book.write(record, book.read(record).replace("## Facts\n", "## Facts\n" + LINK, 1))
    state = json.loads(state_path(root, "map.json").read_text())
    state["people"] = [*state.get("people", []), {"record": "people/maybe-someone.md", "address": "maybe@fernhill.example",
                                                   "needs_review": True}]
    state_path(root, "map.json").write_text(json.dumps(state))
    return root


@pytest.fixture   # not per module: only a test has a REM cache folder of its own
def built(tmp_path_factory):
    from unittest import mock
    from connectonion.rem import reader as rem_reader
    root = _notebook(tmp_path_factory.mktemp("one-count") / "rem", datetime.now(timezone.utc).replace(hour=12, minute=0))
    with mock.patch("connectonion.rem.service.mail_available", lambda kind: False):
        path = root.parent / "reader.html"
        path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    return path


@pytest.fixture
def page_at(built):
    from patchright.sync_api import sync_playwright
    errors = []
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)

        def open_page(width, hash_):
            context = browser.new_context(viewport={"width": width, "height": 844 if width < 600 else 900}, locale="en-US",
                                          reduced_motion="reduce")
            context.route("http*://**/*", lambda route: route.abort())
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(built.as_uri() + hash_)
            page.locator("#main").wait_for()
            page.evaluate("() => setInterfaceLanguage('en')", isolated_context=False)
            return page

        yield open_page
        browser.close()
    assert not errors, errors


def _number(text, word):
    """The count standing before `word` in a line of the page, or 0 when the line does not name that kind."""
    found = re.search(r"(\d+) " + word + r"\b", text)
    return int(found[1]) if found else 0


@pytest.mark.parametrize("width", [1440, 390])
def test_people_the_graph_and_organisations_agree_on_each_total(page_at, width):
    page = page_at(width, "#c=people")
    totals = page.evaluate("() => REM.totals", isolated_context=False)
    people, orgs = totals["people"]["pages"], totals["orgs"]["pages"]
    # The page renders its totals from the live list (notebookTotal); they must be the census's, not a second copy.
    assert page.evaluate("() => [notebookTotal('people'), notebookTotal('orgs')]", isolated_context=False) == [people, orgs]
    # The total is said under the table, where People says who it leaves out; the head stays the name (#2991).
    foot = page.locator(".r4-people .r4-foot .held-note")
    foot.wait_for()
    assert foot.inner_text().split(" · ")[0] == f"{people} people known"
    assert page.locator(".r4-people h1").inner_text() == "People"

    page = page_at(width, "#view=graph")
    page.locator(".gx-says").wait_for()
    says, legend = page.locator(".gx-says").inner_text(), page.locator(".gx-legend").inner_text()
    # The sentence counts the linked, the legend those with nothing linked yet: two labelled numbers that add up.
    linked, unlinked = _number(says, "people"), _number(legend.partition(":")[2], "people")
    assert linked == totals["people"]["with_edges"] and linked + unlinked == people
    assert _number(says, "organisations") + _number(legend.partition(":")[2], "organisations") == orgs
    # The held page and the desk are still drawn; they are only left out of the counts, as People leaves them out.
    drawn = page.evaluate("() => graphModel().nodes.map(n => n.id)", isolated_context=False)
    counted = page.evaluate("() => graphTallied(graphModel().nodes).map(n => n.id)", isolated_context=False)
    for held in ("people/maybe-someone.md", "people/fernhill-helpdesk.md"):
        assert held in drawn and held not in counted

    page = page_at(width, "#c=orgs")
    page.locator(".ov-list .org-table-row").first.wait_for()
    assert page.locator(".ov-list h1").inner_text() == f"{orgs} organisations"
    # The list folds units under their organisation, so its rows are fewer: the head says so in words.
    tops = page.evaluate("() => orgRows().length", isolated_context=False)
    units = page.evaluate("() => inCategory('orgs').filter(r => byPath(r.parent)).length", isolated_context=False)
    assert tops < orgs and units
    assert page.locator(".ov-list .head-total").inner_text() == f"{tops} at the top level · {units} units inside them"


def test_the_organisations_title_follows_a_tag_filter(page_at):
    page = page_at(1440, "#c=orgs&tag=partner")
    page.locator(".ov-list .org-table-row").first.wait_for()
    shown = page.evaluate("() => listRows('orgs').length", isolated_context=False)
    total = page.evaluate("() => REM.totals.orgs.pages", isolated_context=False)
    # The title counts the pages the filtered list holds, never the notebook's total over a narrower list.
    assert shown == len(TAGGED_ORGS) < total
    assert page.locator(".ov-list h1").inner_text() == f"{shown} organisations"
    tops = page.evaluate("() => orgRows().length", isolated_context=False)
    assert page.locator(".ov-list .head-total").inner_text() == f"{tops} at the top level · 1 unit inside them"

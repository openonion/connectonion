"""An organisation's people, by where they sit (#2992, #3090, #3307), in a real browser (opt in).

Owner, 2026-11-13: «Organization 页面：那应该是一个树状图吧» — the radial picture of
units and people read as scattered dots. The page drew an indented, collapsible tree after that;
real organisations turned out shallow and wide, so #3090 says the same structure as flat rows under
unit headings: every heading says where the unit sits and opens it, every row opens its person, the
most active branch comes first. The list names an organisation's units inside its own row. Fernhill University is invented
(tests/fixtures/rem_org_tree_notebook.py): three branches, six squads, twelve people.
"""

import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_reader_design_browser import org_reader  # noqa: E402,F401

pytestmark = pytest.mark.skipif(
    os.environ.get("CO_REM_BROWSER_TEST") != "1",
    reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome",
)

ROOT = "orgs/fernhill-university.md"
VIEW = "orgView(byPath('" + ROOT + "'))"


def _groups(page):
    """What the directory shows: each group's heading words, where the heading leads, and its people."""
    return page.locator(".ov-people .ov-group").evaluate_all("""groups => groups.map(g => ({
      head: g.querySelector('.ov-unit')?.textContent || '', kind: g.querySelector('.ov-unit')?.dataset.kind || '',
      link: g.querySelector('.ov-unit a')?.getAttribute('href') || '',
      people: [...g.querySelectorAll('.ov-prow .ov-pname')].map(a => a.textContent),
      text: g.textContent}))""")


@pytest.mark.parametrize("width", [1440, 390])
def test_org_page_people_and_units_match_the_data(org_reader, width):
    page = org_reader(width, language="en")
    assert page.locator(".ov-xsvg, .ov-node, .ov-org-tree, [role=tree], [role=treeitem]").count() == 0, "no picture and no tree widget"
    people = page.locator(".ov-people")
    assert people.count() == 1 and people.locator("h2").inner_text() == "People"
    groups = _groups(page)
    units = [group for group in groups if group["kind"] == "unit"]
    # the count is said once, in words
    assert people.locator(".ov-note").first.inner_text() == f"12 people in {len(units)} units, by last contact"
    members = page.evaluate("orgMembers(byPath('" + ROOT + "')).map(p => p.title)", isolated_context=False)
    shown = [name for group in groups for name in group["people"]]
    assert len(members) == 12 and sorted(shown) == sorted(members), "every person once, nobody invented"
    # The most active branch leads; people with no known unit are the last group, never a unit, and are readable.
    assert groups[0]["head"] == "Fieldwork studio" and groups[0]["people"] == ["Basil Thorne"]
    assert groups[-1]["head"] == "Department not known yet" and groups[-1]["kind"] == "loose" and groups[-1]["people"] == ["Petra Lund"]
    assert page.locator(".ov-prow", has_text="Petra Lund").is_visible()
    order = [group["head"].split(" › ")[0] for group in units]
    assert order.index("Fieldwork studio") < min(order.index("Founders programme"), order.index("Global office"))
    # a nested unit says where it sits, and its heading opens it
    osprey = next(group for group in groups if group["head"] == "Fieldwork studio › Osprey squad")
    assert osprey["link"] == "#r=orgs%2Fteam-osprey.md"
    assert set(osprey["people"]) == {"Ilse Marr", "Theo Brand"} and "Developer" in osprey["text"]
    assert sum(group["head"].startswith("Fieldwork studio › ") and "squad" in group["head"] for group in groups) == 6
    # Audit against the tree data: the page shows exactly the groups the data gives, in that order.
    data = page.evaluate("""() => orgPeopleGroups(""" + VIEW + """).map(g => ({
      head: g.loose ? 'Department not known yet' : g.unit ? [...g.chain.map(u => u.name), g.unit.name].join(' › ') : '',
      people: g.people.map(p => p.title)}))""", isolated_context=False)
    assert [(group["head"], group["people"]) for group in groups] == [(group["head"], group["people"]) for group in data]
    tree = page.evaluate("""() => { const rows = []; const visit = u => { for (const child of u.units) {
      rows.push({name: child.name, people: unitPeople(child).map(p => p.title)}); visit(child); } };
      visit(""" + VIEW + """.tree); return rows; }""", isolated_context=False)
    assert len(tree) == 12
    by_unit = {group["head"].split(" › ")[-1]: group["people"] for group in units}
    for unit in tree:
        # a unit's own heading never lists someone the data does not place in it
        assert set(by_unit.get(unit["name"], [])) <= set(unit["people"]), unit
    text = people.inner_text()
    assert "undefined" not in text and "null" not in text and "—" not in text
    # each row says the name, the role when known, and the last contact in words or as a date
    row = page.locator(".ov-prow", has_text="Ilse Marr")
    assert row.locator("time, .ov-pnone").count() == 1
    for part in row.locator(":scope > *").all():
        assert float(part.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")) >= 13
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    frame = people.bounding_box()
    for box in [node.bounding_box() for node in people.locator(".ov-prow, .ov-unit").all()]:
        assert box["x"] >= frame["x"] - 9 and box["x"] + box["width"] <= frame["x"] + frame["width"] + 9


@pytest.mark.parametrize("width", [1440, 390])
def test_org_people_rows_open_the_person_and_headings_open_the_unit(org_reader, width):
    page = org_reader(width, language="en")
    row = page.locator(".ov-prow", has_text="Basil Thorne")
    href = row.locator(".ov-pname").get_attribute("href")
    assert href.startswith("#r=people%2F")
    # the whole row is the name's link: a click away from the name still opens the person
    row.scroll_into_view_if_needed()
    box = row.bounding_box()
    page.mouse.click(box["x"] + box["width"] - 8, box["y"] + box["height"] / 2)
    page.wait_for_function("href => location.hash === href", arg=href)
    page.go_back()
    page.locator(".ov-people").wait_for()
    # keyboard: every row is an ordinary link; the row shows the focus and Enter opens it
    row = page.locator(".ov-prow", has_text="Basil Thorne")
    # arrive by the keyboard (out and back in), so the browser shows focus as it does for a keyboard user
    row.locator(".ov-pname").focus()
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.closest('.ov-people') !== null"), "the next stop is still in the directory"
    page.keyboard.press("Shift+Tab")
    assert page.evaluate("document.activeElement.textContent") == "Basil Thorne"
    assert row.evaluate("e => getComputedStyle(e).outlineStyle") == "solid", "the focused row is outlined"
    page.keyboard.press("Enter")
    page.wait_for_function("href => location.hash === href", arg=href)
    page.locator("#main h1", has_text="Basil Thorne").first.wait_for()  # the hash changes before the page is drawn
    page.go_back()
    page.locator(".ov-people").wait_for()
    # a unit heading opens the unit, whose page lists its own people
    page.locator(".ov-unit a", has_text="Fieldwork studio").first.click()
    page.wait_for_function("location.hash === '#r=orgs%2Ffieldwork-studio.md'")
    page.locator(".ov-name", has_text="Fieldwork studio").wait_for()
    assert page.locator(".ov-people .ov-prow .ov-pname").count() == 8
    assert page.locator(".ov-people .ov-note").first.inner_text().startswith("8 people in ")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_org_list_names_units_inside_their_organisation_and_search_finds_it_by_a_unit(org_reader, width):
    page = org_reader(width, language="en")
    page.evaluate("() => { location.hash = 'c=orgs'; }", isolated_context=False)
    page.locator(".org-list .org-row").first.wait_for()
    tops = page.evaluate("orgRows().length", isolated_context=False)
    assert tops <= page.evaluate("inCategory('orgs').filter(r => !r.parent).length", isolated_context=False)
    assert page.locator(".org-list h1").inner_text() == "Organisations"
    # The head counts every organisation with a page, units included, as the graph does (#3538); the top-level
    # rows the list shows are said beside it in words.
    known, units = page.evaluate("[REM.totals.orgs.pages, inCategory('orgs').filter(r => byPath(r.parent)).length]", isolated_context=False)
    assert page.locator(".org-list .category-head .mono").inner_text() == f"{known} organisations · {tops} at the top level · {units} units inside them"
    names = page.locator(".org-row .org-name a").all_inner_texts()
    assert "Kestrel squad" not in names and "Fieldwork studio" not in names
    assert len(names) + page.locator(".org-thin a").count() == tops
    uni = page.locator(".org-row").filter(has=page.get_by_role("link", name="Fernhill University", exact=True))
    assert "Fieldwork studio" in uni.locator(".org-units a").all_inner_texts()
    labs = page.locator(".org-row, .org-thin").filter(has=page.get_by_role("link", name="Fernhill Labs", exact=True))
    assert labs.count() == 1 and labs.locator(".org-units").count() == 0
    # A unit's name still finds its organisation, and only it.
    page.locator(".org-find").fill("Kestrel")
    assert page.locator(".org-row .org-name a").all_inner_texts() == ["Fernhill University"]
    assert page.locator(".org-list").get_by_role("link", name="Fernhill Labs", exact=True).count() == 0
    page.locator(".org-find").fill("")
    assert page.locator(".org-row .org-name a").all_inner_texts() == names
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

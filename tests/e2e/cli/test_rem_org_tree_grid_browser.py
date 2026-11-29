"""The organisation list says a notebook's hierarchy inside the parent's row (#3037, #3090): no tree to open."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_reader_design_browser import org_reader  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                              reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

ROOT = 'orgs/fernhill-university.md'


def _open(org_reader, width=1440):
    page = org_reader(width, language="zh")
    page.evaluate("location.hash = 'c=orgs'", isolated_context=False)
    page.locator('.org-row').first.wait_for()
    return page


def _row(page, name):
    return page.locator('.org-row').filter(has=page.get_by_role('link', name=name, exact=True).and_(page.locator('.org-name a')))


def _tree(page):
    return page.evaluate("""root => {
      const visit = (r, depth) => [{name:r.title, depth, path:r.path}, ...(r.children || []).flatMap(p => visit(byPath(p), depth+1))];
      return visit(byPath(root), 0);
    }""", ROOT, isolated_context=False)


@pytest.mark.parametrize('width', [1440, 390])
def test_units_are_said_inside_the_parents_row_and_none_is_a_row_of_its_own(org_reader, width):
    page = _open(org_reader, width)
    tree = _tree(page)
    direct = [unit['name'] for unit in tree if unit['depth'] == 1]
    deeper = [unit['name'] for unit in tree if unit['depth'] > 1]
    assert direct and deeper, 'the fixture has units at two depths'
    root = _row(page, 'Fernhill University')
    assert root.count() == 1
    # the direct units are links in the university's own row; deeper ones belong to their unit's page
    assert root.locator('.org-units a').all_inner_texts() == direct
    assert root.locator('.org-units').inner_text() == '包括：' + '、'.join(direct)
    rows = page.locator('.org-row .org-name a').all_inner_texts()
    assert not set(rows) & set(direct + deeper)
    assert not set(page.locator('.org-thin a').all_inner_texts()) & set(direct + deeper)
    # every person anywhere under it is counted once
    assert page.evaluate("orgMembers(byPath('orgs/fernhill-university.md')).length", isolated_context=False) == 12
    assert root.locator('.org-meta').inner_text().startswith('12 人 · ')
    # nothing to expand, flatten or switch
    assert page.locator('.org-list :is(button, select, table, [aria-expanded], [aria-pressed])').count() == 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    box, frame = root.bounding_box(), page.locator('.org-list').bounding_box()
    assert box['x'] >= frame['x'] - 9 and box['x'] + box['width'] <= frame['x'] + frame['width'] + 9
    # a unit's link opens the unit, which says where it sits
    root.locator('.org-units a').first.click()
    page.locator('.ov-page').wait_for()
    assert page.locator('.ov-name').inner_text() == direct[0]
    assert 'Fernhill University' in page.locator('.ov-crumb').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_the_list_remembers_no_collapse_or_column_choice_after_reload(org_reader):
    page = _open(org_reader)
    before = page.locator('.org-row .org-name a').all_inner_texts()
    units = _row(page, 'Fernhill University').locator('.org-units').inner_text()
    page.reload()
    page.locator('.org-row').first.wait_for()
    assert page.locator('.org-row .org-name a').all_inner_texts() == before
    assert _row(page, 'Fernhill University').locator('.org-units').inner_text() == units
    stored = page.evaluate('Object.keys(localStorage)')
    assert not [key for key in stored if 'org-collapsed' in key or 'org-columns' in key or 'org-sort' in key or 'org-mode' in key], stored


@pytest.mark.parametrize('depth', [1, 2])
def test_searching_for_a_unit_at_any_depth_finds_the_organisation_it_belongs_to(org_reader, depth):
    page = _open(org_reader, 390 if depth == 2 else 1440)
    unit = next(unit['name'] for unit in _tree(page) if unit['depth'] == depth)
    page.locator('.org-find').fill(unit)
    # there is no flat mode: the match keeps its context, the organisation's own row
    assert page.locator('.org-row .org-name a').all_inner_texts() == ['Fernhill University']
    assert page.locator('.org-thin').count() == 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

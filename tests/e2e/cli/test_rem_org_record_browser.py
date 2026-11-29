"""#3036: organisation records, measured at desktop and phone widths."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_reader_design_browser import org_reader  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get('CO_REM_BROWSER_TEST') != '1',
                                reason='opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome')


@pytest.mark.parametrize('width', [1440, 390])
@pytest.mark.parametrize('language', ['zh', 'en'])
def test_untouched_org_list_and_page_have_no_task_projection(org_reader, width, language):
    page = org_reader(width, language=language)
    for selector in ('.ov-page', '.org-list'):
        if selector == '.org-list':
            page.evaluate("location.hash = 'c=orgs'", isolated_context=False)
            page.locator(selector).wait_for()
        text = page.locator('#main').inner_text().lower()
        for word in ('今天', '在等你', '等你', 'overdue', 'today', 'waiting on you'):
            assert word not in text, (selector, word, text)
        assert page.locator('.ov-today, .list-today, .ov-chip, .ov-grp').count() == 0
        # the list has one filter field and no chips or tabs that could carry a task state
        assert page.locator('.org-list button, .org-kind-filters').count() == 0


@pytest.mark.parametrize('width', [1440, 390])
def test_org_list_opens_in_recent_contact_order(org_reader, width):
    page = org_reader(width, language='en')
    page.evaluate("location.hash = 'c=orgs'", isolated_context=False)
    page.locator('.org-list .org-row').first.wait_for()
    actual = page.locator('.org-row .org-name a').evaluate_all("links => links.map(a => a.getAttribute('href'))")
    # computed apart from the list's own plan: newest contact first, then more people, then the name
    expected = page.evaluate("""() => { const rows = orgRows().map(orgListRow); for (const d of rows) d.units = orgListUnits(d);
      return rows.filter(d => d.people.length || d.summary || d.last || d.units.length)
        .sort((a,b) => b.last.localeCompare(a.last) || b.people.length - a.people.length || a.r.title.localeCompare(b.r.title)).map(o => href(o.r)); }""", isolated_context=False)
    assert actual == expected and len(actual) >= 2
    # the bands are in their one order, and each row sits in the band its last contact says
    bands = page.locator('.org-band').evaluate_all('bands => bands.map(b => b.dataset.band)')
    assert bands == [band for band in ('recent', 'year', 'older') if band in bands]
    placed = page.evaluate("""() => [...document.querySelectorAll('.org-band')].every(band => [...band.querySelectorAll('.org-name a')].every(a => {
      const d = orgRows().map(orgListRow).find(d => href(d.r) === a.getAttribute('href')); return orgBand(d) === band.dataset.band; }))""", isolated_context=False)
    assert placed


@pytest.mark.parametrize('width', [1440, 390])
def test_org_page_blocks_have_no_reserved_empty_band_and_breadcrumb_leads(org_reader, width):
    page = org_reader(width)
    # a phone's top bar already says where the page sits, so the page's own breadcrumb is not drawn there
    blocks = page.locator(('.ov-over, ' if width == 1440 else '') + '.ov-say, .ov-facts, .ov-rhythm, .ov-people, .ov-milestones, .ov-connections')
    boxes = blocks.evaluate_all("nodes => nodes.map(n => {const r=n.getBoundingClientRect(); return {top:r.top,bottom:r.bottom,cls:n.className};})")
    assert len(boxes) >= 5
    assert all(0 <= b['top'] - a['bottom'] <= 120 for a, b in zip(boxes, boxes[1:])), boxes
    assert all(b['bottom'] - b['top'] > 8 for b in boxes), boxes
    assert page.locator('.ov-stage > :first-child').get_attribute('class') == 'ov-over'


@pytest.mark.parametrize('width', [1440, 390])
def test_org_people_rows_are_the_only_people_directory_and_local_graph_is_absent(org_reader, width):
    page = org_reader(width)
    assert page.locator('.ov-key, .ov-org-tree, #main .gx-attach').count() == 0
    assert page.locator('.ov-people').count() == 1
    links = page.locator('.ov-people .ov-prow a.ov-pname')
    everyone = links.evaluate_all("links => links.map(a => a.getAttribute('href'))")
    assert everyone and len(everyone) == len(set(everyone)), everyone
    first_screen = links.evaluate_all("""links => links.filter(a => a.checkVisibility() &&
      a.getBoundingClientRect().top < innerHeight).map(a => a.getAttribute('href'))""")
    # A listed contact is not repeated elsewhere above the fold (historical prose is not a directory).
    for href in first_screen:
        roster = page.locator(f'.ov-page a[href="{href}"]')
        visible = roster.evaluate_all("""links => links.filter(a => a.checkVisibility() && a.getBoundingClientRect().top < innerHeight &&
          !a.closest('.ov-milestones')).length""")
        assert visible == 1, href


@pytest.mark.parametrize('width', [1440, 390])
@pytest.mark.parametrize('language', ['zh', 'en'])
def test_org_article_says_facts_in_one_reading_column(org_reader, width, language):
    page = org_reader(width, language=language)
    article = page.locator('.ov-page')
    # The Investigate control's ⋯ is the one picture allowed in the head (#3105).
    assert article.locator('.ov-chip, .ov-dot, .ov-mk, .ov-tbar, .ov-tc, .ov-time, svg:not(.inv svg), .updated-label, .fresh-label, .fresh-dot, .ov-stats, .ov-sq, .pill, .badge, .chip, .ov-card, .ov-unsure-d, .ov-cool, .ov-two').count() == 0
    opening = article.locator('.ov-opening').inner_text()
    facts = page.evaluate("""() => { const v = orgView(byPath('orgs/fernhill-university.md'));
      return {summary: known(v.r).summary, n: v.people.length, first: calendarDate(v.first), last: calendarDate(v.last)}; }""", isolated_context=False)
    # One sentence of state: the start of what the page says it is. The count and the dates are each said once,
    # where they belong (#3090): the people under People, the dates among the facts.
    assert opening and facts['summary'].startswith(opening.rstrip('。.')[:24])
    assert article.locator('.ov-opening').count() == 1 and facts['first'] not in opening
    assert facts['first'] in article.locator('.ov-facts').inner_text() and facts['last'] in article.locator('.ov-facts').inner_text()
    assert str(facts['n']) in article.locator('.ov-people .ov-note').first.inner_text()
    assert article.locator('.ov-facts dt').count() == article.locator('.ov-facts dd').count() >= 2
    assert all(text.strip() and text.strip() != '—' for text in article.locator('.ov-facts dd').all_inner_texts())
    bounds = article.bounding_box()
    assert bounds['width'] <= 760
    aligned = article.locator('.ov-say, .ov-facts, .ov-people, .ov-milestones').evaluate_all(
        'nodes => nodes.map(n => n.getBoundingClientRect().left)')
    assert all(abs(left - bounds['x']) <= 1 for left in aligned), aligned
    assert article.locator('.ov-milestones time').count() == 4
    assert article.locator('.ov-milestones').inner_text().count('confirmed the final demo week') == 1
    # history: the date hangs in its own column at desktop width, and never crowds the words on a phone
    time, words = article.locator('.ov-milestones li time').first.bounding_box(), article.locator('.ov-milestones li p').first.bounding_box()
    assert time['x'] + time['width'] <= words['x'] + 1 if width == 1440 else time['y'] + time['height'] <= words['y'] + 1 or time['x'] + time['width'] <= words['x'] + 1
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    # the full memory follows the page itself, once; there is no second fact list or jump link in between
    assert page.locator('.ov-coda').count() == 0
    assert page.locator('#main summary.deep-head', has_text='完整记忆与来源' if language == 'zh' else 'Full memory and sources').count() == 1
    assert page.evaluate("document.querySelector('.ov-page').compareDocumentPosition(document.querySelector('.deep-note')) & Node.DOCUMENT_POSITION_FOLLOWING") == 4

"""The organisation list (#3090): one column of worded bands, the same at 1440 and at 390. No table."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from test_rem_people_table_browser import browser, _reader_html  # noqa: F401

pytestmark = pytest.mark.skipif(os.environ.get('CO_REM_BROWSER_TEST') != '1',
                                reason='opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome')

SETUP = r'''() => {
 const fact = value => [{value, citations:[], qualifier:''}];
 const records = [
  {path:'orgs/cedar.md',title:'Cedar Works',category:'orgs',kind:'company',people:['people/fern.md'],children:['orgs/team.md'],facts:{Website:fact('https://cedar.example'), Location:fact('Harbour'), 'What they do':fact('Builds instruments'), 'First contact':fact('2024-01-01'), 'Legal entity':fact('Cedar Works Ltd')},logo:'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aG1cAAAAASUVORK5CYII='},
  {path:'orgs/team.md',title:'Field team',category:'orgs',unit_kind:'team',kind:'team',parent:'orgs/cedar.md',people:['people/fern.md'],facts:{}},
  {path:'orgs/elm.md',title:'Elm Desk',category:'orgs',kind:'service',people:['people/elm.md'],facts:{}},
  {path:'orgs/ash.md',title:'Ash',category:'orgs',people:[],facts:{}},
  {path:'people/fern.md',title:'Fern Vale',category:'people',text:'# Fern Vale\n\n## Facts\n- Email: fern@cedar.example\n- First contact: 2024-01-01\n- Last contact: 2026-09-30', index:{relationship:{messages_90d:9,last_mail:'2026-09-30',weekly_messages:Array(52).fill(2)}}},
  {path:'people/elm.md',title:'Elm Reed',category:'people',text:'# Elm Reed\n\n## Facts\n- Email: elm@elm.example\n- Last contact: 2026-09-01',index:{relationship:{messages_90d:3,last_mail:'2026-09-01',weekly_messages:Array(52).fill(1)}}}
 ];
 REM.records.splice(0, REM.records.length, ...records.map(r=>({text:'# '+r.title+'\n\n## Facts\n- Last contact: Unknown',...r})));
 FACTS.clear(); render();
}'''


def _open(browser, tmp_path, monkeypatch, width):
    page = browser.new_page(viewport={'width':width, 'height':1000 if width > 500 else 844})
    page.route('http*://**/*', lambda route: route.abort())
    page.goto(_reader_html(tmp_path, monkeypatch) + '#c=orgs')
    page.evaluate(SETUP, isolated_context=False)
    page.locator('.org-row').first.wait_for()
    return page


def _names(page, scope='.org-list'):
    """The organisations that have a row, in reading order."""
    return page.locator(scope + ' .org-row .org-name a').all_inner_texts()


def _row(page, name):
    return page.locator('.org-row').filter(has=page.locator('.org-name a', has_text=name))


def _date(page, day):
    """The reader's own short date for a day: its wording follows the browser's locale."""
    return page.evaluate('day => calendarDate(day)', day, isolated_context=False)


def _heat(row):
    return row.locator('.org-strip li').evaluate_all('cells => cells.map(c => c.dataset.heat)')


@pytest.mark.parametrize('width', [1440, 390])
def test_org_list_is_one_column_of_words_with_units_inside_and_a_run_of_bare_names(browser, tmp_path, monkeypatch, width):
    page = _open(browser, tmp_path, monkeypatch, width)
    # the place's standard head, one filter field, and nothing else to operate
    assert page.locator('.org-list .category-head h1').inner_text() == 'Organisations'
    # Every organisation with a page, the unit included (#3538), then the rows the list shows, in words.
    assert page.locator('.org-list .category-head .mono').inner_text() == '4 organisations · 3 at the top level · 1 unit inside them'
    assert page.locator('.org-list input').count() == 1 and page.locator('.org-list :is(button, select, table)').count() == 0
    assert page.locator('.org-band h2').all_inner_texts() == ['In touch in the last 30 days']
    # newest contact first; the unit is not a row of its own
    assert _names(page) == ['Cedar Works', 'Elm Desk']
    cedar = _row(page, 'Cedar Works')
    assert cedar.locator('.org-say').inner_text() == 'Builds instruments'
    assert cedar.locator('.org-units').inner_text() == 'Includes Field team'
    assert cedar.locator('.org-units a').get_attribute('href').endswith('orgs%2Fteam.md')
    assert cedar.locator('.org-meta').inner_text() == '1 person · last contact ' + _date(page, '2026-09-30')
    assert _row(page, 'Elm Desk').locator('.org-meta').inner_text() == '1 person · last contact ' + _date(page, '2026-09-01')
    assert _row(page, 'Elm Desk').locator('.org-say, .org-units').count() == 0
    # a real logo is drawn; nothing stands in for a missing one
    assert page.locator('.org-list img').count() == 1
    assert cedar.locator('img.org-logo').get_attribute('src').startswith('data:image/png;base64,')
    assert page.locator('.org-list :is(.org-mark, .org-tile, .org-derived)').count() == 0
    # twelve months, each said in words, on one scale: Elm's steady 1 a week is lighter than Cedar's 2
    assert cedar.locator('.org-strip').get_attribute('aria-label') == 'Messages with Cedar Works over the last 12 months: 104'
    assert _heat(cedar) == ['4'] * 12 and _heat(_row(page, 'Elm Desk')) == ['2'] * 12
    cells = cedar.locator('.org-strip li')
    assert cells.count() == 12
    for i in range(12):
        words = cells.nth(i).get_attribute('title')
        assert words == cells.nth(i).get_attribute('aria-label') and words.endswith(cells.nth(i).get_attribute('data-count') + ' messages')
    assert cells.nth(11).get_attribute('title').startswith('September 2026')
    # nothing known but the name: one dense run of links, last
    assert page.locator('.org-thin h2').inner_text() == 'Only a name so far'
    assert page.locator('.org-thin a').all_inner_texts() == ['Ash']
    assert page.locator('.org-bands > *').last.get_attribute('class') == 'org-thin'
    text = page.locator('#main').inner_text()
    assert '—' not in text and 'Derived' not in text
    for word in ('waiting','overdue','open items','who wrote last','reply speed','今天','等你'):
        assert word not in text.lower()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    # one column: every row starts on the same edge and no row is wider than the reading measure
    boxes = [row.bounding_box() for row in page.locator('.org-row').all()]
    assert len({round(box['x']) for box in boxes}) == 1 and all(box['width'] <= 720 + 16 for box in boxes)
    for locator in (cedar.locator('.org-name'), cedar.locator('.org-say'), cedar.locator('.org-meta'), page.locator('.org-band h2').first):
        assert float(locator.evaluate('e => parseFloat(getComputedStyle(e).fontSize)')) >= 13
    assert cedar.locator('.org-name').evaluate('e => getComputedStyle(e).fontSize + " " + getComputedStyle(e).fontWeight') == '15px 600'


BANDS = r"""language => {
  const elm = byPath('people/elm.md');
  elm.text = '# Elm Reed\n\n## Facts\n- Email: elm@elm.example\n- Last contact: 2026-03-01';
  elm.index.relationship.last_mail = '2026-03-01';
  REM.records.push({path:'orgs/oak.md',title:'Oak Hall',category:'orgs',people:['people/oak.md'],facts:{},text:'# Oak Hall'},
    {path:'people/oak.md',title:'Oak Lane',category:'people',text:'# Oak Lane\n\n## Facts\n- Last contact: 2024-05-01'},
    {path:'orgs/yew.md',title:'Yew Court',category:'orgs',people:['people/yew.md'],facts:{},text:'# Yew Court'},
    {path:'people/yew.md',title:'Yew Marsh',category:'people',text:'# Yew Marsh'});
  KNOWN.clear(); FACTS.clear(); PARSED_FACTS.clear(); setInterfaceLanguage(language); render();
}"""


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_org_list_bands_are_worded_by_last_contact(browser, tmp_path, monkeypatch, language):
    page = _open(browser, tmp_path, monkeypatch, 1440)
    page.evaluate(BANDS, language, isolated_context=False)
    words = {'en': ['In touch in the last 30 days', 'Earlier this year', 'Longer ago, or no contact on record'],
             'zh': ['最近 30 天有往来', '今年早些时候', '更早以前，或没有往来记录']}[language]
    assert page.locator('.org-band h2').all_inner_texts() == words
    assert page.locator('.org-band').evaluate_all('bands => bands.map(b => b.dataset.band)') == ['recent', 'year', 'older']
    assert _names(page, '[data-band=recent]') == ['Cedar Works']
    assert _names(page, '[data-band=year]') == ['Elm Desk']
    # a dated contact comes before a page with none; the one with none says so in words
    assert _names(page, '[data-band=older]') == ['Oak Hall', 'Yew Court']
    assert _row(page, 'Yew Court').locator('.org-meta').inner_text() == ('1 人 · 没有往来记录' if language == 'zh' else '1 person · no contact on record')
    assert _row(page, 'Oak Hall').locator('.org-strip').count() == 0
    assert page.locator('.org-thin a').all_inner_texts() == ['Ash']
    if language == 'zh':
        assert page.locator('.org-thin h2').inner_text() == '目前只知道名字'
        assert _row(page, 'Cedar Works').locator('.org-units').inner_text() == '包括：Field team'


def test_org_row_opens_its_page_and_a_unit_link_opens_the_unit(browser, tmp_path, monkeypatch):
    page = _open(browser, tmp_path, monkeypatch, 1440)
    cedar = _row(page, 'Cedar Works')
    box = cedar.bounding_box()
    # the whole row is the name's link: a click on its empty middle opens the organisation
    page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] - 6)
    page.locator('.ov-page').wait_for()
    assert page.evaluate('location.hash').endswith('orgs%2Fcedar.md')
    page.go_back()
    page.locator('.org-row').first.wait_for()
    _row(page, 'Cedar Works').locator('.org-units a').click()
    page.locator('.ov-page').wait_for()
    assert page.evaluate('location.hash').endswith('orgs%2Fteam.md')
    page.go_back()
    page.locator('.org-row').first.wait_for()
    # keyboard: the field, then each row's name; the row shows the focus; a hovered row is filled from the token
    page.locator('.org-find').focus()
    page.keyboard.press('Tab')
    assert page.evaluate('document.activeElement.textContent') == 'Cedar Works'
    assert _row(page, 'Cedar Works').evaluate('e => getComputedStyle(e).outlineStyle') == 'solid'
    page.keyboard.press('Tab')
    assert page.evaluate('document.activeElement.textContent') == 'Field team'
    _row(page, 'Elm Desk').hover()
    page.wait_for_timeout(250)
    fill = page.evaluate("() => { const probe = document.createElement('i'); probe.style.background = 'var(--fill-hover)'; document.body.append(probe); const c = getComputedStyle(probe).backgroundColor; probe.remove(); return c; }")
    assert _row(page, 'Elm Desk').evaluate('e => getComputedStyle(e).backgroundColor') == fill


@pytest.mark.parametrize('width', [1440, 390])
def test_org_filter_is_one_localised_field_that_finds_people_units_and_domains(browser, tmp_path, monkeypatch, width):
    page = _open(browser, tmp_path, monkeypatch, width)
    page.evaluate("() => { setInterfaceLanguage('zh'); }", isolated_context=False)
    find = page.locator('.org-list input[type=search]')
    assert find.get_attribute('placeholder') == '搜索组织、联系人或域名'
    assert find.bounding_box()['width'] >= 180
    assert find.bounding_box()['height'] >= (44 if width == 390 else 40)
    find.focus()
    assert find.evaluate("e => getComputedStyle(e).outlineStyle") == 'solid'
    for query, found in (('fern', ['Cedar Works']), ('field team', ['Cedar Works']), ('elm.example', ['Elm Desk']), ('CEDAR', ['Cedar Works'])):
        find.fill(query)
        assert _names(page) == found, query
        assert page.locator('.org-thin').count() == 0
    find.fill('ash')
    assert _names(page) == [] and page.locator('.org-thin a').all_inner_texts() == ['Ash']
    find.fill('no-invented-match-zzzz')
    assert page.locator('.org-row').count() == 0 and page.locator('.empty a').count() == 1
    page.locator('.empty a').click()
    assert page.locator('.empty').count() == 0 and find.input_value() == ''
    assert _names(page) == ['Cedar Works', 'Elm Desk']
    # the filter survives a re-render, and Enter opens the first match
    find.fill('elm')
    page.evaluate('render()', isolated_context=False)
    assert page.locator('.org-find').input_value() == 'elm' and _names(page) == ['Elm Desk']
    page.locator('.org-find').press('Enter')
    page.locator('.ov-page').wait_for()
    assert page.evaluate('location.hash').endswith('orgs%2Felm.md')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('width', [1440, 390])
def test_private_org_row_keeps_its_lock_in_words_and_shows_nothing_behind_it(browser, tmp_path, monkeypatch, width):
    page = _open(browser, tmp_path, monkeypatch, width)
    page.evaluate("() => { byPath('orgs/cedar.md').private = true; render(); }", isolated_context=False)
    cedar = _row(page, 'Cedar Works')
    assert cedar.locator('.ov-lock').inner_text() == 'Personal · shown only on this Mac'
    assert cedar.locator('.org-say, .org-units, .org-side, .org-strip, img').count() == 0
    assert 'Field team' not in page.locator('.org-list').inner_text()
    page.locator('.org-find').fill('fern')
    assert page.locator('.org-row').count() == 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


CROWD = r"""() => {
  const cedar = byPath('orgs/cedar.md');
  cedar.title = 'The Cedar Works Cooperative Society for Field Instruments and Independent Laboratories of the Northern Sound';
  for (let i = 0; i < 9; i++) {
    REM.records.push({path:'orgs/u' + i + '.md',title:'Unit with a fairly long name number ' + i,category:'orgs',unit_kind:'team',parent:'orgs/cedar.md',people:[],facts:{},text:'# Unit'});
    cedar.children.push('orgs/u' + i + '.md');
  }
  REM.records.push({path:'orgs/long.md',title:'Averyveryverylongunbrokenorganisationnamewithoutanyspacesatallinit',category:'orgs',people:[],facts:{},text:'# Long'});
  KNOWN.clear(); FACTS.clear(); render();
}"""


@pytest.mark.parametrize('width', [1440, 390])
@pytest.mark.parametrize('scheme', ['light', 'dark'])
def test_long_names_many_units_and_missing_facts_stay_inside_the_column(browser, tmp_path, monkeypatch, width, scheme):
    page = _open(browser, tmp_path, monkeypatch, width)
    page.emulate_media(color_scheme=scheme)
    page.evaluate(CROWD, isolated_context=False)
    cedar = page.locator('.org-row').first
    assert cedar.locator('.org-units a').count() >= 1
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    frame = page.locator('.org-list').bounding_box()
    for box in [node.bounding_box() for node in page.locator('.org-row, .org-thin p, .org-strip, .org-meta').all()]:
        assert box['x'] >= frame['x'] - 9 and box['x'] + box['width'] <= frame['x'] + frame['width'] + 9
    # the strip and the words never sit on top of each other
    strip, meta = cedar.locator('.org-strip').bounding_box(), cedar.locator('.org-meta').bounding_box()
    assert strip['y'] + strip['height'] <= meta['y'] + 1 or meta['y'] + meta['height'] <= strip['y'] + 1 or strip['x'] >= meta['x'] + meta['width'] - 1 or meta['x'] >= strip['x'] + strip['width'] - 1

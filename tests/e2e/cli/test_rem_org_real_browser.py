"""Sparse organisation records and long summaries, without owner notebook data."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_org_list_browser import _date, _names, _open, _row, browser  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get('CO_REM_BROWSER_TEST') != '1',
                              reason='opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome')


@pytest.mark.parametrize('width', [1440, 390])
def test_long_org_summary_is_one_sentence_of_two_lines_in_the_list_and_whole_on_the_page(browser, tmp_path, monkeypatch, width):
    page = _open(browser, tmp_path, monkeypatch, width)
    sentence = 'Builds instruments for field research and supports independent laboratories across every coast, valley and island of the northern sound'
    summary = sentence + '. ' + 'It also lends them to schools. ' * 9
    page.evaluate("""summary => {
      const r = byPath('orgs/cedar.md');
      r.kind = '';
      r.text = '# Cedar Works\\n\\n' + summary + '\\n\\n## Facts\\n- What they do: ' + summary;
      r.facts['What they do'] = [{value:summary}];
      KNOWN.clear(); FACTS.clear(); render();
    }""", summary, isolated_context=False)
    row = _row(page, 'Cedar Works')
    say = row.locator('.org-say')
    # the list says one sentence, the first one, and never more than two lines of it
    assert say.inner_text().startswith(sentence[:40]) and 'lends them' not in say.inner_text()
    assert say.evaluate('e => e.getBoundingClientRect().height <= 2 * parseFloat(getComputedStyle(e).lineHeight) + 1')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    row.locator('.org-name a').click()
    page.locator('.ov-page').wait_for()
    assert 'It also lends them to schools.' in page.locator('.ov-page').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('language,placeholder', [('en', 'Unknown — not investigated yet.'),
                                                 ('zh', '未知 — 尚未调查。')])
@pytest.mark.parametrize('width', [1440, 390])
def test_mapped_org_shows_known_people_link_only_connections_and_no_empty_facts(
        browser, tmp_path, monkeypatch, language, placeholder, width):
    page = _open(browser, tmp_path, monkeypatch, width)
    page.evaluate('''({language,placeholder}) => {
      for (const path of ['orgs/cedar.md','orgs/team.md']) {
        const r = byPath(path);
        r.kind = '';
        r.text = '# ' + r.title + '\\n\\n' + placeholder + '\\n\\n## Facts\\n- Website: Unknown\\n- First contact: 2024-01-01';
        r.facts = {};
      }
      byPath('orgs/cedar.md').organisations = ['orgs/team.md', 'orgs/elm.md'];
      byPath('people/fern.md').text = '# Fern Vale\\n\\n## Facts\\n- First contact: 2024-01-01';
      setInterfaceLanguage(language); KNOWN.clear(); FACTS.clear(); render();
    }''', {'language': language, 'placeholder': placeholder}, isolated_context=False)
    assert placeholder not in page.locator('.org-list').inner_text()
    cedar = _row(page, 'Cedar Works')
    assert cedar.locator('.org-say').count() == 0 and '—' not in cedar.inner_text()
    cedar.locator('.org-name a').click()
    page.locator('.ov-page').wait_for()
    # nothing is known about what it is: the page says nothing instead of a placeholder or a recited count
    assert page.locator('.ov-opening').count() == 0
    assert page.locator('.ov-prow .ov-pname').all_inner_texts() == ['Fern Vale']
    assert '2024' in page.locator('.ov-facts').inner_text()
    assert placeholder not in page.locator('.ov-page').inner_text()
    # #3397: a connection with no written reason names how the pages meet, never a placeholder summary.
    # Field team is this organisation's own unit and already heads its people above, so it is not said twice (#3090).
    assert page.locator('.ov-connections p').all_inner_texts() == [
        'Elm Desk — 组织 · 这页里提到过' if language == 'zh' else 'Elm Desk — Organisation · Mentioned on this page']
    assert page.locator('.ov-connections p a').get_attribute('href')
    assert 'Unknown' not in page.locator('.ov-facts').inner_text() and '未知' not in page.locator('.ov-facts').inner_text()
    assert page.locator('.ov-about').count() == 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('width', [1440, 390])
@pytest.mark.parametrize('stored', [False, True], ids=['page-en', 'cached-zh'])
@pytest.mark.parametrize('source', ['lead', 'who', 'relationship', 'what', 'to-you', 'model-to-you', 'model-what'])
def test_org_placeholder_paths_say_nothing_in_source_and_cached_translation(
        browser, tmp_path, monkeypatch, width, stored, source):
    page = _open(browser, tmp_path, monkeypatch, width)
    page.evaluate(r'''({stored,source}) => {
      const placeholder = stored ? 'Unknown — 尚未调查' : 'Unknown — not investigated yet.';
      const sections = {who:'Who they are', relationship:'Our relationship'};
      const fields = {what:'What they do', 'to-you':'To you'};
      for (const path of ['orgs/cedar.md','orgs/team.md']) {
        const r = byPath(path);
        delete r.original; delete r.shown; delete r.readLanguage;
        r.kind = ''; r.facts = {}; r.to_you = ''; r.translations = {};
        const body = source === 'lead' ? placeholder
          : sections[source] ? '## ' + sections[source] + '\n- ' + placeholder
          : fields[source] ? '## Facts\n- ' + fields[source] + ': ' + placeholder : '';
        const text = '# ' + r.title + '\n\n' + body;
        r.text = stored ? '# ' + r.title + '\n\nUnknown — not investigated yet.' : text;
        if (stored) r.translations.zh = text;
        if (source === 'model-to-you') r.to_you = placeholder;
        if (source === 'model-what') r.facts['What they do'] = [{value:placeholder}];
      }
      byPath('orgs/cedar.md').organisations = ['orgs/team.md', 'orgs/elm.md'];
      KNOWN.clear(); FACTS.clear(); PARSED_FACTS.clear(); setInterfaceLanguage(stored ? 'zh' : 'en'); render();
    }''', {'stored': stored, 'source': source}, isolated_context=False)
    cedar = _row(page, 'Cedar Works')
    assert cedar.locator('.org-say').count() == 0
    assert '—' not in page.locator('.org-list').inner_text()
    cedar.locator('.org-name a').click()
    page.locator('.ov-page').wait_for()
    assert page.locator('.ov-opening').count() == 0
    # #3397: a connection with no written reason names how the pages meet, never a placeholder summary.
    # Field team is this organisation's own unit and already heads its people above, so it is not said twice (#3090).
    assert page.locator('.ov-connections p').all_inner_texts() == [
        'Elm Desk — 组织 · 这页里提到过' if stored else 'Elm Desk — Organisation · Mentioned on this page']
    # Fern's business email still supplies a known website; only unknown/empty facts disappear.
    site = page.locator('.ov-facts dd').filter(has=page.locator('a[href="https://cedar.example"]'))
    assert site.all_inner_texts() == ['cedar.example']
    assert site.evaluate('dd => dd.previousElementSibling.textContent') == ('网站' if stored else 'Website')
    assert '—' not in page.locator('.ov-facts').inner_text()
    assert '尚未调查' not in page.locator('.ov-page').inner_text()
    assert 'not investigated yet' not in page.locator('.ov-page').inner_text()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('width', [1440, 390])
@pytest.mark.parametrize('suffix', ['（邮件签名）。', ' (mail footer)'], ids=['free-text', 'qualifier'])
def test_long_org_location_is_whole_on_the_page(
        browser, tmp_path, monkeypatch, width, suffix):
    page = _open(browser, tmp_path, monkeypatch, width)
    location = '47 Lantern Avenue, Suite 820, Port Alder, OR 97000, Fictionland' + suffix
    page.evaluate(r'''location => {
      const r = byPath('orgs/cedar.md');
      r.text = '# Cedar Works\n\nBuilds instruments.\n\n## Facts\n- Location: ' + location;
      r.facts = {};
      KNOWN.clear(); FACTS.clear(); PARSED_FACTS.clear(); setInterfaceLanguage('zh'); render();
    }''', location, isolated_context=False)
    # the list has no location column (#3090): the address is said once, whole, on the organisation's page
    assert 'Lantern Avenue' not in page.locator('.org-list').inner_text()
    _row(page, 'Cedar Works').locator('.org-name a').click()
    page.locator('.ov-page').wait_for()
    said = page.locator('.ov-facts').inner_text()
    # free text stays as written; a qualifier is the fact list's own note beside the address, as on every page
    assert (location in said) if suffix.startswith('（') else (location[:-len(suffix)] in said and 'mail footer' in said)
    assert page.locator('.ov-facts dt').all_inner_texts()[:1] == ['位置']
    assert page.locator('.ov-facts dd').first.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_zero_org_activity_draws_no_strip_and_never_reorders_the_list(browser, tmp_path, monkeypatch):
    page = _open(browser, tmp_path, monkeypatch, 1440)
    before = _names(page)
    page.evaluate("""() => {
      const r = byPath('people/fern.md');
      r.index.relationship.messages_90d = 0;
      r.index.relationship.weekly_messages = Array(52).fill(0);
      render();
    }""", isolated_context=False)
    # no mail on record is not twelve empty cells: the strip is left out and the words still say the last contact
    assert _row(page, 'Cedar Works').locator('.org-strip').count() == 0
    assert _row(page, 'Cedar Works').locator('.org-meta').inner_text() == '1 person · last contact ' + _date(page, '2026-09-30')
    assert _row(page, 'Elm Desk').locator('.org-strip li').count() == 12
    assert _names(page) == before == ['Cedar Works', 'Elm Desk']
    text = page.locator('.org-list').inner_text()
    assert '0 messages' not in text and '—' not in text


@pytest.mark.parametrize('language', ['en', 'zh'])
@pytest.mark.parametrize('width', [1440, 390])
def test_an_unclassified_org_gets_no_invented_kind_and_its_unit_stays_inside_the_parent(
        browser, tmp_path, monkeypatch, language, width):
    page = _open(browser, tmp_path, monkeypatch, width)
    page.evaluate("""language => {
      delete byPath('orgs/team.md').unit_kind; delete byPath('orgs/team.md').kind;
      setInterfaceLanguage(language);
    }""", language, isolated_context=False)
    for _ in range(2):
        # the list has no kind chips and no kind column (#3090): a missing kind is simply not said
        text = page.locator('.org-list').inner_text()
        assert 'Unclassified' not in text and '未分类' not in text and '—' not in text
        assert page.locator('.org-list :is(button, [aria-pressed])').count() == 0
        assert _names(page) == ['Cedar Works', 'Elm Desk']
        assert _row(page, 'Cedar Works').locator('.org-units a').all_inner_texts() == ['Field team']
        assert page.locator('.org-thin a').all_inner_texts() == ['Ash']
        page.evaluate('render()', isolated_context=False)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

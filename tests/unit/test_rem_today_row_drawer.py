"""Opening a Today row must never blank the page — on a snapshot most of all.

Owner, 2026-11-30: on a rendered snapshot, clicking the first row's 「打开这一条」 left `#main` empty, the sidebar alone,
every time. The row's thread and draft opening beside the list is the whole point of the compact index (owner,
2026-11-29), so a row that is a white screen is a broken page, not a slow one.
"""

from pathlib import Path

from connectonion.rem import reader as rem_reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook

from test_rem_ui_truth_rc33 import _open_rendered


def _two_asks_one_topic(root: Path) -> None:
    """Two people whose asks name the same project page: one line, with an "also on this" name under it."""
    prepare(root)
    book = Notebook(root)
    book.stub_project("projects/atlas.md", "Atlas rollout", [])
    book.write("people/ines.md", "# Ines Halvorsen\n\n## Open threads\n"
               "- Ines asked the user to sign off the Atlas rollout plan by Friday.\n\n"
               "## Sources\n- [1] outlook:fixture-ines — 2026-11-22\n")
    book.write("people/tomas.md", "# Tomás Reyes\n\n## Open threads\n"
               "- Tomás asked the user to approve the Atlas rollout budget.\n\n"
               "## Sources\n- [1] outlook:fixture-tomas — 2026-11-22\n")


def test_opening_a_row_that_shares_a_topic_keeps_the_page_and_opens_its_thread(tmp_path):
    root = tmp_path / "rem"
    _two_asks_one_topic(root)
    html_path = tmp_path / "reader.html"
    html_path.write_text(rem_reader.render(root, local=True), encoding="utf-8")

    pw, browser, page = _open_rendered(html_path, 1440, 900)
    try:
        before = page.evaluate("""() => {
          REM.live = false;                       // the snapshot page the owner reads offline
          location.hash = '#';
          render();
          const rows = [...document.querySelectorAll('#main .today-row[data-path]')];
          return {rows: rows.length, also: document.querySelectorAll('#main .today-row').length,
                  main: document.getElementById('main').children.length};
        }""", isolated_context=False)
        assert before['rows'] >= 1, "fixture did not reach the list"
        first = page.locator("#main .today-row[data-path]").first
        path = first.get_attribute("data-path")
        first.locator(".today-row-open").click()
        page.wait_for_timeout(300)

        after = page.evaluate("""() => {
          const detail = document.getElementById('today-detail');
          return {
            main: !!document.getElementById('main'),
            children: document.getElementById('main')?.children.length || 0,
            html: document.getElementById('main')?.innerHTML.length || 0,
            detail: !!detail,
            card: detail?.querySelector('.qcard')?.getAttribute('data-path') || null,
            items: detail?.querySelectorAll('.qcard .qitems > li').length || 0,
            acts: detail?.querySelectorAll('.qcard .card-acts').length || 0,
            close: !!detail?.querySelector('.qclose'),
            also: detail?.querySelector('.today-detail-also')?.textContent || null,
            text: (detail?.textContent || '').slice(0, 200),
            enabled: [...(detail?.querySelectorAll('button') || [])].filter(b => !b.disabled).map(b => b.textContent.trim()),
            rows: document.querySelectorAll('#main .today-row[data-path]').length};
        }""", isolated_context=False)
        # The page is still the page: #main holds content, the list is still above the drawer.
        assert after['main'] and after['children'] > 0 and after['html'] > 0, after
        assert after['rows'] == before['rows'], after
        # And the drawer is this row's own card, one click from the line: its thread, its also-on names, its actions.
        assert after['detail'] and after['card'] == path, after
        assert after['items'] >= 1 and after['close'] and after['acts'] >= 1, after
        assert after['also'] == 'Also on this: Tomás Reyes', after
        assert 'Ines' in after['text'], after
        # A snapshot can show the work but not do it: no verb there is live, only Close and Show more answer.
        assert all(word in ('Close', 'Show more') for word in after['enabled']), after
    finally:
        browser.close()
        pw.stop()

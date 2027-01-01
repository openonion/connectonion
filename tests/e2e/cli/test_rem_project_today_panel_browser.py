"""A project page's "N open items are in Today" line opens the Waiting view filtered to that project, with its
items shown — not the reply deck, which holds no card keyed to a project, so the line used to land on an
unrelated card or an empty off-screen panel (#3165). Invented notebook.
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")


def _reader(tmp_path):
    from connectonion.rem import reader as rem_reader
    from rem_reader_notebook import build
    build(tmp_path / "rem", datetime(2026, 11, 20, tzinfo=timezone.utc))
    html = rem_reader.render(tmp_path / "rem", local=True)
    path = tmp_path / "reader.html"
    path.write_text(html, encoding="utf-8")
    return path


@pytest.mark.parametrize("width", [390, 1440])
def test_the_project_today_line_opens_the_waiting_view_filtered_to_that_project(tmp_path, width):
    from patchright.sync_api import expect, sync_playwright
    path = _reader(tmp_path)
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": width, "height": 900}, locale="en-US")
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(path.as_uri() + "#r=projects%2Fharbour.md")
        page.locator("#main").wait_for()
        link = page.locator(".project-today-link").first
        assert link.is_visible()
        words = link.inner_text()
        assert "in Today" in words, words
        link.click()
        page.locator(".bau-dirs").wait_for(timeout=3000)
        if os.getenv("CO_REM_SHOTS"):
            page.screenshot(path=Path(os.environ["CO_REM_SHOTS"]) / f"project-{width}.png")
        # The second sentence in the notebook is context, not an actionable row.
        assert words.startswith("1 "), words
        active = page.locator(".open-chips .chip.on")
        assert "Harbour" in active.inner_text(timeout=2000)
        rows = page.locator(".waiting-list .waiting-row")
        assert rows.count() == 1
        assert rows.first.get_attribute("data-path") == "projects/harbour.md"
        assert page.locator(".bau-dir-n").all_text_contents() == ["1", "0"]
        subject = rows.first.locator(".waiting-subject")
        assert subject.evaluate("""node => {
          const r = node.getBoundingClientRect();
          return node.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
        }""")
        subject.click()
        page.locator("a.bau-back").click(timeout=3000)
        active.wait_for(timeout=3000)
        assert rows.count() == 1
        page.locator(".bau-dir").last.click()
        expect(page.locator(".bau-dir").last).to_have_attribute("aria-selected", "true")
        assert active.is_visible()
        expect(rows).to_have_count(0)
        page.locator(".bau-dir").first.click()
        subject.wait_for(timeout=3000)
        active.click()
        page.locator(".open-chips .chip.on").wait_for(state="hidden", timeout=3000)
        assert rows.count() > 1
        browser.close()


def test_project_only_waiting_on_others_and_unavailable_bookmark(tmp_path):
    from patchright.sync_api import expect, sync_playwright
    path = _reader(tmp_path)
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844}, locale="en-US")
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(path.as_uri() + "#r=projects%2Fharbour.md")
        page.evaluate("""() => {
          const rows = REM.today_queue.filter(row => row.record === 'projects/harbour.md');
          Object.assign(rows[0], {dir:'theirs', bucket:'theirs', public:true, closed:false});
          Object.assign(rows[1], {dir:'mine', bucket:'mine', public:false, closed:false});
          REM.public_threads_only = true;
          threadEntries.cached = null;
          render();
        }""", isolated_context=False)
        link = page.locator(".project-today-link")
        expect(link).to_have_text("1 open item is in Today")
        link.click()
        expect(page.locator(".bau-dir-n")).to_have_text(["0", "1"])
        expect(page.locator(".waiting-row")).to_have_count(1)
        expect(page.locator(".bau-dir").last).to_have_attribute("aria-selected", "true")
        page.locator(".open-chips .chip.on").click()
        expect(page.locator(".open-chips")).to_have_count(0)
        expect(page.locator(".bau-dir").last).to_have_attribute("aria-selected", "true")
        page.goto(path.as_uri() + "#view=open&dir=theirs&tag=project%3AHarbour")
        expect(page.locator(".open-chips .chip.on")).to_contain_text("Harbour")
        expect(page.locator(".waiting-row")).to_have_count(1)
        page.goto(path.as_uri() + "#view=open&tag=project%3Aprojects%2Fmissing.md")
        expect(page.locator(".bau-dir-n")).to_have_text(["0", "0"])
        expect(page.locator(".waiting-row")).to_have_count(0)
        expect(page.get_by_role("link", name="Clear this filter", exact=True)).to_be_visible()
        expect(page.locator("#main")).not_to_contain_text("missing.md")
        browser.close()

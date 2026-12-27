"""#3589: a row keeps its controls and its height under the pointer, the page is white with depth, and each
page decides what its right half is for. Invented data only.
"""

from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sys

import pytest

from connectonion.rem import reader as rem_reader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures"))
from rem_reader_notebook import build as build_fixture_notebook  # noqa: E402

STYLES = Path(rem_reader.__file__).parent / "reader_ui" / "styles"


def _light_tokens() -> dict:
    sheet = (STYLES / "tokens.css").read_text(encoding="utf-8")
    root = re.search(r":root \{(.*?)\n  \}", sheet, re.S).group(1)
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", root))


def test_openonion_paper_distinguishes_page_from_raised_surfaces():
    tokens = _light_tokens()
    assert tokens["--canvas"] == "#e9ecf0"
    assert tokens["--paper"] == "#ffffff"
    assert tokens["--rail-bg"] == tokens["--raised"] == "#ffffff"


def test_a_white_card_on_a_white_page_is_lifted_by_a_soft_shadow():
    tokens = _light_tokens()
    for name in ("--e1", "--e2"):
        blurs = [int(blur) for blur in re.findall(r"0 \d+px (\d+)px", tokens[name])]
        assert blurs and max(blurs) >= 10, f"{name} has no soft layer: {tokens[name]}"


def test_no_rule_takes_a_control_or_a_line_away_under_the_pointer():
    css = (STYLES / "desk_and_open.css").read_text(encoding="utf-8")
    for rule in re.findall(r"[^{}]*:hover[^{}]*\{[^}]*\}", css):
        selector, body = rule.split("{", 1)
        if ".bau-rest" in selector:
            assert "display: none" not in body, rule.strip()
        if ".bau-snip" in selector:
            assert "display: block" not in body, rule.strip()


def _page(tmp_path, width=1440, height=900):
    from patchright.sync_api import sync_playwright

    root = tmp_path / "rem"
    build_fixture_notebook(root, datetime.now(timezone.utc))
    html = tmp_path / "reader.html"
    html.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    cache = Path.home() / ".cache" / "ms-playwright"
    if cache.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache))
    pw = sync_playwright().start()
    browser = None
    for options in ({"channel": "chrome"}, {}):
        try:
            browser = pw.chromium.launch(headless=True, **options)
            break
        except Exception:  # no such browser on this machine: try the next, then skip
            continue
    if browser is None:
        pw.stop()
        pytest.skip("headless browser unavailable")
    page = browser.new_context(viewport={"width": width, "height": height}, locale="en-US",
                               reduced_motion="reduce").new_page()
    page.route("http*://**/*", lambda route: route.abort())
    return pw, browser, page, html


ROW = """row => {
  const rect = e => e.getBoundingClientRect().toJSON();
  return [row, row.querySelector('.waiting-check'), row.querySelector('summary'), row.nextElementSibling].map(rect);
}"""


def test_hover_and_more_keep_the_waiting_row_in_place(tmp_path):
    pw, browser, page, html = _page(tmp_path)
    try:
        page.goto(html.as_uri() + "#view=open")
        row = page.locator(".quiet-todo .waiting-row").first
        row.wait_for()
        before = row.evaluate(ROW)
        row.hover()
        assert row.locator(".waiting-check").is_visible()
        assert row.locator("summary").is_visible()
        assert not row.locator(".waiting-menu").is_visible()
        assert row.evaluate(ROW) == before
        row.locator("summary").click()
        assert row.get_by_role("button", name="Snooze").is_visible()
        assert row.get_by_role("button", name="Snooze").is_disabled()
        assert row.locator(".waiting-menu").get_by_role("button", name="Delete").is_disabled()
        assert row.get_by_role("link", name="Details").is_visible()
        assert row.evaluate(ROW) == before
    finally:
        browser.close()
        pw.stop()


EDGES = """() => {
  const main = document.querySelector('#main'), stage = document.querySelector('.stage').getBoundingClientRect();
  const list = document.querySelector('#record-list');
  const leftEdge = list?.offsetWidth ? list.getBoundingClientRect().right : stage.left;
  const content = main.querySelector('.quiet-todo, .home-brief');
  const boxes = (content ? [content] : [...main.querySelectorAll(':scope > *, :scope > * > *')]).map(e => e.getBoundingClientRect()).filter(r => r.width > 1);
  const before = main.classList.contains('reading') ? getComputedStyle(main, '::before') : null;
  return { left: Math.min(...boxes.map(r => r.left)) - leftEdge, right: stage.right - Math.max(...boxes.map(r => r.right)),
           stage: getComputedStyle(document.querySelector('.stage')).backgroundColor,
           sheetLeft: before ? parseFloat(before.left) : null };
}"""


def test_each_page_decides_what_its_right_half_is_for(tmp_path):
    pw, browser, page, html = _page(tmp_path)
    try:
        # The full waiting list stays centered on the stage.
        page.goto(html.as_uri() + "#view=open")
        page.locator(".quiet-todo .waiting-row").first.wait_for()
        waiting = page.evaluate(EDGES)
        assert abs(waiting["left"] - waiting["right"]) <= 24, waiting
        assert waiting["stage"] == "rgb(233, 236, 240)", waiting
        assert page.locator(".quiet-todo .waiting-row").first.evaluate(
            "e => getComputedStyle(e).borderTopStyle === 'solid' && parseFloat(getComputedStyle(e).borderTopWidth) >= 1")
        # Home now shares the centered reading width and scrolls its sections in order.
        page.goto(html.as_uri() + "#view=today")
        page.locator(".home-results").wait_for()
        home = page.evaluate(EDGES)
        assert abs(home["left"] - waiting["left"]) <= 1 and abs(home["right"] - waiting["right"]) <= 1
        assert page.locator(".home-brief > section").evaluate_all(
            "nodes => nodes.map(node => node.className)") == [
                "home-meetings", "home-waiting", "home-others", "home-results"]
        page.locator(".home-results").scroll_into_view_if_needed()
        assert page.locator(".home-results").evaluate("e => e.getBoundingClientRect().bottom <= innerHeight + 1")
        # A record page sits in the middle of the stage, not against the rail with a blank band on the right.
        page.goto(html.as_uri() + "#r=people%2Fmara-ostrowski.md")
        page.locator("main.reading .page-nav").wait_for()
        record = page.evaluate(EDGES)
        assert abs(record["left"] - record["right"]) <= 48, record
    finally:
        browser.close()
        pw.stop()

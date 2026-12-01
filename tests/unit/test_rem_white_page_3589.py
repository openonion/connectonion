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


def test_the_page_is_near_white_and_never_warm():
    tokens = _light_tokens()
    for name, floor in (("--canvas", 0xFC), ("--rail-bg", 0xF8), ("--paper", 0xFF), ("--raised", 0xFF)):
        value = tokens[name].split()[0]
        r, g, b = (int(value[i:i + 2], 16) for i in (1, 3, 5))
        assert min(r, g, b) >= floor, f"{name}={value} is a tint, not white"
        assert b >= g >= r, f"{name}={value} is warm"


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
    build_fixture_notebook(root, datetime(2026, 11, 22, tzinfo=timezone.utc))
    html = tmp_path / "reader.html"
    html.write_text(rem_reader.render(root), encoding="utf-8")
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
  const box = el => { const r = el.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.width)]; };
  const shown = el => { const c = getComputedStyle(el); return c.display !== 'none' && c.visibility === 'visible'; };
  const rest = row.querySelector('.bau-rest'), acts = row.querySelector('.bau-hover-acts');
  return { height: row.offsetHeight, rest: box(rest), restShown: shown(rest), acts: box(acts), actsShown: shown(acts),
           next: row.nextElementSibling ? Math.round(row.nextElementSibling.getBoundingClientRect().top) : null };
}"""


def test_hover_adds_to_a_waiting_row_and_moves_nothing(tmp_path):
    pw, browser, page, html = _page(tmp_path)
    try:
        page.goto(html.as_uri() + "#view=open")
        row = page.locator(".bau-open .bau-row.thread").first
        row.wait_for()
        before = row.evaluate(ROW)
        row.hover()
        page.wait_for_timeout(200)
        after = row.evaluate(ROW)
        assert before["restShown"] and after["restShown"], (before, after)
        assert not before["actsShown"] and after["actsShown"], (before, after)
        assert after["height"] == before["height"] and after["next"] == before["next"], (before, after)
        assert after["rest"] == before["rest"] and after["acts"] == before["acts"], (before, after)
    finally:
        browser.close()
        pw.stop()


EDGES = """() => {
  const main = document.querySelector('#main'), stage = document.querySelector('.stage').getBoundingClientRect();
  const boxes = [...main.querySelectorAll(':scope > *, :scope > * > *')].map(e => e.getBoundingClientRect()).filter(r => r.width > 1);
  const before = main.classList.contains('reading') ? getComputedStyle(main, '::before') : null;
  return { left: Math.min(...boxes.map(r => r.left)) - stage.left, right: stage.right - Math.max(...boxes.map(r => r.right)),
           side: getComputedStyle(document.querySelector('.tgrid > .side') || main).position,
           stage: getComputedStyle(document.querySelector('.stage')).backgroundColor,
           band: getComputedStyle(document.querySelector('.bau-group.task-band') || main).boxShadow,
           sheetLeft: before ? parseFloat(before.left) : null };
}"""


def test_each_page_decides_what_its_right_half_is_for(tmp_path):
    pw, browser, page, html = _page(tmp_path)
    try:
        # Waiting for you is as wide as Today, so its rows have room for what hover adds.
        page.goto(html.as_uri() + "#view=open")
        page.locator(".bau-open .bau-row.thread").first.wait_for()
        waiting = page.evaluate(EDGES)
        assert abs(waiting["left"] - waiting["right"]) <= 24, waiting
        assert "rgb(25" in waiting["stage"], waiting  # 253..255 on every channel
        assert waiting["band"].count("rgba") >= 2, waiting
        # Today's side column follows the scroll instead of ending beside a long list.
        page.goto(html.as_uri() + "#")
        page.locator(".tgrid > .side").wait_for()
        assert page.evaluate(EDGES)["side"] == "sticky"
        # A record page sits in the middle of the stage, not against the rail with a blank band on the right.
        page.goto(html.as_uri() + "#r=people%2Fmara-ostrowski.md")
        page.locator("main.reading .page-nav").wait_for()
        record = page.evaluate(EDGES)
        assert abs(record["left"] - record["right"]) <= 48, record
    finally:
        browser.close()
        pw.stop()

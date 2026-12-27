"""At phone width a quiet source's fix button sits under its sentence, and the sentence keeps the row (#3524).

The art director: beside the sentence, 「重新连接 Gmail」 squeezed it to three lines and left 「次。」 alone. Invented
notebook (tests/fixtures/rem_reader_notebook.py), a Gmail sign-in that expired six days into silence."""
from contextlib import contextmanager
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")


@pytest.fixture   # not per module: only a test has a REM cache folder of its own
def page_file(tmp_path_factory):
    from connectonion.rem import reader as rem_reader
    from rem_reader_notebook import build
    root = tmp_path_factory.mktemp("quiet") / "rem"
    build(root, datetime.now(timezone.utc), zh=True)
    state = root / ".state"
    path = state / "subscriptions.json"
    subs = json.loads(path.read_text()) if path.exists() else {}
    subs["gmail"] = {**subs.get("gmail", {}), "kind": "gmail", "enabled": True, "consented": True}
    path.write_text(json.dumps(subs))
    (state / "runs").mkdir(parents=True, exist_ok=True)
    six = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat()
    recent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    (state / "runs" / "run_quiet.json").write_text(json.dumps(
        {"id": "run_quiet", "started_at": six, "phase": "daily-update", "batch": {"items_by_source": {"gmail": 12}}}))
    (state / "runs" / "run_failed.json").write_text(json.dumps(
        {"id": "run_failed", "started_at": recent, "phase": "sync",
         "source_failures": [{"source": "gmail", "error": "Gmail read failed: invalid_grant (token expired)"}]}))
    page = root.parent / "reader.html"
    page.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    return page


@contextmanager
def _reader(page_file, width):
    from patchright.sync_api import sync_playwright
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        try:
            tab = browser.new_page(viewport={"width": width, "height": 900}, is_mobile=width <= 640,
                                   has_touch=width <= 640, locale="zh-CN")
            tab.route("http*://**/*", lambda route: route.abort())
            tab.goto(page_file.as_uri())
            tab.set_default_timeout(4000)
            yield tab
        finally:
            browser.close()


@pytest.mark.parametrize("width", [390, 1440])
def test_expired_gmail_snapshot_opens_only_its_connection(page_file, width):
    with _reader(page_file, width) as tab:
        row = tab.locator("#main .source-quiet-line")
        assert row.count() == 1
        assert "Gmail · 授权已失效" in row.inner_text() and "查看连接详情" in row.inner_text()
        assert "co auth" not in row.inner_text()
        initial = tab.locator("#main").inner_text()
        start_y = tab.evaluate("scrollY")
        requests = []
        tab.on("request", lambda request: requests.append(request.method))
        link = row.get_by_role("link")
        assert link.bounding_box()["height"] >= 44
        link.tap() if width == 390 else link.click()
        service = tab.locator("#connection-gmail")
        service.wait_for()
        assert tab.locator(".connection-service").count() == 1
        assert "授权已失效" in service.inner_text()
        assert "在电脑上重新连接" in service.inner_text()
        assert not service.locator("code").is_visible()
        back = tab.locator("#main a.connection-detail")
        bounds = back.bounding_box()
        assert min(bounds["width"], bounds["height"]) >= 44
        back.tap() if width == 390 else back.click()
        row.wait_for()
        assert row.count() == 1 and "POST" not in requests
        assert tab.locator("#main").inner_text() == initial
        assert abs(tab.evaluate("scrollY") - start_y) <= 1


def _line(page_file, width):
    # The current home shows a reconnect task. Exercise the original night
    # component separately, without using its presence to identify the home.
    with _reader(page_file, width) as tab:
        tab.evaluate("""() => {
          const card = document.createElement("section");
          card.className = "night-card card sparse" + (innerWidth <= 640 ? " phone" : "");
          card.append(staleSources());
          document.getElementById("main").replaceChildren(card);
        }""", isolated_context=False)
        return tab.evaluate("""() => {
          const line = document.querySelector('.night-card .source-quiet-line');
          const text = [...line.children].find(node => node.tagName === 'SPAN' && node.textContent.trim()), button = line.querySelector('.source-quiet-fix');
          const t = text.getBoundingClientRect(), b = button.getBoundingClientRect();
          const lh = parseFloat(getComputedStyle(text).lineHeight);
          return {textBottom: t.bottom, textLeft: t.left, textLines: Math.round(t.height / lh), buttonTop: b.top, buttonLeft: b.left,
                  said: text.textContent};
        }""")


def test_at_phone_width_the_button_is_under_the_sentence_and_the_sentence_wraps_to_two_lines(page_file):
    box = _line(page_file, 390)
    assert "需要你重新登录一次" in box["said"]
    assert box["buttonTop"] >= box["textBottom"] - 1
    assert abs(box["buttonLeft"] - box["textLeft"]) <= 1  # aligned with the sentence, under it
    assert box["textLines"] <= 2


def test_on_desktop_the_button_stays_beside_the_sentence(page_file):
    box = _line(page_file, 1440)
    assert box["buttonTop"] < box["textBottom"]

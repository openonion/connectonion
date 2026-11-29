"""At phone width a quiet source's fix button sits under its sentence, and the sentence keeps the row (#3524).

The art director: beside the sentence, 「重新连接 Gmail」 squeezed it to three lines and left 「次。」 alone. Invented
notebook (tests/fixtures/rem_reader_notebook.py), a Gmail sign-in that expired six days into silence."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")


@pytest.fixture(scope="module")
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


def _line(page_file, width):
    from patchright.sync_api import sync_playwright
    api = sync_playwright().start()
    browser = api.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, is_mobile=width <= 640, has_touch=width <= 640,
                              locale="zh-CN")
    tab = ctx.new_page()
    tab.route("http*://**/*", lambda route: route.abort())
    tab.goto(page_file.as_uri())
    tab.locator("#main .night-card .source-quiet-line").first.wait_for()
    box = tab.evaluate("""() => {
      const line = document.querySelector('.night-card .source-quiet-line');
      const text = [...line.children].find(node => node.tagName === 'SPAN' && node.textContent.trim()), button = line.querySelector('.source-quiet-fix');
      const t = text.getBoundingClientRect(), b = button.getBoundingClientRect();
      const lh = parseFloat(getComputedStyle(text).lineHeight);
      return {textBottom: t.bottom, textLeft: t.left, textLines: Math.round(t.height / lh), buttonTop: b.top, buttonLeft: b.left,
              said: text.textContent};
    }""")
    browser.close()
    api.stop()
    return box


def test_at_phone_width_the_button_is_under_the_sentence_and_the_sentence_wraps_to_two_lines(page_file):
    box = _line(page_file, 390)
    assert "需要你重新登录一次" in box["said"]
    assert box["buttonTop"] >= box["textBottom"] - 1
    assert abs(box["buttonLeft"] - box["textLeft"]) <= 1  # aligned with the sentence, under it
    assert box["textLines"] <= 2


def test_on_desktop_the_button_stays_beside_the_sentence(page_file):
    box = _line(page_file, 1440)
    assert box["buttonTop"] < box["textBottom"]

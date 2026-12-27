"""The top bar keeps the language and privacy controls. Translation progress lives in Settings."""

import os
from pathlib import Path

import pytest

from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook
from connectonion.rem.reader import write_reader

pytestmark = pytest.mark.skipif(
    os.environ.get("CO_REM_BROWSER_TEST") != "1",
    reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome",
)
SHOTS = Path(os.environ["REM_PR_SHOTS"]) if os.environ.get("REM_PR_SHOTS") else None


def _reader(tmp_path, monkeypatch):
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    book = Notebook(root)
    for n in range(12):
        book.write(f"people/p{n}.md", f"# Person {n}\n\n## Who they are\nRuns the venue programme number {n} [1].\n\n## Sources\n- [1] file:/notes/p{n}.md\n")
    return write_reader(root)


def _open(api, path, width):
    browser = api.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(viewport={"width": width, "height": 900 if width > 400 else 844}, is_mobile=width < 400, has_touch=width < 400)
    page.goto(path.as_uri())
    page.evaluate("() => { setInterfaceLanguage('zh'); }", isolated_context=False)
    page.wait_for_timeout(300)
    return browser, page


def _topmost(page, selector):
    return page.evaluate("""sel => { const n = document.querySelector(sel), b = n.getBoundingClientRect(), pts = [];
      for (let i = 0; i < 5; i++) for (let j = 0; j < 5; j++) pts.push([b.left + 16 + (b.width - 32) * i / 4, b.top + 16 + (b.height - 32) * j / 4]);
      return pts.filter(([x, y]) => y < innerHeight && x < innerWidth).every(([x, y]) => n.contains(document.elementFromPoint(x, y))); }""",
                         selector, isolated_context=False)


def test_desktop_translation_count_is_in_settings(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    path = _reader(tmp_path, monkeypatch)
    with sync_playwright() as api:
        browser, page = _open(api, path, 1440)
        bar = page.locator(".top-end")
        text = bar.inner_text()
        assert "还没有中文版" not in text and page.locator(".top-end .lang-act").count() == 0  # the long line and its button moved into the menu
        assert not bar.locator("#lang-progress").is_visible()
        assert page.locator("#privacy-level").inner_text().strip() in ("公开", "遮敏感", "全部")
        page.locator(".rail .settings-open").click()
        assert "12 页还没有中文版" in page.locator("#settings-lang-progress").inner_text()
        browser.close()


def test_phone_top_bar_is_one_display_menu_with_language_and_privacy(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    path = _reader(tmp_path, monkeypatch)
    with sync_playwright() as api:
        browser, page = _open(api, path, 390)
        for hidden in ("#lang-toggle", "#lang-progress", ".privacy-level-host"):
            assert not page.locator(hidden).is_visible(), hidden
        show = page.locator("#display-menu")
        assert show.is_visible() and show.inner_text().strip() == "遮敏感"
        box = show.bounding_box()
        assert box["height"] >= 44 and box["width"] >= 44
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        show.click()
        pop = page.locator(".display-pop")
        pop.wait_for()
        text = pop.inner_text()
        assert "English" in text and "中文" in text and "页还没有中文版" not in text
        assert pop.locator("[data-level] > span").all_inner_texts() == ["全部显示", "遮敏感", "隐藏标注内容", "只看公开"]
        assert _topmost(page, ".display-pop")
        assert page.evaluate("[...document.querySelectorAll('.display-pop *')].every(n => n.scrollWidth <= n.clientWidth + 1 || getComputedStyle(n).overflow === 'visible')")
        if SHOTS:
            page.screenshot(path=str(SHOTS / "topbar-display-390.png"))
        pop.get_by_role("menuitemradio", name="只看公开").click()
        assert page.evaluate("privacyLevel", isolated_context=False) == "public"
        assert page.locator(".display-pop").count() == 0
        browser.close()


@pytest.mark.parametrize("width", [1440, 1000])
def test_language_switch_has_no_translation_badge(tmp_path, monkeypatch, width):
    from patchright.sync_api import sync_playwright
    with sync_playwright() as api:
        browser, page = _open(api, _reader(tmp_path, monkeypatch), width)
        assert page.locator("#lang-progress button").count() == 0
        page.locator("#lang-toggle").click()
        assert page.locator("#lang-progress button").count() == 0
        browser.close()

"""Exercise the daily brief, the two queues and their Chinese actions on the same notebook."""
import os
import re
from pathlib import Path

import pytest

from connectonion.rem.files import Notebook

from . import test_rem_rail_browser as rail
from .test_rem_today_fuse_browser import DRAFT
from .test_rem_rail_browser import FROZEN, _open, _page, browser, pytestmark


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_chinese_home_and_to_do(browser, tmp_path, monkeypatch, width, height):
    notebook = rail._notebook

    def busy_week(tmp_path, full):
        root = notebook(tmp_path, full)
        book = Notebook(root)
        for i in range(6):
            book.write(f"people/reviewer-{i}.md", f"# Reviewer {i}\n\n## Open threads\n"
                       f"- You owe Reviewer {i} the minutes for meeting {i}.\n")
        return root

    monkeypatch.setattr(rail, "_notebook", busy_week)
    monkeypatch.setattr("connectonion.rem.today.notebook_today", lambda root: FROZEN.date())
    page = _page(browser, _open(tmp_path, monkeypatch), width, height, route="#view=today", phone=width == 390)
    page.evaluate("""() => {
      setInterfaceLanguage('zh');
      const day = agToday();
      REM.calendar = {events: Array.from({length: 4}, (_, i) => ({
        id: String(i), title: '会议 ' + i, start: day + 'T0' + i + ':00:00Z',
        end: day + 'T0' + i + ':30:00Z', location: '办公室'
      }))};
      render();
    }""", isolated_context=False)
    page.evaluate(DRAFT, False, isolated_context=False)
    main = page.locator("#main")
    assert main.locator(".home-agenda li").count() == 4
    assert main.locator(".home-week > li").count() == 6
    waiting = main.locator(".home-waiting > .waiting-list > li")
    assert waiting.count() == page.evaluate("threadCounts().mine", isolated_context=False)
    assert waiting.count() > 5
    if width == 1440:
        box = waiting.nth(4).bounding_box()
        assert box["y"] + box["height"] <= height
    assert main.locator(".home-others h2").inner_text() == "等对方回复"
    assert main.locator(".home-results h2").inner_text() == "昨晚 REM 做完的"
    assert not re.search(r"巡检|tokens|Codex|后台|页待翻译", main.inner_text(), re.I)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shots = Path(os.environ["REM_PR_SHOTS"]) if os.environ.get("REM_PR_SHOTS") else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(shots / f"home-{width}x{height}.png"))
    main.locator(".home-waiting .home-link").click()
    tabs = main.get_by_role("tab")
    assert tabs.count() == 2
    assert "等你处理" in tabs.nth(0).inner_text() and "等对方回复" in tabs.nth(1).inner_text()
    for row in main.locator(".quiet-todo .waiting-row").all():
        assert row.locator(".waiting-check, [role=checkbox], input[type=checkbox]").count() == 1
        assert row.locator(".waiting-check").get_attribute("aria-label") == "完成"
        assert row.locator(".waiting-action").all_inner_texts() in ([], ["看草稿"])
    if shots:
        page.screenshot(path=str(shots / f"todo-{width}x{height}.png"))
    row = main.locator(".quiet-todo .waiting-row").filter(has=page.get_by_role("button", name="看草稿")).first
    row.locator(".waiting-more-menu summary").click()
    assert row.get_by_role("button", name="推迟").is_visible()
    row.get_by_role("link", name="详情 →").click()
    assert main.locator(".bau-cta").inner_text() == "看草稿"
    labels = main.locator("button:visible").all_inner_texts()
    assert all(not re.fullmatch(r"[A-Za-z &]+", label.strip()) for label in labels)
    if shots:
        page.screenshot(path=str(shots / f"detail-{width}x{height}.png"))
    main.locator(".bau-cta").click()
    assert page.locator("dialog[open] .writer-body, .mail-review, .qdraft").first.is_visible()
    page.close()

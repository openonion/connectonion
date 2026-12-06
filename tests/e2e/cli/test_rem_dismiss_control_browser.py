"""Shared Close controls in an offline rc42 reader with invented data."""

import os

import pytest

from connectonion.rem.config import prepare
from connectonion.rem.reader import write_reader


pytestmark = pytest.mark.skipif(os.getenv("CO_REM_BROWSER_TEST") != "1", reason="requires installed Chrome")


@pytest.fixture
def page(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright

    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    snapshot = write_reader(root)
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        page = browser.new_page(reduced_motion="reduce")
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(snapshot.as_uri())
        yield page
        browser.close()


@pytest.mark.parametrize("width,theme", [(390, "dark"), (768, "light"), (1440, "dark")])
def test_dismiss_control_size_focus_and_dirty_writer(page, width, theme):
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(color_scheme=theme)
    opener = page.locator("#rem-state")
    opener.click()
    close = page.locator("#settings").get_by_role("button", name="Close", exact=True)
    assert close.locator("svg:visible").count() == 1
    assert close.evaluate("b => b.matches('button.dismiss-control[type=button]')")
    size = 44 if width == 390 else 40
    assert close.bounding_box()["width"] >= size and close.bounding_box()["height"] >= size
    close.press("Escape")
    assert opener.evaluate("b => document.activeElement === b")

    # Moving to the palette's Close button and pressing Enter must never run its selected command.
    page.keyboard.press("Control+k")
    page.get_by_role("combobox").press("Tab")
    close = page.locator("#palette").get_by_role("button", name="Close", exact=True)
    assert close.evaluate("b => document.activeElement === b")
    assert close.evaluate("b => b.matches(':focus-visible') && getComputedStyle(b).outlineStyle === 'solid'")
    close.press("Enter")
    assert not page.locator("#palette[open]").count()
    assert opener.evaluate("b => document.activeElement === b")

    page.evaluate("""() => openWriter({to: "a@example.test", from: "b@example.test",
        body: "Draft", subject: "Test"}, null, () => { throw Error("unexpected send"); })""",
                  isolated_context=False)
    writer = page.locator("dialog.writer[open]")
    writer.get_by_role("textbox").fill("Changed")
    close = writer.get_by_role("button", name="Close", exact=True)
    assert close.is_visible() and close.bounding_box()["width"] >= size
    if width == 390:
        assert writer.get_by_role("button", name="Cancel", exact=True).is_visible()
    page.once("dialog", lambda prompt: prompt.dismiss())
    close.click()
    assert writer.get_by_role("textbox").inner_text() == "Changed"
    page.once("dialog", lambda prompt: prompt.accept())
    close.press("Escape")
    assert not writer.count()
    assert opener.evaluate("b => document.activeElement === b")


def test_more_sheet_and_skin_switch_preserve_their_controls(page):
    page.set_viewport_size({"width": 390, "height": 844})
    more = page.locator(".nav-toggle")
    for key in ("Enter", "Escape"):
        more.click()
        close = page.locator(".rail-dismiss")
        assert close.is_visible() and close.bounding_box()["width"] >= 44
        close.press(key)
        assert more.get_attribute("aria-expanded") == "false"
        assert more.evaluate("b => b === document.activeElement")

    page.evaluate("() => { uiLanguage = 'zh'; openShortcuts(); }", isolated_context=False)
    close = page.locator("#shortcuts").get_by_role("button", name="关闭", exact=True)
    for skin in ("klein", "onion", "classic"):
        page.evaluate("skin => setSkin(skin)", skin, isolated_context=False)
        assert close.inner_text() == "关闭"
        assert not close.locator("svg").is_visible()
    page.evaluate("setSkin('porcelain')", isolated_context=False)
    assert close.inner_text() == "" and close.locator("svg").is_visible()
    close.press("Enter")
    assert not page.locator("#shortcuts[open]").count()

"""The settings guide reflects the running reader, including standalone HTML snapshots."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_knowledge_place_browser import browser, built, open_page  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1", reason="requires Chrome")


def test_settings_opens_the_guide_and_browser_back_returns_to_the_record(browser, built):
    from patchright.sync_api import expect

    record = "#r=orgs%2Ffable.md"
    page = open_page(browser, built + record)
    page.locator(".settings-open").click()
    guide = page.get_by_role("link", name="View design guide")
    assert guide.get_attribute("href") == "#view=skin-guide"
    guide.press("Enter")
    expect(page).to_have_title("Skin design guide · co rem")
    expect(page.locator("#main")).to_be_focused()
    expect(page.locator(".settings-open")).to_have_attribute("aria-current", "location")
    assert not page.locator("#settings").is_visible()
    page.go_back()
    expect(page.locator("#main h1")).to_have_text("Fable Research Cooperative")
    assert not page.errors


def test_skin_choices_stay_in_settings_and_the_address_is_stable(browser, built):
    from patchright.sync_api import expect

    page = open_page(browser, built + "#view=skin-guide", width=390)
    main = page.locator("#main")
    settings = page.locator("#settings")
    for skin in ("Klein", "Onion", "Classic", "Porcelain"):
        main.locator(".guide-settings").click()
        selected = settings.locator(".skin-switch").get_by_role("radio", name=skin)
        settings.locator('.skin-switch [aria-checked="true"]').press("ArrowRight")
        expect(selected).to_be_focused()
        expect(selected).to_be_checked()
        settings.locator(".settings-close").press("Enter")
        expect(main).to_contain_text(skin)
        expect(main.locator(".guide-settings")).to_be_focused()
        assert not main.get_by_role("radio", name=skin, exact=True).count()
        assert page.url.endswith("#view=skin-guide")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.reload()
    expect(main).to_contain_text("Porcelain")
    assert not page.errors


def test_ai_handoff_uses_the_active_css_and_remains_available_offline(browser, built):
    from patchright.sync_api import expect

    page = open_page(browser, built + "#view=skin-guide")
    page.emulate_media(color_scheme="dark")
    guide = page.locator(".skin-guide")
    expect(guide.locator(".guide-mode")).to_have_text("Dark")
    # Exercise the browser API with an in-memory clipboard, then simulate permission denial.
    page.evaluate("""Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
      writeText: async text => { window.copiedSkin = text; } } })""", isolated_context=False)
    guide.locator(".skin-guide-copy").click()
    captured = page.evaluate("window.copiedSkin", isolated_context=False)
    assert "porcelain" in captured and "--control-size" in captured
    assert "styles/tokens.css" in captured and "Fable Research Cooperative" not in captured
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--canvas').trim()") in captured

    page.evaluate("""() => { navigator.clipboard.writeText = async () => { throw new Error('Permission denied'); }; }""",
                  isolated_context=False)
    guide.locator(".skin-guide-copy").click()
    text = guide.locator(".skin-guide-text")
    expect(text).to_be_visible()
    assert text.input_value() == captured
    assert text.evaluate("el => el.selectionStart === 0 && el.selectionEnd === el.value.length")

    guide.locator(".guide-settings").click()
    page.locator(".skin-switch").get_by_role("radio", name="Klein").click()
    page.locator(".settings-close").click()
    if text.is_visible():
        assert "klein" in text.input_value() and "Skin ID | `porcelain`" not in text.input_value()
    page.emulate_media(color_scheme="light")
    expect(guide.locator(".guide-mode")).to_have_text("Light")
    expect(guide.locator(".guide-skin")).to_have_text("Klein")
    page.emulate_media(reduced_motion="reduce")
    expect(guide.locator('[data-guide-token="--t-state"]')).to_have_text("0ms")
    assert not page.errors


def test_component_examples_support_keyboard_and_do_not_change_settings(browser, built):
    from patchright.sync_api import expect

    page = open_page(browser, built + "#view=skin-guide")
    guide = page.locator(".skin-guide")
    directory = guide.get_by_role("tab", name="Directory")
    directory.press("ArrowRight")
    expect(guide.get_by_role("tab", name="Reading")).to_be_focused()
    expect(guide.get_by_role("tabpanel")).to_contain_text("A visit to the city archive")
    guide.get_by_role("tab", name="Reading").press("Home")
    expect(directory).to_be_focused()

    search = guide.get_by_role("searchbox")
    search.fill("there is no such record")
    expect(guide.get_by_text("No matching records.")).to_be_visible()
    guide.get_by_role("button", name="Clear", exact=True).click()
    expect(search).to_be_focused()
    guide.get_by_role("button", name="With a preview", exact=True).click()
    expect(guide.get_by_role("status").filter(has_text="1 record")).to_be_visible()
    preview = guide.get_by_role("button", name="Preview", exact=True)
    preview.press("Enter")
    expect(guide.get_by_role("dialog")).to_be_visible()
    expect(guide.get_by_role("button", name="Close preview")).to_be_focused()
    page.keyboard.press("Escape")
    expect(preview).to_be_focused()
    assert page.url.endswith("#view=skin-guide")
    assert not page.errors


def test_palette_routes_skin_changes_to_settings(browser, built):
    from patchright.sync_api import expect

    page = open_page(browser, built)
    page.keyboard.press("Control+k")
    search = page.get_by_role("combobox", name="Search or run a command")
    search.fill("skin")
    expect(page.get_by_role("option")).to_have_count(1)
    expect(page.get_by_role("option")).to_contain_text("Choose a skin")
    search.press("Enter")
    current = page.locator("#settings .skin-switch").get_by_role("radio", checked=True)
    expect(current).to_be_focused()
    expect(current).to_have_text("Porcelain")
    assert not page.errors

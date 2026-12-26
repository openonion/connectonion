"""The settings guide reflects the running reader, including standalone HTML snapshots."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_knowledge_place_browser import browser, built, open_page  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1", reason="requires Chrome")


@pytest.mark.parametrize("width", [1440, 390])
def test_settings_opens_the_guide_and_browser_back_returns_to_the_record(browser, built, width):
    from patchright.sync_api import expect

    record = "#r=orgs%2Ffable.md"
    page = open_page(browser, built + record, width=width)
    if width == 390:
        page.locator(".nav-toggle").click()
    page.locator(".settings-open").click()
    page.locator(".settings-advanced > summary").click()
    guide = page.get_by_role("link", name="Porcelain design guide")
    assert guide.get_attribute("href") == "#view=skin-guide"
    guide.press("Enter")
    expect(page).to_have_title("Skin design guide · co rem")
    expect(page.get_by_role("heading", name="Porcelain design guide")).to_be_focused()
    expect(page.locator(".settings-open")).to_have_attribute("aria-current", "location")
    assert not page.locator("#settings").is_visible()
    back = page.get_by_role("button", name="Back to Settings")
    back.press("Enter")
    expect(guide).to_be_focused()
    guide.press("Enter")
    expect(page.get_by_role("heading", name="Porcelain design guide")).to_be_focused()
    page.go_back()
    expect(page.locator("#main h1")).to_have_text("Fable Research Cooperative")
    assert not page.errors


def test_skin_choices_preview_the_active_palette_and_stay_in_settings(browser, built):
    from patchright.sync_api import expect

    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, reduced_motion="reduce", locale="en-US")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("http*://**/*", lambda route: route.abort())
    page.goto(built + "#view=skin-guide")
    main = page.locator("#main")
    settings = page.locator("#settings")
    back = main.get_by_role("button", name="Back to Settings")
    switch = settings.get_by_role("radiogroup", name="Skin")
    for system_mode, preference in (("dark", "Auto"), ("dark", "Light"), ("light", "Dark")):
        page.emulate_media(color_scheme=system_mode)
        back.tap()
        settings.get_by_role("radiogroup", name="Theme").get_by_role("radio", name=preference).tap()
        switch.get_by_role("radio", name="Porcelain").press("ArrowDown")
        expect(switch.get_by_role("radio", name="Onion")).to_be_focused()
        expect(switch.get_by_role("radio", name="Onion")).to_be_checked()
        onion = page.evaluate("""() => {
          const css = getComputedStyle(document.documentElement);
          return ["--red", "--viridian"].map(k => css.getPropertyValue(k).trim());
        }""")
        assert onion[0] != onion[1]
        switch.get_by_role("radio", name="Onion").press("ArrowUp")
        expect(switch.get_by_role("radio", name="Porcelain")).to_be_checked()
        boxes = [radio.bounding_box() for radio in switch.get_by_role("radio").all()]
        a, b, c, d = boxes
        assert a["y"] == b["y"] < c["y"] == d["y"]
        assert a["x"] == c["x"] < b["x"] == d["x"]
        assert all(box["height"] >= 44 and box["x"] + box["width"] <= 390 for box in boxes)
        previews = switch.locator(".settings-skin-swatch").evaluate_all("""nodes => Object.fromEntries(nodes.map(s => {
          const card = getComputedStyle(s, '::before');
          return [s.dataset.skin, [getComputedStyle(s).backgroundColor, card.backgroundColor, card.borderInlineStartColor]];
        }))""")
        assert len({colors[2] for colors in previews.values()}) == 4
        porcelain = page.evaluate("""() => Object.fromEntries(skinGuideSpec().groups.flatMap(
          group => group.tokens.map(token => [token.name, token.value])))""", isolated_context=False)
        for skin in ("Klein", "Onion", "Classic", "Porcelain"):
            switch.get_by_role("radio", checked=True).press("ArrowRight")
            selected = switch.get_by_role("radio", name=skin, exact=True)
            expect(selected).to_be_checked()
            expect(selected).to_be_focused()
            expect(switch.get_by_text("Selected", exact=True)).to_have_count(1)
            expect(selected.get_by_text("Selected", exact=True)).to_be_visible()
            expect(settings.get_by_role("link", name=f"{skin} design guide")).to_be_visible()
            swatch = switch.locator('[data-skin="porcelain"]')
            assert swatch.evaluate("""(s, baseline) => {
              const style = getComputedStyle(s);
              return Object.keys(baseline).filter(key => style.getPropertyValue(key).trim() !== baseline[key]);
            }""", porcelain) == []
            settings.locator(".settings-close").press("Enter")
            expect(main.get_by_role("heading", name=f"{skin} design guide")).to_be_visible()
            expect(back).to_be_focused()
            palette = main.locator(".guide-palette")
            colors = [palette.locator(f'div:has([data-guide-token="{token}"]) .guide-swatch').evaluate(
                "s => getComputedStyle(s).backgroundColor") for token in ("--canvas", "--paper", "--viridian")]
            assert colors == previews[skin.lower()]
            assert main.get_by_role("radio").count() == 0
            assert page.url.endswith("#view=skin-guide")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if skin != "Porcelain":
                back.tap()
    back.tap()
    switch.get_by_role("radio", name="Classic").tap()
    settings.locator(".settings-skin-guide").tap()
    page.reload()
    expect(main.get_by_role("heading", name="Classic design guide")).to_be_visible()
    assert not errors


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
    expect(text).to_be_visible()
    assert "klein" in text.input_value() and "Skin ID | `porcelain`" not in text.input_value()
    page.emulate_media(color_scheme="light")
    expect(guide.locator(".guide-mode")).to_have_text("Light")
    expect(guide.get_by_role("heading", name="Klein design guide")).to_be_visible()
    page.emulate_media(reduced_motion="reduce")
    expect(guide.locator('[data-guide-token="--t-state"]')).to_have_text("0ms")
    for skin in ("Klein", "Onion", "Classic", "Porcelain"):
        guide.locator(".guide-settings").click()
        page.locator(".skin-switch").get_by_role("radio", name=skin).click()
        page.keyboard.press("Escape")
        markdown = text.input_value()
        assert f"| Skin ID | `{skin.lower()}` |" in markdown
        for token in ("--measure-wide", "--page-gutter", "--control-size"):
            value = page.evaluate("token => getComputedStyle(document.documentElement).getPropertyValue(token).trim()", token)
            assert any(line.startswith(f"| `{token}` |") and line.endswith(f"| `{value}` |")
                       for line in markdown.splitlines())
        for role in ("#main[data-layout]", ".control-choice", ".control-field", ".reader-sheet", "dismissControl()", "aria-current"):
            assert role in markdown.partition("## Shared reader components")[2]
        guide.get_by_role("button", name="Select spec text").click()
        expect(text).to_be_focused()
        assert text.evaluate("el => el.selectionStart === 0 && el.selectionEnd === el.value.length")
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
    page.set_viewport_size({"width": 320, "height": 730})
    guide.locator(".guide-patterns summary").press("Enter")
    counts = guide.locator(".guide-activity li b")
    assert counts.count() == 7
    assert counts.evaluate_all("els => new Set(els.map(el => el.offsetTop)).size") == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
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
    expect(current).to_have_accessible_name("Porcelain")
    assert not page.errors

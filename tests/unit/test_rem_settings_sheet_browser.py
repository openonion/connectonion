"""Every control in the Settings sheet is clicked, checked and screenshotted (owner, 2026-11-29).

The sheet is the one surface a person uses to change the reader itself, and it was only ever read as
markup: rows present, labels correct. That cannot catch a theme button that does nothing, a skin that
does not reach `<html>`, a language switch that leaves its own labels behind, or a dialog that will not
close with Escape.

Snapshot mode (`local=True`) is deliberate. Theme, skin, language and motion are the page's own
state, so they are real without a host; the rows only a live page has (Translate pages, Ignored
senders) are absent, and this test does not pretend to cover them. A Models section, when the branch
carries one, is checked for its five levels and its read-only sentence — never clicked, because a
snapshot must not write.
"""

import re

import pytest

from connectonion.rem import reader as rem_reader
from connectonion.rem.config import prepare

playwright_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def page_file(tmp_path):
    root = tmp_path / "rem"
    root.mkdir()
    prepare(root)
    path = tmp_path / "reader.html"
    path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    return path


def _open(browser, path, width=1440):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.goto(path.as_uri())
    page.click("#rem-state" if width <= 640 else ".settings-open")
    page.wait_for_selector("#settings[open]")
    page.wait_for_function("() => getComputedStyle(document.querySelector('#settings')).opacity === '1'")
    return page, errors


def test_every_settings_row_is_there_and_the_sheet_is_readable(page_file, tmp_path):
    with playwright_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as error:  # no browser on this machine: the markup tests still hold
            pytest.skip(f"headless browser unavailable: {error}")
        page, errors = _open(browser, page_file)
        try:
            labels = [text.strip() for text in page.eval_on_selector_all("#foot .set-row .set-k", "els => els.map(e => e.textContent)")]
            assert labels[:3] == ["Connections", "Interface language", "Theme"], labels
            assert page.locator("#foot .connection-summary .set-k").count() == 1
            assert page.locator("#foot .connection-summary").get_attribute("href") == "#view=connections"
            # The sheet is not a see-through overlay when it settles.
            colour = page.evaluate("() => getComputedStyle(document.querySelector('#foot .set-k')).color")
            # openonion/design tokens.css defines --oo-ink for the default light skin.
            assert colour == "rgb(15, 20, 17)", colour
            assert page.locator("#settings").evaluate("el => getComputedStyle(el).opacity") == "1"
            page.screenshot(path=str(tmp_path / "settings-en-light.png"))
            assert not errors, errors
        finally:
            browser.close()


def test_theme_buttons_change_the_document_and_report_themselves(page_file, tmp_path):
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page, errors = _open(browser, page_file)
        try:
            for mode in ("Dark", "Light", "Auto"):
                page.click(f"#foot .theme-switch .theme-btn:has-text('{mode}')")
                # Auto is the default and lives as the absence of data-theme.
                state = page.evaluate("() => [(document.documentElement.dataset.theme || 'auto'), "
                                      "document.querySelector('#foot .theme-switch:not(.skin-switch) [aria-checked=true]').textContent]")
                assert state == [mode.lower(), mode], (mode, state)
                page.screenshot(path=str(tmp_path / f"theme-{mode.lower()}.png"))
            assert not errors, errors
        finally:
            browser.close()


def test_every_skin_reaches_the_document(page_file, tmp_path):
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page, _ = _open(browser, page_file)
        try:
            # The selected skin's button also says "Selected", so a button is known by its accessible name.
            page.click(".settings-advanced > summary")
            names = page.eval_on_selector_all("#foot .skin-switch .theme-btn", "els => els.map(e => e.getAttribute('aria-label'))")
            assert len(names) >= 4, names
            for name in names:
                page.click(f"#foot .skin-switch .theme-btn[aria-label='{name}']")
                # Porcelain is the default and lives as the absence of data-skin, not as its value.
                applied = page.evaluate("() => document.documentElement.dataset.skin || 'porcelain'")
                assert applied == name.lower(), (name, applied)
                page.screenshot(path=str(tmp_path / f"skin-{applied}.png"))
        finally:
            browser.close()


def test_interface_language_switches_the_sheets_own_labels(page_file, tmp_path):
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page, _ = _open(browser, page_file)
        try:
            page.click("#foot .language-switch button[lang='zh']")
            page.wait_for_function("() => document.querySelector('#foot .set-row .set-k').textContent.trim() === '连接'")
            labels = [text.strip() for text in page.eval_on_selector_all("#foot .set-row .set-k", "els => els.map(e => e.textContent)")]
            assert labels[:3] == ["连接", "界面语言", "主题"], labels
            page.screenshot(path=str(tmp_path / "settings-zh.png"))
        finally:
            browser.close()


def test_reduce_motion_is_a_switch_and_escape_closes_the_sheet(page_file):
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page, _ = _open(browser, page_file)
        try:
            assert page.evaluate("() => document.documentElement.classList.contains('calm')") is False
            page.click(".settings-advanced > summary")
            page.click("#calm-toggle")
            assert page.evaluate("() => [document.documentElement.classList.contains('calm'), "
                                 "document.getElementById('calm-toggle').getAttribute('aria-checked')]") == [True, "true"]
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.getElementById('settings').open")
        finally:
            browser.close()


def test_a_models_section_lists_five_levels_and_stays_read_only(page_file):
    """When the branch carries Models, a snapshot shows it and says where to change it."""
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page, _ = _open(browser, page_file)
        try:
            assert not page.locator(".settings-models").is_visible()
            page.click(".settings-advanced > summary")
            body = page.inner_text("#foot")
            # The section only exists on a branch that carries it; its five levels and their pickers are
            # covered in detail by test_rem_models_sheet.py, this only checks the sheet renders it read-only.
            if "Models" not in body and "模型" not in body:
                pytest.skip("this snapshot carries no Models section")
            levels = re.findall(r"^level \d$", body, re.M)
            assert len(levels) == 4, body
            assert "Investigation" in body
            assert "Change it in the app" in body
            # Nothing in a snapshot writes: no selector and no switch inside the section.
            assert page.eval_on_selector_all("#foot select, #foot .set-model-row button", "els => els.length") == 0
        finally:
            browser.close()


@pytest.mark.parametrize("width", [320, 390])
@pytest.mark.parametrize("language, label", [("en", "Connections"), ("zh", "连接")])
def test_phone_settings_opens_connections_in_the_selected_language(page_file, width, language, label):
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page, errors = _open(browser, page_file, width)
            page.locator(f"#foot .language-switch button[lang='{language}']").click()
            link = page.locator("#foot .connection-summary")
            playwright_api.expect(link.locator(".set-k")).to_have_text(label)
            assert link.evaluate("el => el.scrollWidth <= el.clientWidth")
            link.click()
            playwright_api.expect(page.locator("#settings")).to_be_hidden()
            playwright_api.expect(page.get_by_role("heading", level=1, name=label, exact=True)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors
        finally:
            browser.close()

"""Shared controls on real reader pages, with the synthetic Knowledge notebook."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_knowledge_place_browser import browser, built  # noqa: E402,F401
from test_rem_keys_browser import _with_keys  # noqa: E402
from test_rem_today_fuse_browser import today  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1", reason="requires Chrome")


@pytest.mark.parametrize(("width", "touch", "size"), [(1440, False, 40), (768, False, 40), (390, False, 44), (1440, True, 44)])
def test_project_view_links_and_settings_choices_share_the_control_size(browser, built, width, touch, size):
    page = browser.new_page(viewport={"width": width, "height": 900}, has_touch=touch, reduced_motion="reduce")
    page.route("http*://**/*", lambda route: route.abort())
    page.goto(built + "#c=projects")
    board = page.locator(".pd-views .control-tab[aria-current=page]")
    assert board.bounding_box()["height"] >= size
    assert board.evaluate("b => getComputedStyle(b).minHeight") == f"{size}px"
    assert board.evaluate("b => getComputedStyle(b).borderBottomColor === getComputedStyle(b).color")
    board.evaluate("b => b.setAttribute('aria-current', 'false')")
    inactive = page.locator(".pd-views [aria-current=false]")
    assert inactive.evaluate("b => getComputedStyle(b).borderBottomColor === 'rgba(0, 0, 0, 0)'")
    inactive.evaluate("b => b.setAttribute('aria-current', 'page')")

    page.evaluate("document.getElementById('settings').showModal()", isolated_context=False)
    skin = page.locator(".skin-switch .control-choice[aria-checked=true]")
    assert skin.bounding_box()["height"] >= size
    assert skin.evaluate("b => getComputedStyle(b).backgroundColor !== 'rgba(0, 0, 0, 0)'")
    for name in ("klein", "onion", "classic", "porcelain"):
        page.evaluate("name => setSkin(name)", name, isolated_context=False)
        assert skin.bounding_box()["height"] >= size
        assert skin.evaluate("b => getComputedStyle(b).minHeight") == f"{size}px"
        assert board.evaluate("b => getComputedStyle(b).minHeight") == f"{size}px"
    page.close()


@pytest.mark.parametrize(("width", "theme", "language"), [(390, "dark", "zh"), (1440, "light", "en")])
def test_key_form_keeps_its_labels_focus_and_save_feedback(today, width, theme, language):
    page, _, answers = today
    _with_keys(page, width)
    page.emulate_media(color_scheme=theme)
    page.evaluate("lang => setInterfaceLanguage(lang)", language, isolated_context=False)
    page.locator(".key-adder > summary").click()
    form = page.locator(".key-add")
    for skin in ("porcelain", "klein", "onion", "classic"):
        page.evaluate("skin => setSkin(skin)", skin, isolated_context=False)
        for field in form.locator("input").all():
            assert field.evaluate("input => input.labels[0].innerText.trim() === input.getAttribute('aria-label')")
            assert field.bounding_box()["height"] >= (44 if width == 390 else 40)
    password = form.locator("input[type=password]")
    password.fill("synthetic value")
    password.press("Tab")
    purpose = form.locator("input[name=Purpose]")
    assert purpose.evaluate("input => input.matches(':focus-visible') && getComputedStyle(input).outlineWidth === '2px'")

    answers["/rem/keys/add"] = [(400, {"error": "Fixture refused"}), (200, {})]
    save = form.locator("button[type=submit]")
    save.click()
    page.get_by_role("alert").filter(has_text="Fixture refused").wait_for()
    assert password.input_value() == "synthetic value"
    save.click()
    page.wait_for_function("document.querySelector('.key-add input[type=password]').value === ''")
    assert page.locator(".key-status[role=status]").inner_text()

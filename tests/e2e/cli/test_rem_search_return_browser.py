"""Check Memory from the ordinary tab, including live typing and Back."""
import os

import pytest

pytestmark = pytest.mark.skipif(os.getenv("CO_REM_BROWSER_TEST") != "1", reason="Requires installed Chrome")


@pytest.fixture
def notebook(tmp_path):
    from connectonion.rem import reader
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook

    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/mara.md", "# Mara Finch\n\n## Notes\nMara edits the orchard plan.\n")
    Notebook(root).write("projects/fruit.md", "# Orchard\n\n## Notes\nMara checks fruit samples. [1]\n\n## Sources\n- [1] wechat:000000000001\n")
    page = root.parent / "index.html"
    page.write_text(reader.render(root, local=True))
    return page.as_uri()


@pytest.mark.parametrize("width", [390, 1280])
def test_search_then_return(notebook, width):
    from patchright.sync_api import sync_playwright

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": width, "height": 844}, has_touch=width < 500)
        page.set_default_timeout(4000)
        page.goto(notebook)
        page.locator('a[href="#view=memory"]:visible').first.click()
        field = page.locator("#q:visible, .hub-find:visible")
        field.fill("Mara")
        result = page.locator('#main a[href*="people%2F"]').filter(has_text="Mara").first
        result.wait_for()
        snippet = page.locator('.search-group[data-kind="projects"] .hit')
        assert "Mara checks fruit" in snippet.inner_text()
        assert "wechat:" not in snippet.inner_text()
        assert field.evaluate("e => document.activeElement === e")
        result.click()
        page.locator("#main.reading").wait_for()
        page.locator("a[data-list-back]:visible").first.click()
        result.wait_for()
        assert field.input_value() == "Mara"
        clear = page.locator("#q-clear")
        box = clear.bounding_box()
        assert min(box["width"], box["height"]) >= 44
        clear.click()
        page.locator("#main .hub").wait_for()
        assert field.input_value() == ""
        field.fill("Mar")
        page.keyboard.press("Enter")
        result.wait_for()
        browser.close()


def test_composition_and_navigation_take_precedence(notebook):
    from patchright.sync_api import sync_playwright

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(4000)
        page.goto(notebook)
        page.locator('a[href="#view=memory"]:visible').first.click()
        field = page.locator("#q")
        field.focus()
        field.evaluate("""e => {
          e.value = 'ma';
          e.dispatchEvent(new InputEvent('input', {bubbles:true, isComposing:true}));
          e.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', isComposing:true}));
        }""")
        page.wait_for_timeout(200)
        assert page.url.endswith("#view=memory")
        field.fill("Mara")
        page.locator('a[href="#view=open"]:visible').first.click()
        page.wait_for_timeout(250)
        assert page.url.endswith("#view=open")
        assert not field.is_visible()
        browser.close()


def test_explicit_shortcut_from_work(notebook):
    from patchright.sync_api import sync_playwright

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(4000)
        page.goto(notebook)
        page.locator("#main").wait_for()
        field = page.locator("#q")
        assert not field.is_visible()
        page.keyboard.press("/")
        field.wait_for()
        page.keyboard.type("jk?")
        assert field.input_value() == "jk?"
        assert not page.locator("#shortcuts").count()
        browser.close()


@pytest.mark.parametrize("width", [375, 960])
@pytest.mark.parametrize("leave", ["back", "clear", "escape", "double"])
def test_search_from_person_preserves_the_directory(notebook, width, leave):
    from patchright.sync_api import sync_playwright

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": width, "height": 812}, has_touch=width < 500)
        page.set_default_timeout(3000)
        page.goto(notebook + "#c=people")
        page.locator('#main a[href*="people%2F"]').filter(has_text="Mara").first.click()
        page.locator("#main.reading").wait_for()
        person = page.url
        if width < 500:
            page.locator("#phone-search .tab-search").tap()
        else:
            page.keyboard.press("/")
        field = page.locator("#q")
        field.fill("Mar")
        page.wait_for_url(notebook + "#q=Mar")
        field.fill("Mara")
        field.press("Enter")
        page.wait_for_url(notebook + "#q=Mara")
        if leave == "back":
            page.go_back()
        elif leave == "double":
            page.locator("#q-clear").evaluate("b => { b.click(); b.click(); }")
        elif leave == "clear":
            page.locator("#q-clear").click()
        else:
            field.press("Escape")
        page.wait_for_url(person)
        page.locator("#main.reading").wait_for()
        assert field.input_value() == ""
        if leave == "double":
            page.go_forward()
            page.wait_for_url(notebook + "#q=Mara")
            assert field.input_value() == "Mara"
            page.go_back()
            page.wait_for_url(person)
        page.go_back()
        page.wait_for_url(notebook + "#c=people")
        browser.close()


def test_clear_bookmarked_search_stays_in_reader(notebook):
    from patchright.sync_api import sync_playwright

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.goto(notebook + "#q=Mara")
        page.locator("#q-clear").click()
        page.wait_for_url(notebook + "#view=memory")
        page.locator("#main .hub").wait_for()
        browser.close()

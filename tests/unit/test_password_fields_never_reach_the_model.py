"""What is typed in a password field stays in the page.

`co browser` describes a page to the model as a list of its elements. These
tests put a made-up password into a real page and check everything that is made
from that list: the prompt, `~/.co/debug/elements.json`, the error messages and
the printed log. The scroll prompt and the focus check are held to the same.
"""

import asyncio
import json
from pathlib import Path

import pytest

from connectonion.useful_tools.browser_tools import (
    _async_browser,
    _async_element_finder,
    _async_scroll,
    browser,
    element_finder,
    scroll,
)

driver = pytest.importorskip("patchright.sync_api")
async_driver = pytest.importorskip("patchright.async_api")

SECRET = "hunter2-made-up"
FIELD = '<input id="{id}" type="password" placeholder="Password">'
FORM = f'<input id="email" type="email" value="a@example.com">{FIELD.format(id="field")}<button>Sign in</button>'
FILL = "value => { document.getElementById('field').value = value; }"
# React writes a controlled input's value into its `value` attribute as well.
FILL_LIKE_REACT = "value => { document.getElementById('field').setAttribute('value', value); }"
SHOW = "() => { document.getElementById('field').type = 'text'; }"


@pytest.fixture()
def page():
    with driver.sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch(channel="chrome")
        except Exception as error:
            pytest.skip(f"Chrome unavailable: {error}")
        yield chromium.new_page()
        chromium.close()


def _extract(page):
    return element_finder.extract_elements(page)


def _show_form(page, value=SECRET, form=FORM):
    page.set_content(form)
    page.evaluate(FILL, value)


def _field(elements, element_id="field"):
    return next(element for element in elements if element.element_id == element_id)


def _assert_kept_in_the_page(monkeypatch, capsys, elements):
    """The password is in no prompt, debug file, error message or log line."""
    everything = list(range(len(elements)))
    prompts = []

    def answer(**match):
        def fake_llm_do(prompt, **_kwargs):
            prompts.append(prompt)
            return element_finder.ElementMatch(confidence=1, reasoning="made up", **match)

        monkeypatch.setattr(element_finder, "llm_do", fake_llm_do)

    field = _field(elements)
    answer(index=field.index)
    assert element_finder.find_element(None, "the password field", elements) is field

    errors = []
    for match in (
        {"index": -1, "alternatives": everything},
        {"index": 0, "ambiguous": True, "alternatives": everything},
    ):
        answer(**match)
        with pytest.raises(element_finder.ElementNotFoundError) as error:
            element_finder.find_element(None, "the password field", elements)
        errors.append(str(error.value))

    debug_file = (Path.home() / ".co" / "debug" / "elements.json").read_text(encoding="utf-8")
    assert "(filled)" in prompts[0] and "(filled)" in debug_file
    assert all("(filled)" in error for error in errors)
    for text in (*prompts, *errors, debug_file, capsys.readouterr().out):
        assert SECRET not in text


def _scroll_prompts(monkeypatch):
    prompts = []

    def fake_llm_do(prompt, **_kwargs):
        prompts.append(prompt)
        return scroll.ScrollStrategy(method="window", selector="", javascript="0", explanation="made up")

    monkeypatch.setattr(scroll, "llm_do", fake_llm_do)
    return prompts


def test_a_filled_password_field_is_found_but_its_value_stays(page, monkeypatch, capsys):
    _show_form(page)

    _assert_kept_in_the_page(monkeypatch, capsys, _extract(page))


def test_an_empty_password_field_still_shows_its_placeholder(page):
    _show_form(page, value="")

    field = _field(_extract(page))

    assert field.text == "Password"
    assert field.input_type == "password"


def test_it_stays_hidden_after_show_password(page, monkeypatch, capsys):
    _show_form(page)
    _extract(page)  # the agent looked for the "show password" button
    page.evaluate(SHOW)

    elements = _extract(page)

    assert _field(elements).input_type == "text"
    _assert_kept_in_the_page(monkeypatch, capsys, elements)


@pytest.mark.parametrize("hint", ['name="user[password]"', 'autocomplete="current-password"'])
def test_it_is_hidden_when_it_was_already_shown_before_the_first_lookup(page, monkeypatch, capsys, hint):
    _show_form(page, form=f'<input id="email"><input id="field" type="text" {hint}>')

    _assert_kept_in_the_page(monkeypatch, capsys, _extract(page))


def test_it_stays_hidden_inside_a_frame_and_a_shadow_root(page):
    page.set_content(
        f"<iframe id=\"login\" srcdoc='{FIELD.format(id='framed')}'></iframe><div id=\"host\"></div>"
    )
    page.evaluate(
        """([field, value]) => {
            const root = document.getElementById('host').attachShadow({mode: 'open'});
            root.innerHTML = field;
            root.querySelector('input').value = value;
            document.getElementById('login').contentDocument.getElementById('framed').value = value;
        }""",
        [FIELD.format(id="shadowed"), SECRET],
    )

    elements = _extract(page)

    assert _field(elements, "framed").text == "(filled)"
    assert _field(elements, "framed").frame == "login"
    assert _field(elements, "shadowed").text == "(filled)"
    assert SECRET not in element_finder.format_elements_for_llm(elements)


def test_other_fields_and_buttons_read_as_before(page):
    page.set_content(
        '<input id="email" type="email" value="a@example.com">'
        '<input id="forgot" type="submit" name="forgot_password" value="Forgot password?">'
        '<button id="show">Show password</button>'
    )

    texts = {element.element_id: element.text for element in _extract(page)}

    assert texts == {
        "email": "a@example.com",
        "forgot": "Forgot password?",
        "show": "Show password",
    }


@pytest.mark.parametrize("module", [browser, _async_browser])
def test_the_focus_check_keeps_it_too_after_show_password(page, module):
    _show_form(page)
    _extract(page)
    page.evaluate(SHOW)
    page.evaluate("() => document.getElementById('field').focus()")

    focused = page.evaluate(module._FOCUSED_ELEMENT_SCRIPT, 160)

    assert focused["id"] == "field"
    assert focused["sensitive"] is True
    assert SECRET not in json.dumps(focused)


def test_the_scroll_prompt_leaves_it_out_of_the_html(page, monkeypatch):
    prompts = _scroll_prompts(monkeypatch)
    page.set_content(FORM)
    page.evaluate(FILL_LIKE_REACT, SECRET)

    scroll._ai_scroll(page, 0, "the form")

    assert 'id="field"' in prompts[0]
    assert SECRET not in prompts[0]


def test_the_async_browser_keeps_it_too(monkeypatch, capsys):
    prompts = _scroll_prompts(monkeypatch)

    async def look_and_scroll():
        async with async_driver.async_playwright() as pw:
            try:
                chromium = await pw.chromium.launch(channel="chrome")
            except Exception as error:
                pytest.skip(f"Chrome unavailable: {error}")
            page = await chromium.new_page()
            await page.set_content(FORM)
            await page.evaluate(FILL_LIKE_REACT, SECRET)
            elements = await _async_element_finder.extract_elements(page)
            await _async_scroll._ai_scroll(page, 0, "the form")
            await chromium.close()
            return elements

    elements = asyncio.run(look_and_scroll())

    assert 'id="field"' in prompts[0]
    assert SECRET not in prompts[0]
    _assert_kept_in_the_page(monkeypatch, capsys, elements)

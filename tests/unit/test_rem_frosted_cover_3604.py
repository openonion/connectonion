"""At 遮敏感 a sensitive passage is frosted glass, not a pink bar, and its words are out of the page (#3604).

The owner on the pink bar: "看起来好丑啊。你应该像 Telegram 或者那些一样，搞一个模糊效果". A blur over the real words
would leak them: a selection copies them, the browser's find lands on them, a screen reader reads them, a screenshot
can be sharpened. So what is blurred is a stand-in of the same length and shape, and the passage's own words leave
the document until the cover is cleared. Everything here is invented.
"""
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures"))

ROOT = Path(__file__).resolve().parents[2] / "connectonion" / "rem" / "reader_ui"
PERSON = "people/ottoline-farrow-3604aa01.md"
SECRET = "the hallowmere settlement of 48,250 is unpaid"
SOURCES = "\n## Sources\n- [1] gmail:fixture:9 — 2026-09-01\n"


def _css() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted((ROOT / "styles").glob("*.css")))


def test_the_cover_rule_paints_frost_and_no_longer_a_red_bar():
    rules = [rule for rule in re.findall(r"[^{}]+\{[^{}]*\}", _css()) if ".curtain:not(.lifted)" in rule.split("{")[0]]
    assert rules, "the cover rules are gone"
    painted = " ".join(rules)
    assert "--tint-red" not in painted and "var(--red)" not in painted, "a covered passage is still drawn in red"
    assert "var(--frost)" in painted and "blur(" in painted, "a covered passage is not frosted"
    # The stand-in is drawn, never the transparent real words of the old bar.
    assert "color: transparent" not in painted
    # No shimmer: nothing on the cover moves, so reduced motion has nothing to stop.
    assert "animation" not in painted


def _notebook(root):
    from rem_reader_notebook import build

    from connectonion.rem.files import Notebook
    now = datetime.now(timezone.utc)
    build(root, now)
    Notebook(root).write(PERSON, "# Ottoline Farrow\n\n## Facts\n- Email: ottoline@farrow.test [1]\n\n## Notes\n"
                         f"- Ottoline wrote that {SECRET} [sensitive], and asked for a call. [1]\n" + SOURCES)
    return root


@pytest.fixture
def page(tmp_path, monkeypatch):
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        pytest.skip(f"playwright unavailable: {exc}")
    from connectonion.rem import reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    path = tmp_path / "owner.html"
    path.write_text(reader.render(_notebook(tmp_path / "rem"), live=False, local=True), encoding="utf-8")
    with sync_playwright() as pw:
        browser = None
        for options in ({}, {"channel": "chrome"}):
            try:
                browser = pw.chromium.launch(headless=True, **options)
                break
            except Exception:
                continue
        if browser is None:
            pytest.skip("headless browser unavailable")
        tab = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.goto(path.as_uri())
        tab.wait_for_selector("#main")
        tab.wait_for_function("typeof setPrivacy === 'function' && !!REM")
        tab.evaluate("() => setPrivacy('cover', { save: false })")
        tab.evaluate("hash => { location.hash = hash; render(); }", "r=" + PERSON.replace("/", "%2F"))
        tab.wait_for_timeout(300)
        tab.evaluate("() => document.querySelectorAll('#main details').forEach(d => { d.open = true; })")
        yield tab
        browser.close()
        assert not errors, errors


COVER = "#main .curtain:not(.lifted)"
# What is drawn: the document without its data script (the owner's own reader carries his notebook as data, by design).
DRAWN = "[...document.body.children].filter(n => n.tagName !== 'SCRIPT').map(n => n.outerHTML).join('')"
PROBE = """() => {
  const cover = [...document.querySelectorAll('#main .curtain:not(.lifted)')].find(c => !c.classList.contains('curtain-more'));
  if (!cover) return null;
  const style = getComputedStyle(cover), frost = cover.querySelector(':scope > .frost'), box = cover.getBoundingClientRect();
  const selection = getSelection(); selection.removeAllRanges(); selection.selectAllChildren(document.querySelector('#main'));
  const selected = selection.toString(); selection.removeAllRanges();
  const attrs = [...document.querySelectorAll('#main *')].flatMap(n => [...n.attributes].map(a => a.value)).join('\\n');
  return { html: [...document.body.children].filter(n => n.tagName !== 'SCRIPT').map(n => n.outerHTML).join(''), text: document.querySelector('#main').textContent, inner: document.querySelector('#main').innerText,
    selected, attrs, role: cover.getAttribute('role'), name: cover.getAttribute('aria-label'), tab: cover.tabIndex,
    frost: !!frost, frostHidden: frost?.getAttribute('aria-hidden'), frostText: frost?.textContent || '',
    blur: frost ? getComputedStyle(frost).filter : '', outline: style.outlineStyle, background: style.backgroundColor,
    select: style.userSelect || style.webkitUserSelect, width: box.width, height: box.height, rows: cover.getClientRects().length,
    animated: [cover, frost].filter(Boolean).some(n => getComputedStyle(n).animationName !== 'none') };
}"""


def test_the_covered_words_are_not_in_the_page_and_a_stand_in_of_the_same_length_is_blurred(page):
    seen = page.evaluate(PROBE)
    assert seen, "nothing is covered on the page"
    for where in ("html", "text", "inner", "selected", "attrs"):
        assert "hallowmere" not in seen[where] and "48,250" not in seen[where], f"the covered words are in the page's {where}"
    assert seen["frost"] and "blur(" in seen["blur"], seen["blur"]
    assert "33" not in SECRET and "," in seen["frostText"] and " " in seen["frostText"]
    # A selection across the row carries neither the words nor the stand-in.
    assert seen["frostText"] not in seen["selected"] and seen["select"] == "none"
    assert not seen["animated"]


def test_a_screen_reader_hears_that_it_is_covered_and_the_stand_in_is_not_read(page):
    seen = page.evaluate(PROBE)
    assert seen["role"] == "button" and seen["tab"] == 0
    assert "Sensitive" in seen["name"] or "敏感" in seen["name"]
    assert seen["frostHidden"] == "true"
    snapshot = page.accessibility.snapshot(interesting_only=False) if hasattr(page, "accessibility") else None
    if snapshot:
        names = []
        stack = [snapshot]
        while stack:
            node = stack.pop()
            names.append(str(node.get("name", "")))
            stack.extend(node.get("children", []))
        said = "\n".join(names)
        assert "hallowmere" not in said and seen["frostText"] not in said


def test_clearing_keeps_the_row_where_it_was_and_it_can_be_covered_again(page):
    before = page.evaluate(PROBE)
    row = "() => { const li = [...document.querySelectorAll('#main li')].find(li => li.querySelector('.curtain, .lifted')); const b = li.getBoundingClientRect(); return { top: b.top, height: b.height }; }"
    was = page.evaluate(row)
    page.locator(COVER).first.focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(120)
    assert page.locator(COVER).count() == 0
    assert "hallowmere" in page.evaluate("document.querySelector('#main').innerText")
    assert page.locator("#main .frost").count() == 0
    # The same length and the same shape: spaces and punctuation where they were, so the line breaks where it did.
    shown = page.evaluate("() => { const c = document.querySelector('#main .lifted').cloneNode(true); c.querySelector('.frost-again')?.remove(); return c.textContent; }")
    assert SECRET in shown and len(before["frostText"]) == len(shown), (before["frostText"], shown)
    assert [i for i, ch in enumerate(before["frostText"]) if not ch.isalnum()] == [i for i, ch in enumerate(shown) if not ch.isalnum()]
    assert before["frostText"] != shown
    now = page.evaluate(row)
    # The stand-in is the passage's length in letters about as wide, so clearing it leaves the row where it was and
    # at most re-wraps its last line (the stand-in is not the words, so it cannot be their width to the pixel).
    assert now["top"] == was["top"] and abs(now["height"] - was["height"]) <= 28, (was, now)
    again = page.locator("#main .frost-again")
    assert again.count() == 1 and (again.get_attribute("aria-label") or "").strip()
    again.click()
    page.wait_for_timeout(120)
    after = page.evaluate(PROBE)
    assert after and "hallowmere" not in after["html"], "covering again left the words in the page"
    assert after["frostText"] == before["frostText"], "the stand-in changes each time it is drawn"
    assert page.locator("#main .frost-again").count() == 0


def test_choosing_show_all_brings_the_words_back_and_print_stays_covered(page):
    page.emulate_media(media="print")
    seen = page.evaluate(PROBE)
    assert seen and "hallowmere" not in seen["inner"] and seen["frost"]
    page.emulate_media(media="screen")
    page.evaluate("() => setPrivacy('all', { save: false })")
    page.wait_for_timeout(200)
    assert page.locator("#main .curtain").count() == 0 and page.locator("#main .frost").count() == 0
    assert "hallowmere" in page.evaluate("document.querySelector('#main').innerText")
    page.evaluate("() => setPrivacy('cover', { save: false })")
    page.wait_for_timeout(200)
    assert "hallowmere" not in page.evaluate(DRAWN)


def test_a_redraw_into_a_covered_passage_is_covered_again(page):
    # Anything that writes words back into a covered passage (a translation arriving, a row refreshed in place)
    # must not leave them in the clear under a node that still says it is covered.
    page.evaluate("() => { const c = document.querySelector('#main .curtain:not(.lifted)'); c.textContent = 'the brackenridge figure'; }")
    page.wait_for_timeout(150)
    assert "brackenridge" not in page.evaluate(DRAWN)
    assert page.locator("#main .curtain:not(.lifted) > .frost").count() >= 1

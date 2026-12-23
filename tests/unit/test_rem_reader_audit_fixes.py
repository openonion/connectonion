"""Three things the reader audit of 2026-12-01 found still open on main. Invented data only.

- #3519: at phone width a Today row showed two characters of the ask, because the room kept clear for the hover
  verbs (252px) was only given back on a touch screen, not on a narrow one.
- #3536: a row the owner uncovered was covered again on every draw, so he tapped the same obligation each morning.
- #2249: under a page title the lead card's bare "5 days" read as time left; it is how long the ask has waited.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures"))

pytestmark = pytest.mark.timeout(180)   # three pages in a real browser

PERSON = "people/odalys-brennick-audit01.md"
SOURCES = "\n## Sources\n- [1] gmail:fixture:9 — 2026-09-01\n"
ITEM = ("- **Tarnwick deposit** — the user has not sent the vellacourt deposit [sensitive] "
        "or the quenby address [sensitive]; with the user since {day} [1].\n")


@pytest.fixture
def reader_file(tmp_path, monkeypatch):
    from rem_reader_notebook import build

    from connectonion.rem import reader
    from connectonion.rem.files import Notebook
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    now = datetime.now(timezone.utc)
    root = build(tmp_path / "rem", now)
    Notebook(root).write(PERSON, "# Odalys Brennick\n\n## Facts\n- Email: odalys@tarnwick.test [1]\n\n## Open threads\n"
                         + ITEM.format(day=(now - timedelta(days=5)).date().isoformat()) + SOURCES)
    # The owner's own page is where the lead card under the title is still drawn.
    owner = root / "people" / "avery-lin.md"
    words = owner.read_text(encoding="utf-8")
    assert "## Open threads" not in words
    head, mark, tail = words.partition("\n## Sources")
    owner.write_text(head + "\n## Open threads\n- **Case study** — the user owes Tarnwick a case study; with the user since "
                     + (now - timedelta(days=5)).date().isoformat() + " [1].\n" + mark + tail, encoding="utf-8")
    path = tmp_path / "owner.html"
    path.write_text(reader.render(root, live=False, local=True), encoding="utf-8")
    return path


@pytest.fixture
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        pytest.skip(f"playwright unavailable: {exc}")
    with sync_playwright() as pw:
        found = None
        for options in ({}, {"channel": "chrome"}):
            try:
                found = pw.chromium.launch(headless=True, **options)
                break
            except Exception:
                continue
        if found is None:
            pytest.skip("headless browser unavailable")
        yield found
        found.close()


def _open(browser, path, fragment="", width=1280, height=800):
    tab = browser.new_page(viewport={"width": width, "height": height})
    tab.goto(path.as_uri())
    tab.wait_for_selector("#main")
    tab.wait_for_function("typeof setPrivacy === 'function' && !!REM")
    _go(tab, fragment)
    return tab


def _go(tab, fragment, level=None):
    tab.evaluate("([fragment, level]) => { if (level) setPrivacy(level, { save: false }); location.hash = fragment; render(); }", [fragment, level])
    tab.wait_for_timeout(300)


def test_a_narrow_todo_row_reads_its_ask_on_two_lines_with_no_room_held_for_hover(browser, reader_file):
    tab = _open(browser, reader_file, width=390, height=844)
    tab.wait_for_selector(".todo-title")
    tab.wait_for_selector(".waiting-list .waiting-row .waiting-subject")
    ask = tab.evaluate("""() => { const node = document.querySelector('.waiting-list .waiting-row .waiting-subject'), style = getComputedStyle(node);
      return { pad: style.paddingRight, clamp: style.webkitLineClamp, space: style.whiteSpace,
               room: node.clientWidth - parseFloat(style.paddingRight), over: document.documentElement.scrollWidth - innerWidth }; }""")
    assert ask["pad"] == "0px" and ask["room"] >= 280, ask      # it was 252px of padding in a 324px line
    assert ask["clamp"] == "2" and ask["space"] == "normal", ask
    assert ask["over"] <= 0, ask
    # No verbs sit over the words on a narrow screen that has a pointer: the row's reserved place is given back.
    for row in tab.locator(".waiting-list .waiting-row").all():
        text = row.locator(".waiting-subject").bounding_box()
        for button in row.locator(".waiting-check,.waiting-action").all():
            assert button.bounding_box()["y"] + button.bounding_box()["height"] <= text["y"] + 1
    assert tab.locator("#tabbar a").count() == 3
    tab.locator("#tabbar a[href='#view=memory']").click()
    tab.locator(".hub-link[href='#c=people']").click()
    tab.locator('#main a[href^="#r="]').first.click()
    tab.wait_for_selector(".person-head")
    assert not tab.locator("#record-list").is_visible()
    tab.set_viewport_size({"width": 1440, "height": 900})
    tab.wait_for_selector("#record-list a[aria-current=page]")
    assert tab.locator("#record-list").bounding_box()["x"] < tab.locator("#main").bounding_box()["x"]


def test_a_row_the_owner_uncovered_stays_uncovered_until_he_covers_everything_again(browser, reader_file):
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    fragment = "view=open"   # Waiting for you, where his own obligations are listed

    def page():
        tab = context.new_page()
        tab.goto(reader_file.as_uri())
        tab.wait_for_function("typeof setPrivacy === 'function' && !!REM")
        _go(tab, fragment, "cover")
        return tab

    covered = "document.querySelectorAll('#main .curtain:not(.lifted)').length"
    first = page()
    assert first.evaluate(covered) >= 1
    first.locator("#main .curtain:not(.lifted)").first.click()
    assert first.evaluate(covered) == 0
    stored = first.evaluate("localStorage.getItem('co-rem-lifted')")
    assert "vellacourt" not in stored and "Tarnwick" not in stored, stored   # a hash of the row, never its words
    first.close()
    again = page()
    assert again.evaluate(covered) == 0, "the row he uncovered was covered again on the next open"
    assert again.evaluate("typeof forgetLifts") == "function"
    again.evaluate("forgetLifts(); setPrivacy('cover', { save: false })")
    again.wait_for_timeout(200)
    assert again.evaluate(covered) >= 1, "choosing Cover sensitive did not cover the row again"
    again.close()
    assert page().evaluate(covered) >= 1
    context.close()


def test_the_lead_card_under_a_page_title_says_the_age_is_time_waited(browser, reader_file):
    tab = _open(browser, reader_file, width=390, height=844)
    tab.evaluate("setInterfaceLanguage('en')")
    # An ordinary person page no longer has this card; the owner's own page still does.
    _go(tab, "r=" + tab.evaluate("REM.owner").replace("/", "%2F"))
    ages = [tab.locator(".leadrow .lead-open .age").first.inner_text()] if tab.locator(".leadrow .lead-open .age").count() else []
    assert ages, "the owner page has no lead card"
    # Every age that is not today, a moment to come or a deadline alone says it is time waited.
    waited = [age for age in ages if any(ch.isdigit() for ch in age.split("·")[0]) and "today" not in age.lower() and ":" not in age]
    assert waited and all(age.lower().startswith("waiting") for age in waited), ages


@pytest.mark.parametrize("width", [320, 390, 1280])
@pytest.mark.parametrize("fallback", [False, True])
def test_mail_review_shows_wrapped_recipients_after_edit_and_resize(browser, reader_file, width, fallback):
    tab = _open(browser, reader_file, width=width, height=844)
    if fallback:
        tab.evaluate("""() => {
          CSS.supports = () => false;
          document.head.appendChild(Object.assign(document.createElement("style"),
            {textContent: ".mail-address {field-sizing:fixed!important}"}));
        }""")
    tab.evaluate("""() => {
      setInterfaceLanguage("en");
      const form = mailReview({id:"sample",version:1,revision:"sample",status:"prepared",
        from:"owner@example.org", to:"a.long.recipient.name@research.example.org",
        cc:"first.recipient@example.org, second.recipient@example.org, third.recipient@example.org",
        subject:"Confirm the orchard visit", body:"Can we meet on Tuesday?"});
      document.querySelector("#main").replaceChildren(form);
    }""")
    cc = tab.locator('.mail-review textarea[aria-label="Cc"]')
    cc.wait_for()
    tab.evaluate("document.fonts.ready")

    def assert_visible():
        tab.wait_for_function("""() => [...document.querySelectorAll('.mail-review textarea')]
          .slice(0,3).every(f => f.scrollHeight <= f.clientHeight + 1 && f.scrollWidth <= f.clientWidth + 1)""",
                              timeout=2000)

    assert_visible()
    cc.fill(", ".join(f"invited.guest.{i}@research.example.org" for i in range(6)))
    tab.set_viewport_size({"width": 320, "height": 420})
    assert_visible()
    assert not tab.locator("#tabbar").is_visible()
    before = cc.bounding_box()["height"]
    cc.fill("guest@example.org")
    tab.wait_for_function("h => document.querySelector('.mail-review textarea[aria-label=Cc]').offsetHeight < h",
                          arg=before, timeout=2000)
    assert_visible()
    assert cc.input_value() == "guest@example.org"
    body = tab.locator(".mail-review textarea").last
    body.focus()
    assert not tab.locator("#tabbar").is_visible()
    body.blur()
    assert tab.locator("#tabbar").is_visible()
    tab.close()

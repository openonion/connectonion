"""The rail fills its height (#3091), in a real browser (opt in).

The owner: "Why isn't the left rail filled? You put a lot of things into More", and agent sessions are raw
data, so they go last. The rail is ONE ordered list; it shows as many places as its height holds and only the
overflow sits under More, which is gone when everything fits. The phone keeps its five tabs and its More sheet
lists every place in the same order with the same groups.

The notebook is the invented one in tests/fixtures/rem_reader_notebook.py, with a page added to every category
that only shows once it holds one.
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

FROZEN = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
# #3152: the calendar is part of Today and has no place of its own.
ORDER = ["#", "#view=open", "#c=people", "#c=orgs", "#c=projects",  # what he acts on, then who and what
         "#c=knowledge", "#c=decisions", "#c=principles", "#c=opportunities", "#c=works",  # what the notebook knows
         "#c=keys", "#c=skills",  # the machinery: looked up, not lived in
         "#view=changes", "#c=sessions"]  # raw material last, Agent sessions the last place of all (#3091, #3604)
GROUP_STARTS = ["#c=people", "#c=knowledge", "#c=keys", "#view=changes"]
# name, matches, days since the last one, what it does
SKILLS = [("lark-im", 23, 2, "Send and read Lark messages."), ("lark-doc", 3, 30, "Read and edit Lark documents."),
          ("lark-base", 0, 0, "Work with Lark Base tables."), ("co-browser", 40, 5, "Drive one persistent browser."),
          ("co-mail", 5, 3, "Read and send mail."), ("co-env", 1, 100, "See and set keys in the env file.")]


def _notebook(tmp_path, full=True):
    from rem_reader_notebook import _skill, build
    from connectonion.rem.files import Notebook
    root = build(tmp_path / "rem", FROZEN)
    if not full:
        return root
    notebook, day = Notebook(root), lambda n: (FROZEN - timedelta(days=n)).date().isoformat()
    for name, count, last, what in SKILLS:
        notebook.write(f"skills/catalog/{name}.md", _skill(name, count, day(last), what, day(20)))
    for category in ("principles", "works", "opportunities", "sessions"):
        if not any((root / category).glob("*.md")):
            notebook.write(f"{category}/invented.md", f"# An invented {category} page\n\nOne line, so the place holds a page.\n")
    return root


def _open(tmp_path, monkeypatch, full=True):
    from connectonion.rem import reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    snapshot = rem_reader.snapshot

    def fixed_snapshot(root, local=False, today=False):
        return {**snapshot(root, local, today=today), "as_of": FROZEN.isoformat()}

    monkeypatch.setattr(rem_reader, "snapshot", fixed_snapshot)
    path = tmp_path / "reader.html"
    path.write_text(rem_reader.render(_notebook(tmp_path, full), local=True), encoding="utf-8")
    return path.as_uri()


@pytest.fixture
def browser():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as api:
        chrome = api.chromium.launch(channel="chrome", headless=True)
        yield chrome
        chrome.close()


def _page(browser, uri, width, height, route="", phone=False):
    page = browser.new_page(viewport={"width": width, "height": height}, locale="en-US", is_mobile=phone, has_touch=phone)
    page.goto(uri + route)
    page.locator("#nav > a").first.wait_for(state="attached")
    return page


RAIL = """() => {
  const seen = n => n.getClientRects().length > 0, box = n => n.getBoundingClientRect();
  const cells = [...document.querySelectorAll('#nav > a.nav')].filter(seen), more = document.querySelector('.nav.more');
  const rail = document.querySelector('.rail'), settings = box(document.querySelector('.settings-open'));
  const column = [...cells, ...(seen(more) ? [more] : [])];
  return {places: cells.map(a => a.getAttribute('href')), more: seen(more),
    menu: [...document.querySelectorAll('#rail-more a')].map(a => a.getAttribute('href')),
    groups: cells.filter(a => a.classList.contains('group')).map(a => a.getAttribute('href')),
    inside: column.every(n => box(n).top >= 0 && box(n).bottom <= settings.top && Math.round(box(n).height) === 52 && box(n).width === 56),
    apart: column.every((n, i) => !i || box(column[i - 1]).bottom <= box(n).top),
    scrolls: rail.scrollHeight > rail.clientHeight, sideways: document.documentElement.scrollWidth > innerWidth,
    current: [...document.querySelectorAll('.rail [aria-current="page"]:not([hidden])')].map(a => a.getAttribute('href'))};
}"""


def test_a_tall_rail_shows_every_place_in_order_and_has_no_more(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 1200)
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and not rail["more"] and rail["menu"] == []
    assert rail["groups"] == GROUP_STARTS  # act | who and what | what the notebook concluded | machinery | raw material
    assert rail["inside"] and rail["apart"] and not rail["scrolls"] and not rail["sideways"]
    assert rail["current"] == ["#"]  # the active place is marked and named
    words = page.locator("#nav > a.nav .w").all_inner_texts()
    assert words == ["Today", "Waiting", "People", "Orgs", "Projects", "Knowledge", "Decisions", "Principles",
                     "Opps", "Works", "Keys", "Skills", "Changes", "Sessions"]
    fits = page.locator("#nav > a.nav").evaluate_all("""cells => cells.every(cell => {
      const w = cell.querySelector('.w').getBoundingClientRect(), c = cell.getBoundingClientRect(); return w.left >= c.left && w.right <= c.right; })""")
    assert fits  # no word is wider than its cell
    assert page.locator('#nav a[href="#c=sessions"]').get_attribute("aria-label") == "Sessions · Agent sessions"


def test_the_keyboard_walks_the_rail_in_the_order_you_see(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    walked = []
    for _ in range(30):
        page.keyboard.press("Tab")
        stop = page.evaluate("""() => { const a = document.activeElement; if (!a.closest('.rail')) return null;
          return a.matches('.nav.more') ? 'more' : a.matches('.settings-open') ? 'settings' : a.matches('.nav.you') ? 'you' : a.getAttribute('href'); }""")
        if stop and stop not in walked:
            walked.append(stop)
    rail = page.evaluate(RAIL)
    assert [stop for stop in walked if stop in ORDER] == ORDER == rail["places"]  # every place is a tab stop, in order
    assert walked[-2:] == ["settings", "you"] and "more" not in walked  # More is not there to stop at


SCROLL = """() => {
  const nav = document.getElementById('nav'), box = n => n.getBoundingClientRect(), settings = box(document.querySelector('.settings-open'));
  const last = nav.querySelector('a[href="#c=sessions"]'), you = document.querySelector('.nav.you');
  return {scrolls: nav.scrollHeight > nav.clientHeight + 1, top: nav.scrollTop, navBottom: box(nav).bottom, settingsTop: settings.top,
    settingsInside: settings.top >= 0 && settings.bottom <= innerHeight, youInside: !you || box(you).bottom <= innerHeight,
    lastSeen: box(last).top >= box(nav).top - 1 && box(last).bottom <= box(nav).bottom + 1, page: document.documentElement.scrollHeight > innerHeight + 900};
}"""


@pytest.mark.parametrize("height", [900, 600])
def test_a_window_too_low_for_every_place_scrolls_the_rail_and_hides_none(browser, tmp_path, monkeypatch, height):
    """#3604 (owner, 2026-12-01): on a computer every category is in the rail; nothing sits behind More, and the rail
    scrolls when the window is short. Settings and you stay pinned under it."""
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, height)
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and not rail["more"] and rail["menu"] == []  # all fourteen are cells of the rail
    assert rail["apart"] and not rail["sideways"]
    at = page.evaluate(SCROLL)
    assert at["scrolls"] and at["navBottom"] <= at["settingsTop"] and at["settingsInside"] and at["youInside"]
    assert not at["lastSeen"]  # the last place is below the fold of the list, and one wheel away
    page.locator("#nav").hover()
    page.mouse.wheel(0, 2000)
    page.wait_for_function("document.getElementById('nav').scrollTop > 0")
    at = page.evaluate(SCROLL)
    assert at["lastSeen"] and at["settingsInside"]  # Settings did not move
    page.locator('#nav a[href="#c=sessions"]').click()
    page.wait_for_function("document.querySelector('.rail [aria-current=\"page\"]')?.getAttribute('href') === '#c=sessions'")
    assert page.evaluate(SCROLL)["lastSeen"]  # the redrawn rail keeps the place he is on in view


def test_the_place_he_is_on_is_in_view_when_the_page_opens_on_it(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1280, 600, "#c=sessions")
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and rail["current"] == ["#c=sessions"] and not rail["more"]
    assert page.evaluate(SCROLL)["lastSeen"]
    page.set_viewport_size({"width": 1280, "height": 1200})
    page.wait_for_function("document.getElementById('nav').scrollHeight <= document.getElementById('nav').clientHeight + 1")
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and rail["inside"] and not rail["scrolls"]  # with room, nothing scrolls


def test_the_phone_more_sheet_lists_every_place_in_the_rails_order(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 390, 844, phone=True)
    assert [text.split()[-1] for text in page.locator("#tabbar .tab").all_inner_texts()] == ["Today", "Waiting", "People", "Search", "More"]
    page.locator(".nav-toggle").click()
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and not rail["more"] and rail["groups"] == GROUP_STARTS
    names = page.locator("#nav > a.nav").evaluate_all("cells => cells.map(a => getComputedStyle(a, '::after').content.replace(/\"/g, ''))")
    assert names == ["Today", "Waiting on you", "People", "Organisations", "Projects", "Knowledge", "Decisions", "Principles",
                     "Opportunities", "Works", "Keys", "Skills", "Memory changes", "Agent sessions"]
    lines = page.locator("#nav > a.nav.group").evaluate_all("""cells => cells.map(a => { const s = getComputedStyle(a, '::before');
      return parseFloat(s.borderTopWidth) > 0 && parseFloat(s.width) > 200; })""")
    assert lines == [True] * 4  # the same four hairlines, the sheet's width
    assert page.locator(".settings-open").is_visible()
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")


def test_a_category_with_no_page_yet_is_not_a_place(browser, tmp_path, monkeypatch):
    """One rule (docs/cli/rem.md): the first eight and Memory changes always show; the later categories once they hold a page."""
    page = _page(browser, _open(tmp_path, monkeypatch, full=False), 1440, 1200)
    rail = page.evaluate(RAIL)
    assert "#c=principles" not in rail["places"] + rail["menu"] and "#c=works" not in rail["places"] + rail["menu"]
    assert rail["places"] == [place for place in ORDER if place in rail["places"]] and not rail["more"]
    assert {"#c=knowledge", "#c=skills", "#c=decisions", "#view=changes"} <= set(rail["places"]) and "#c=agenda" not in rail["places"]


def test_the_active_place_stays_marked_when_more_is_closed(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 390, 844, "#c=decisions", phone=True)
    more = page.locator("#tabbar .nav-toggle")
    assert more.get_attribute("aria-current") == "location"
    assert more.get_attribute("aria-expanded") == "false"
    assert more.evaluate("n => getComputedStyle(n, '::before').borderTopWidth") == "2px"
    more.click()
    assert page.locator('#nav a[aria-current="page"]').get_attribute("href") == "#c=decisions"
    page.locator('#nav a[href="#c=people"]').click()
    page.wait_for_selector('#tabbar a[href="#c=people"][aria-current="page"]')
    assert more.get_attribute("aria-current") in (None, "false")

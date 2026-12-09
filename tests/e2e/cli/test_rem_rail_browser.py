"""The rail is three places (#3669, owner 2026-12-07), in a real browser (opt in).

The owner: "我们只需要有三个部分就够了". Home is Today and what waits on you, and the logo opens it; Bots holds
the agents, the machines and the agent sessions; Memory holds everything the notebook knows, with search and the
graph on top. A place shows once it has something; Memory always shows. Every old address still opens its page,
and the rail marks the place it now lives in. Keys are configuration and sit in Settings.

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
ORDER = ["#", "#view=bots", "#view=memory"]
# Every old address, and the place that now holds it.
OLD = {"#": "#", "#view=open": "#", "#c=agenda": "#",
       "#c=people": "#view=memory", "#c=orgs": "#view=memory", "#c=projects": "#view=memory",
       "#c=knowledge": "#view=memory", "#view=graph": "#view=memory", "#c=decisions": "#view=memory",
       "#c=principles": "#view=memory", "#c=opportunities": "#view=memory", "#c=works": "#view=memory",
       "#c=skills": "#view=memory", "#view=changes": "#view=memory", "#view=activity": "#view=memory",
       "#c=sessions": "#view=bots", "#c=keys": None}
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
  const cells = [...document.querySelectorAll('#nav > a.nav')].filter(seen);
  const settings = box(document.querySelector('.settings-open'));
  return {places: cells.map(a => a.getAttribute('href')), words: cells.map(a => a.querySelector('.w').textContent),
    inside: cells.every(n => box(n).top >= 0 && box(n).bottom <= settings.top),
    sideways: document.documentElement.scrollWidth > innerWidth,
    brand: document.querySelector('.rail .brand').getAttribute('href'),
    current: [...document.querySelectorAll('.rail [aria-current="page"]:not([hidden])')].map(a => a.getAttribute('href'))};
}"""


def test_the_rail_is_home_bots_and_memory_with_settings_and_you_at_the_foot(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and rail["words"] == ["Home", "Bots", "Memory"]
    assert rail["inside"] and not rail["sideways"] and rail["brand"] == "#" and rail["current"] == ["#"]
    assert page.locator(".rail .settings-open").is_visible() and page.locator(".rail .nav.you").count() == 1
    assert page.locator('#nav a[href="#"] .n.waiting').count() == 1  # what waits on you is counted on Home


def test_the_keyboard_walks_the_rail_in_the_order_you_see(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    stops = [".skip", ".rail .brand", *(f'#nav > a[href="{href}"]' for href in ORDER), ".rail .settings-open", ".rail .nav.you"]
    for selector in stops:
        page.keyboard.press("Tab")
        assert page.locator(selector).evaluate("node => node.matches(':focus-visible')"), selector


@pytest.mark.parametrize("old", sorted(OLD))
def test_every_old_address_still_opens_and_lights_the_place_that_holds_it(browser, tmp_path, monkeypatch, old):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900, old)
    page.wait_for_function("document.getElementById('main').innerText.trim().length > 0 && !/Loading/.test(document.getElementById('main').innerText)")
    assert page.evaluate(RAIL)["current"] == ([OLD[old]] if OLD[old] else [])


def test_memory_lists_what_the_notebook_holds_with_counts_and_each_opens_its_place(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900, "#view=memory")
    hub = page.locator("#main .hub")
    hub.wait_for()
    assert hub.locator("input[type=search]").count() == 1 and hub.locator('a[href="#view=graph"]').count() == 1
    links = hub.locator(".hub-section a").evaluate_all("as => as.map(a => [a.getAttribute('href'), a.querySelector('.hub-n')?.textContent || ''])")
    hrefs = [href for href, _ in links]
    assert hrefs[:3] == ["#c=people", "#c=orgs", "#c=projects"] and hrefs[-1] == "#view=changes"
    assert hrefs.index("#c=projects") < hrefs.index("#c=knowledge") < hrefs.index("#c=decisions") < hrefs.index("#c=works") < hrefs.index("#c=skills")
    assert "#c=keys" not in hrefs and "#c=sessions" not in hrefs
    assert all(n.isdigit() for href, n in links if href != "#view=changes") and dict(links)["#c=people"] != "0"
    hub.locator('a[href="#c=orgs"]').click()
    page.wait_for_function("location.hash === '#c=orgs'")
    assert page.evaluate(RAIL)["current"] == ["#view=memory"]
    page.goto(page.url.split("#")[0] + "#view=memory")
    page.locator("#main .hub input[type=search]").fill("Mara")
    page.keyboard.press("Enter")
    page.wait_for_function("location.hash.startsWith('#q=')")


def test_bots_lists_agents_machines_and_sessions(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900, "#view=bots")
    page.locator("#main .hub").wait_for()
    hrefs = page.locator("#main .hub-section a").evaluate_all("as => as.map(a => a.getAttribute('href'))")
    assert hrefs == ["#c=sessions"]  # the fixture has sessions and no agent or machine yet
    assert page.evaluate(RAIL)["current"] == ["#view=bots"]


def test_keys_are_in_settings(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    page.locator(".rail .settings-open").click()
    link = page.locator('#settings a[href="#c=keys"]')
    link.wait_for()
    link.click()
    page.wait_for_function("location.hash === '#c=keys'")
    assert not page.locator("#settings").evaluate("d => d.open")


def test_a_place_shows_once_it_has_something_and_memory_always(browser, tmp_path, monkeypatch):
    """No bot yet: no Bots. Nothing waiting or done: no Home, and the logo opens Memory."""
    page = _page(browser, _open(tmp_path, monkeypatch, full=False), 1440, 900)
    assert page.evaluate(RAIL)["places"] == ["#", "#view=memory"]
    # Inside Memory the rail's old rule holds: the first places always (their empty states one click away), a later
    # category once it holds a page.
    page.goto(page.url.split("#")[0] + "#view=memory")
    page.locator("#main .hub").wait_for()
    sections = page.locator("#main .hub-section a").evaluate_all("as => as.map(a => a.getAttribute('href'))")
    assert {"#c=people", "#c=orgs", "#c=projects", "#c=knowledge", "#c=skills"} <= set(sections) and "#c=works" not in sections
    page.evaluate("() => { threadEntries = () => []; render(); }", isolated_context=False)
    rail = page.evaluate(RAIL)
    assert rail["places"] == ["#view=memory"] and rail["brand"] == "#view=memory"


def test_the_phone_tab_bar_is_home_bots_memory_and_search(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 390, 844, phone=True)
    assert [text.split()[-1] for text in page.locator("#tabbar .tab").all_inner_texts()][:4] == ["Home", "Bots", "Memory", "Search"]
    page.locator('#tabbar a[href="#view=memory"]').click()
    page.wait_for_selector('#tabbar a[href="#view=memory"][aria-current="page"]')
    page.goto(page.url.split("#")[0] + "#c=decisions")
    page.wait_for_selector('#tabbar a[href="#view=memory"][aria-current="page"]')
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")


def test_the_rail_speaks_chinese(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    page.evaluate("() => { setInterfaceLanguage('zh'); render(); }", isolated_context=False)
    assert page.evaluate(RAIL)["words"] == ["首页", "Bots", "记忆"]


def test_the_live_reader_shows_bots_on_home_before_the_full_notebook_loads(browser, tmp_path, monkeypatch):
    """1.9.8a12 on a real notebook: the Host's Home is the Today shell, which leaves agent sessions out until a page
    that needs the full notebook is opened, so Bots was missing on Home and came back on Memory. The shell carries
    how many pages it held back, and the rail counts those."""
    import json
    from connectonion.rem import reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = _notebook(tmp_path)
    html = rem_reader.render(root, live=True, local=True)
    full = json.dumps(rem_reader.snapshot(root, True))
    context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
    asked = []

    def serve(route):
        path = route.request.url.split("rem.test", 1)[-1].split("#")[0]
        if path == "/rem/data.json":
            asked.append(path)
            return route.fulfill(body=full, content_type="application/json")
        if path in ("/", "/rem"):
            return route.fulfill(body=html, content_type="text/html")
        return route.abort()
    context.route("http*://**/*", serve)
    page = context.new_page()
    page.goto("http://rem.test/rem#")
    page.locator("#nav > a").first.wait_for(state="attached")
    assert not asked  # Home did not need the full notebook
    assert page.evaluate(RAIL)["places"] == ORDER
    page.goto("http://rem.test/rem#view=bots")
    page.locator("#main .hub").wait_for()
    assert page.evaluate(RAIL)["places"] == ORDER  # and the same once it has loaded
    context.close()

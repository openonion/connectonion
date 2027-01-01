"""The rail is three places under the logo (#3669, owner 2026-12-07 and 2026-12-11), in a real browser (opt in).

The owner: "我们只需要有三个部分就够了", then "首页应该跟我们的 Logo 合成一个，点击 Logo 就是首页" and "我们的第一个
标签应该是 To Do List". The logo is Home (Today) and is lit there; the To-do list is the first place; Bots holds
our Bots, the role instances with their cards (#3707, #3636); Memory holds everything the notebook knows, agent
sessions included, with search and the graph on top. Bots and Memory always show; Home once anything has waited on
you. Every old address still opens its page, and the rail marks the place it now lives in. Keys, devices and agents
are machinery and sit in Settings.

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
ORDER = ["#view=open", "#view=bots", "#view=memory"]
# Every old address, and the place that now holds it.
OLD = {"#": "#", "#view=open": "#view=open", "#c=agenda": "#",
       "#c=people": "#view=memory", "#c=orgs": "#view=memory", "#c=projects": "#view=memory",
       "#c=knowledge": "#view=memory", "#view=graph": "#view=memory", "#c=decisions": "#view=memory",
       "#c=principles": "#view=memory", "#c=opportunities": "#view=memory", "#c=works": "#view=memory",
       "#c=skills": "#view=memory", "#view=changes": "#view=memory", "#view=activity": "#view=memory",
       "#c=sessions": "#view=memory", "#c=bots": "#view=bots", "#c=keys": None, "#c=devices": None, "#c=agents": None}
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
    for category in ("principles", "works", "opportunities", "sessions", "devices"):
        if not any((root / category).glob("*.md")):
            notebook.write(f"{category}/invented.md", f"# An invented {category} page\n\nOne line, so the place holds a page.\n")
    from connectonion.rem.bots import provision
    from connectonion.network.host.session.storage import SessionStorage
    storage = SessionStorage(root.parent / "session_results.jsonl")
    provision(root, storage=storage, owner="0xfern")
    record = storage.get("bot-correspondence")
    record.session["messages"].append({"role": "assistant", "content": "Which slot should I offer?"})
    storage.save(record)
    (root.parent / "address.json").write_text('{"address":"0xfern"}')
    from connectonion.rem import task_records
    at = FROZEN.isoformat(timespec="seconds").replace("+00:00", "Z")
    asked = task_records.create(root, "Reply to the Fernhill invitation", at=at)["id"]
    task_records.append(root, asked, "owner", "hand", bot="bots/correspondence", at=at)
    task_records.ask(root, asked, "bots/correspondence", "Which slot should I offer?", options=["Tue 10:00", "Wed 14:00"], from_="bot-correspondence", at=at)
    planned = task_records.create(root, "Follow up with Harbour", at=at)["id"]
    task_records.append(root, planned, "owner", "hand", bot="bots/correspondence", at=at)
    return root


def _open(tmp_path, monkeypatch, full=True):
    from connectonion.rem import reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    snapshot = rem_reader.snapshot

    def fixed_snapshot(root, local=False, today=False, **kwargs):
        return {**snapshot(root, local, today=today, **kwargs), "as_of": FROZEN.isoformat()}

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


def test_the_logo_is_home_and_the_rail_is_to_do_bots_and_memory(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    rail = page.evaluate(RAIL)
    assert rail["places"] == ORDER and rail["words"] == ["To-do", "Bots", "Memory"]
    assert rail["inside"] and not rail["sideways"] and rail["brand"] == "#" and rail["current"] == ["#"]  # the logo is lit
    assert page.locator(".rail .settings-open").is_visible() and page.locator(".rail .nav.you").count() == 1
    assert page.locator('#nav a[href="#view=open"] .n.waiting').count() == 1  # what waits on you is counted on To-do
    page.locator('#nav a[href="#view=open"]').click()
    page.get_by_role("heading", name="To-do").wait_for()
    assert page.evaluate(RAIL)["current"] == ["#view=open"]
    page.locator(".rail .brand").click()
    page.locator('.rail .brand[aria-current="page"]').wait_for()
    assert not page.url.partition("#")[2]
    assert page.evaluate(RAIL)["current"] == ["#"]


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
    page = _page(browser, _open(tmp_path, monkeypatch), 390, 844, "#view=memory", phone=True)
    hub = page.locator("#main .hub")
    hub.wait_for()
    assert hub.locator("input[type=search]").count() == 1 and hub.locator('a[href="#view=graph"]').count() == 1
    links = hub.locator(".hub-section a").evaluate_all("as => as.map(a => [a.getAttribute('href'), a.querySelector('.hub-n')?.textContent || ''])")
    hrefs = [href for href, _ in links]
    assert hrefs[:3] == ["#c=people", "#c=orgs", "#c=projects"] and hub.locator('a[href="#view=changes"]').is_visible()
    assert hrefs.index("#c=projects") < hrefs.index("#c=knowledge") < hrefs.index("#c=decisions") < hrefs.index("#c=works") < hrefs.index("#c=skills")
    assert "#c=keys" not in hrefs and "#c=devices" not in hrefs and "#c=bots" not in hrefs
    assert hrefs.index("#c=skills") < hrefs.index("#c=sessions")  # sessions are memory
    assert all(n.isdigit() for href, n in links if href != "#view=changes") and dict(links)["#c=people"] != "0"
    hub.locator('a[href="#c=orgs"]').click()
    page.wait_for_function("location.hash === '#c=orgs'")
    assert page.evaluate(RAIL)["current"] == ["#view=memory"]
    page.goto(page.url.split("#")[0] + "#view=memory")
    page.locator("#main .hub input[type=search]").fill("Mara")
    page.keyboard.press("Enter")
    page.wait_for_function("location.hash.startsWith('#q=')")


def test_bots_lists_conversations_and_questions_and_opens_the_chat(browser, tmp_path, monkeypatch):
    """The owner snapshot shows the last message and opens the Host session."""
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900, "#view=bots")
    page.evaluate("setPrivacy('cover')", isolated_context=False)
    rows = page.locator("#main .bots .bot-card")
    rows.first.wait_for()
    assert rows.count() == 5 and "Chief of Staff" in rows.first.inner_text()
    mine = rows.filter(has_text="Executive Assistant")
    assert mine.locator(".bot-line").inner_text() == "Which slot should I offer?"
    assert mine.locator(".bot-avatar img").is_visible() and mine.locator(".bot-waiting").is_visible()
    assert page.locator('#main .bots a[href="#c=sessions"], #main .bots a[href="#c=devices"]').count() == 0
    assert page.evaluate(RAIL)["current"] == ["#view=bots"]
    mine.locator("a").click()
    page.wait_for_function("decodeURIComponent(location.hash).includes('bots/correspondence')")
    chat = page.locator("#main .bot-chat")
    assert chat.locator(".bot-input").is_disabled()
    chat.locator(".bot-who").click()
    assert chat.get_by_text("Follow up with Harbour").is_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    assert chat.is_visible() and not page.evaluate(RAIL)["sideways"]
    page.evaluate("setInterfaceLanguage('zh')", isolated_context=False)
    assert "往来管家" in chat.locator(".bot-who").inner_text()
    assert not any(runtime in chat.inner_text() for runtime in ("Codex", "Claude"))
    chat.get_by_role("button", name="助手设置").click()
    assert chat.locator("select").first.is_disabled()
    assert page.evaluate(RAIL)["current"] == ["#view=bots"]


def test_with_no_bot_yet_bots_says_so_and_how_they_come(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch, full=False), 1440, 900, "#view=bots")
    page.evaluate("setPrivacy('cover')", isolated_context=False)
    empty = page.locator("#main .bots .bots-empty")
    empty.wait_for()
    assert "No Bots yet" in empty.inner_text() and "co rem bots provision" in empty.inner_text()
    assert page.locator("#main .bots .bot-card").count() == 0


def test_keys_and_devices_are_in_settings(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    page.locator(".rail .settings-open").click()
    page.locator("#settings .settings-advanced > summary").click()
    page.locator('#settings a[href="#c=devices"]').wait_for()
    link = page.locator('#settings a[href="#c=keys"]')
    link.wait_for()
    link.click()
    page.wait_for_function("location.hash === '#c=keys'")
    assert not page.locator("#settings").evaluate("d => d.open")


def test_a_place_shows_once_it_has_something_and_memory_always(browser, tmp_path, monkeypatch):
    """Bots always shows, its empty state explains itself. Nothing waiting or done: no Home, and the logo opens Memory."""
    page = _page(browser, _open(tmp_path, monkeypatch, full=False), 1440, 900)
    assert page.evaluate(RAIL)["places"] == ORDER
    # Inside Memory the rail's old rule holds: the first places always (their empty states one click away), a later
    # category once it holds a page.
    page.goto(page.url.split("#")[0] + "#view=memory")
    page.locator("#main .hub").wait_for()
    sections = page.locator("#main .hub-section a").evaluate_all("as => as.map(a => a.getAttribute('href'))")
    assert {"#c=people", "#c=orgs", "#c=projects", "#c=knowledge", "#c=skills"} <= set(sections) and "#c=works" not in sections
    page.evaluate("() => { threadEntries = () => []; connectionTasks = () => []; render(); }", isolated_context=False)
    rail = page.evaluate(RAIL)
    assert rail["places"] == ["#view=bots", "#view=memory"] and rail["brand"] == "#view=memory" and rail["current"] == ["#view=memory"]


def test_the_phone_tab_bar_is_home_to_do_bots_memory_and_search(browser, tmp_path, monkeypatch):
    """The phone has no rail and no logo to tap, so its tab bar names Home first."""
    page = _page(browser, _open(tmp_path, monkeypatch), 390, 844, phone=True)
    assert [text.split()[-1] for text in page.locator("#tabbar .tab").all_inner_texts()][:5] == ["Home", "To-do", "Bots", "Memory", "Search"]
    page.locator('#tabbar a[href="#view=memory"]').click()
    page.wait_for_selector('#tabbar a[href="#view=memory"][aria-current="page"]')
    page.goto(page.url.split("#")[0] + "#c=decisions")
    page.wait_for_selector('#tabbar a[href="#view=memory"][aria-current="page"]')
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")


def test_the_rail_speaks_chinese(browser, tmp_path, monkeypatch):
    page = _page(browser, _open(tmp_path, monkeypatch), 1440, 900)
    page.evaluate("() => { setInterfaceLanguage('zh'); render(); }", isolated_context=False)
    assert page.evaluate(RAIL)["words"] == ["待办", "Bots", "记忆"]


def test_the_live_reader_shows_bots_on_home_before_the_full_notebook_loads(browser, tmp_path, monkeypatch):
    """1.9.8a12 on a real notebook: the Host's Home is the Today shell, which leaves agent sessions out until a page
    that needs the full notebook is opened, so Bots was missing on Home. Bots no longer depends on what has loaded:
    it is always one of the three places (#3707)."""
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
    page.locator("#main .bots").wait_for()
    assert page.evaluate(RAIL)["places"] == ORDER  # and the same once it has loaded
    context.close()


@pytest.mark.parametrize("width", [390, 1440])
def test_bot_inbox_search_and_private_chat_drafts(browser, tmp_path, monkeypatch, width):
    from connectonion.rem import reader

    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    data = reader.snapshot(_notebook(tmp_path), local=True)
    data["task_questions"].insert(0, {"session": None, "bot": "bots/correspondence", "task": "local",
                                      "question": "Only in To-do", "title": "Local question", "options": ["Yes", "No"]})
    html = reader._page(data, live=True)
    page = browser.new_page(viewport={"width": width, "height": 844}, locale="en-US")
    page.set_default_timeout(4000)

    sends = []

    def serve(route):
        path = route.request.url.split("#")[0]
        if path.endswith("/rem"):
            return route.fulfill(body=html, content_type="text/html")
        if path.endswith("/rem/data.json"):
            return route.fulfill(json=reader._detail_data(data, data))
        if path.endswith("/rem/bots"):
            if route.request.post_data_json["action"] == "say":
                sends.append(route)
                return
            bot = route.request.post_data_json["bot"]
            return route.fulfill(json={"ok": True, "messages": [],
                                       "questions": [q for q in data["task_questions"] if q["session"] and q["bot"] == bot]})
        return route.fulfill(json={})

    page.route("**/*", serve)
    page.goto("http://127.0.0.1:8123/rem#view=bots")
    search = page.locator(".bot-search input")
    search.wait_for()
    page.evaluate("setTheme('light')", isolated_context=False)
    def surface():
        return page.locator("#main").evaluate("node => getComputedStyle(node).backgroundColor")

    assert surface() == "rgb(255, 255, 255)"
    assert page.locator(".bot-lead").count() == 1
    assert page.locator(".bot-chat").is_visible() == (width > 860)
    assert page.locator(".bot-avatar img").count() >= 5
    search.fill("No such Bot")
    assert page.get_by_text("No matching Bots").is_visible()
    search.fill("Which slot")
    assert page.locator(".bot-row:visible").count() == 1
    page.locator(".bot-row:visible").click()
    page.locator(".bot-head .bot-correspondence").wait_for()
    box = page.locator(".bot-input")
    page.locator(".bot-log .task-question").wait_for()
    assert page.evaluate("REM.task_questions.some(q => q.task === 'local')", isolated_context=False)
    assert surface() == "rgb(255, 255, 255)"
    assert page.locator(".bot-compose").evaluate("e => getComputedStyle(e).backgroundColor") == surface()
    page.evaluate("setTheme('dark')", isolated_context=False)
    assert surface() == "rgb(22, 28, 24)"
    page.evaluate("setTheme('light')", isolated_context=False)
    box.fill("Unsent invitation")

    def switch(role):
        if width < 860:
            page.locator(".bot-back").click()
        page.locator(f'.bot-row[href*="{role}"]:visible').click()
        page.wait_for_function("role => location.hash.includes(role)", arg=role)
        page.locator(f'.bot-head .bot-{role}').wait_for()

    switch("product")
    assert not box.input_value()
    box.fill("Other draft")
    switch("correspondence")
    assert box.input_value() == "Unsent invitation"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert box.bounding_box()["y"] < 844
    page.evaluate("setPrivacy('public')", isolated_context=False)
    assert not box.input_value()
    assert not page.locator(".bot-waiting").count()
    page.evaluate("setPrivacy('cover')", isolated_context=False)
    assert box.input_value() == "Unsent invitation"
    for sent in (False, True):
        page.locator(".bot-send").click()
        switch("product")
        assert box.input_value() == "Other draft"
        switch("correspondence")
        assert box.is_disabled() and page.locator(".bot-send").is_disabled()
        assert len(sends) == 1
        sends.pop().fulfill(json={"sent": sent})
        page.locator(".bot-input:enabled").wait_for()
        assert box.input_value() == ("" if sent else "Unsent invitation")
        assert page.locator(".bot-send").is_disabled() == sent
        if not sent:
            assert "not sent" in page.locator(".bot-compose [role=status]").inner_text()
    page.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_bot_question_precedes_correspondence(browser, tmp_path, monkeypatch, width):
    page = _page(browser, _open(tmp_path, monkeypatch), width, 844, "#view=open")
    page.evaluate("setPrivacy('cover')", isolated_context=False)
    question = page.locator(".task-questions").first
    question.wait_for(timeout=3000)
    assert question.bounding_box()["y"] < page.locator(".bau-dirs").bounding_box()["y"]
    page.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_what_an_agent_asked_while_nobody_was_there_is_on_the_to_do_page(browser, tmp_path, monkeypatch, width):
    from connectonion.rem import asked_later, reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = _notebook(tmp_path, True)
    asked_later.ask(root, "Send the demo time?\n\nA yes lets exactly this run, once each:\n1. `co gmail send mira@example.com`",
                    ["Yes", "No"])
    path = tmp_path / "reader.html"
    path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    page = _page(browser, path.as_uri(), width, 844, "#view=open")
    page.evaluate("setPrivacy('cover')", isolated_context=False)
    card = page.locator(".agent-question")
    card.wait_for(timeout=3000)

    assert card.locator("strong").inner_text() == "Send the demo time?"
    steps, buttons = card.locator("p").first, card.locator(".task-question-choices button")
    assert steps.inner_text().startswith("A yes lets exactly this run") and "co gmail send mira@example.com" in steps.inner_text()
    assert buttons.all_inner_texts() == ["Yes", "No"]
    assert buttons.first.bounding_box()["y"] > steps.bounding_box()["y"], "the commands are read before the yes"
    page.close()

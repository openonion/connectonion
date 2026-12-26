"""Every place the rail shows has its own page (#3095), in a real browser (opt in).

The owner: "Principles, decisions, they don't even have the page." Principles are cards read whole, each
saying which decisions it came from; decisions sit under their project and open where they are; Opportunities
and Works are one designed row; an empty place says what it will hold and names the command that fills it.

The notebook is the invented one in tests/fixtures/rem_places_notebook.py.
"""

import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

FROZEN = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
PLACES = ["principles", "decisions", "opportunities", "works"]


def _open(tmp_path, monkeypatch, filled=True, zh=False, drop=()):
    import rem_places_notebook
    import rem_reader_notebook
    from connectonion.rem import reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    snapshot = rem_reader.snapshot

    def fixed_snapshot(root, local=False, today=False, **kwargs):
        return {**snapshot(root, local, today=today, **kwargs), "as_of": FROZEN.isoformat()}

    monkeypatch.setattr(rem_reader, "snapshot", fixed_snapshot)
    root = (rem_places_notebook if filled else rem_reader_notebook).build(tmp_path / "rem", FROZEN, zh=zh)
    for category in drop:
        shutil.rmtree(root / category)
    path = tmp_path / "reader.html"
    path.write_text(rem_reader.render(root, local=True), encoding="utf-8")
    return path.as_uri()


@pytest.fixture
def browser():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as api:
        chrome = api.chromium.launch(channel="chrome", headless=True)
        yield chrome
        chrome.close()


def _page(browser, uri, route, width=1440, height=900, phone=False, zh=False):
    page = browser.new_page(viewport={"width": width, "height": height}, locale="zh-CN" if zh else "en-US",
                            is_mobile=phone, has_touch=phone)
    page.broken = []
    page.on("pageerror", lambda error: page.broken.append(str(error)))
    page.goto(uri + route)
    page.wait_for_selector(".place")
    return page


def _texts(page, selector):
    return [text.strip() for text in page.locator(selector).all_inner_texts()]


def test_a_principle_is_a_card_that_says_which_decisions_it_came_from(tmp_path, monkeypatch, browser):
    page = _page(browser, _open(tmp_path, monkeypatch), "#c=principles")
    assert page.locator(".row").count() == 0, "the generic list row is gone from Principles"
    cards = page.locator(".place-card")
    assert cards.count() == 3
    # the principle most decisions stand behind comes first
    assert _texts(page, ".place-sentence") == ["Make the next step something one person can approve alone",
                                               "Do not trust an API's report of itself; measure the behaviour",
                                               "What I keep has to be readable without the tool that wrote it"]
    # The count, then when the reason was first and last seen in those decisions (#3588); never the extraction date.
    standing = _texts(page, ".place-from-n")
    assert [line.split(" · ")[0] for line in standing] == ["From 4 decisions", "From 3 decisions", "From 3 decisions"]
    assert len(_texts(page, ".principles-note")) == 1  # the caveat is said once, on the place
    first = cards.nth(0)
    assert first.locator(".place-reason").inner_text().startswith("Work stalled whenever a step needed a meeting")
    first.locator(".place-from summary").click()
    assert first.locator(".place-reach").inner_text() == "Reach for it when a proposal has more than one approver."
    assert _texts(first, ".place-from a") == ["What the Harbour pilot costs", "When the night run starts",
                                             "The reader ships as one HTML file", "Scheduling rides a tick, not a calendar"]
    # the list a card names is not repeated as raw markdown inside it
    assert "Drawn from" not in first.inner_text() and "](" not in first.inner_text()
    # every "from" link is a real decision page, also when the principle wrote it as ./name.md
    links = page.locator(".place-from a").evaluate_all("links => links.map(a => a.getAttribute('href'))")
    assert len(links) == 10 and all(link.startswith("#r=decisions%2F") for link in links)
    cards.nth(1).locator(".place-from summary").click()
    evidence_link = cards.nth(1).locator(".place-from a").first
    assert first.locator(f'a[href="{evidence_link.get_attribute("href")}"]').is_visible()
    evidence_link.press("Enter")
    page.wait_for_selector(".place", state="detached")
    assert "Scheduling rides a tick, not a calendar" in page.locator("#main h1").first.inner_text()
    page.go_back()
    page.locator(".place-cards").wait_for()
    assert page.locator(".place-from[open]").count() == 2
    assert evidence_link.evaluate("link => document.activeElement === link")
    cards.nth(1).locator(".place-sentence a").click()
    page.locator(".entry-drawn").wait_for()
    assert page.locator(".entry-drawn a").count() == 3  # legacy ./decision.md links
    assert page.broken == []
    page.close()


def test_the_card_itself_opens_the_principle(tmp_path, monkeypatch, browser):
    page = _page(browser, _open(tmp_path, monkeypatch), "#c=principles")
    box = page.locator(".place-card").nth(2).bounding_box()
    page.mouse.click(box["x"] + box["width"] - 12, box["y"] + 12)  # a corner of the card, not its heading
    page.wait_for_selector(".place", state="detached")
    assert page.evaluate("location.hash") == "#r=principles%2Freadable-without-the-tool.md"
    page.close()


def test_decisions_sit_under_their_project_and_open_in_place(tmp_path, monkeypatch, browser):
    page = _page(browser, _open(tmp_path, monkeypatch), "#c=decisions")
    assert page.locator(".row").count() == 0
    heads = [" ".join(text.split()) for text in _texts(page, ".place-group-head")]
    assert heads == ["Harbour 4 decisions", "Lantern 2 decisions", "No project 3 decisions"]  # biggest first, no project last
    harbour = page.locator(".place-group").nth(0)
    # newest decision first inside a project
    assert _texts(harbour, ".place-name") == ["What the Harbour pilot costs", "Codex login is read from the credential, not asked of the CLI",
                                             "Scheduling rides a tick, not a calendar", "Where the notebook is stored: Markdown or SQLite"]
    assert _texts(harbour, ".place-when") == ["Decided Sep 25", "Decided Sep 14", "Decided Sep 11", "Decided Sep 2"]
    assert harbour.locator(".place-group-head a").get_attribute("href") == "#r=projects%2Fharbour.md"

    row = page.locator('.place-decision[data-path="decisions/storage.md"]')
    assert row.evaluate("d => d.tagName") == "DETAILS" and not row.evaluate("d => d.open")
    row.locator("summary").focus()
    page.keyboard.press("Enter")
    assert row.evaluate("d => d.open")
    assert page.evaluate("location.hash") == "#c=decisions", "it opens where it is, not on another page"
    assert _texts(row, ".place-open dt") == ["Chosen", "Why", "What it cost", "Principle", "Source"]
    opened = row.locator(".place-open").inner_text()
    assert "Use Markdown so I can inspect the pages." in opened
    assert "Pages have to be readable and fixable without the tool that wrote them." in opened
    assert "Search is linear." in opened
    assert "What I keep has to be readable without the tool that wrote it" in opened
    # the source is said in words with its page; the raw source ID never reaches the screen
    assert "Your words" in opened and "Choose where the notebook is stored" in opened and "codex:s1:347" not in opened
    assert row.locator(".place-open dd a[href='#r=principles%2Freadable-without-the-tool.md']").count() == 1
    assert row.locator(".place-full").get_attribute("href") == "#r=decisions%2Fstorage.md"
    page.keyboard.press("Space")
    assert not row.evaluate("d => d.open")
    assert page.broken == []
    page.close()


def test_a_decision_shows_a_day_only_when_its_page_states_one(tmp_path, monkeypatch, browser):
    page = _page(browser, _open(tmp_path, monkeypatch), "#c=decisions")
    stated = page.locator(".place-decision").evaluate_all(
        "rows => Object.fromEntries(rows.map(d => [d.dataset.path, (d.querySelector('summary time.place-when') || {}).textContent || '']))")
    assert len(stated) == 9
    assert stated["decisions/privacy-default.md"] == "Decided Sep 28"
    # these two pages name no day they were decided: nothing is shown, not the day the file was written
    for path in ("decisions/night-run-hour.md", "decisions/notebook-format.md"):
        assert stated[path] == ""
        row = page.locator(f'.place-decision[data-path="{path}"]')
        row.locator("summary").click()
        text = row.inner_text()
        assert "Decided" not in text and "Oct 1" not in text and "today" not in text.lower()
    night = page.locator('.place-decision[data-path="decisions/night-run-hour.md"] .place-open').inner_text()
    assert "Your words" in night and "codex:night:7" not in night
    page.close()


def test_opportunities_and_works_are_designed_rows(tmp_path, monkeypatch, browser):
    uri = _open(tmp_path, monkeypatch)
    page = _page(browser, uri, "#c=opportunities")
    assert page.locator(".row").count() == 0
    assert _texts(page, ".place-name") == ["A second Harbour site", "A reader a team can share", "A talk on notebook memory"]
    assert _texts(page, ".place-line")[0] == "The pilot's sponsor asked whether the Leeds office could join. Nothing is promised."
    # a date in words, from the page; the page that states none shows none
    assert _texts(page, ".place-when") == ["3 days ago", "Sep 19"]
    assert page.locator(".place-rows > li").nth(2).locator(".place-when").count() == 0
    assert page.locator(".place-row").nth(0).get_attribute("href") == "#r=opportunities%2Fharbour-second-site.md"
    page.close()

    page = _page(browser, uri, "#c=works")
    assert page.locator(".row").count() == 0
    assert _texts(page, ".place-name") == ["Harbour pilot deck", "Tick scheduler"]
    assert _texts(page, ".place-when") == ["6 days ago", "Sep 11"]
    page.locator(".place-row").nth(1).click()
    page.wait_for_selector(".place", state="detached")
    assert page.evaluate("location.hash") == "#r=works%2Ftick-scheduler.md"
    assert page.broken == []
    page.close()


@pytest.mark.parametrize("place,command", [("principles", "co rem catchup --only abstract"), ("decisions", "co rem catchup --only abstract"),
                                           ("opportunities", "co rem sync"), ("works", "co rem sync"),
                                           ("people", "co rem investigate")])
def test_an_empty_place_names_the_command_that_fills_it(tmp_path, monkeypatch, browser, place, command):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
    broken = []
    page.on("pageerror", lambda error: broken.append(str(error)))
    page.goto(_open(tmp_path, monkeypatch, filled=False, drop=("decisions", "people")) + f"#c={place}")
    empty = page.locator(f'.place-empty[data-place="{place}"]')
    empty.wait_for()
    assert page.locator(".place-empty").count() == 1
    assert empty.locator(".place-empty-lead").inner_text().endswith(".") and " will hold " in empty.locator(".place-empty-lead").inner_text()
    assert empty.locator("code.place-command").inner_text() == command
    assert command in empty.locator(".place-empty-how").inner_text()
    # the slot a run button will take (#3086) is there and holds nothing yet
    slot = empty.locator(".place-empty-run")
    assert slot.get_attribute("data-command") == command.removeprefix("co rem ")
    assert slot.inner_text() == "" and not slot.is_visible() and empty.locator("button").count() == 0
    main = page.locator("#main").inner_text()
    assert "No pages yet" not in main and "Explore memory" not in main and "No contacts yet" not in main
    assert broken == []
    page.close()


def test_what_is_read_is_never_small_and_comes_from_the_scale(tmp_path, monkeypatch, browser):
    uri = _open(tmp_path, monkeypatch)
    for place in PLACES:
        page = _page(browser, uri, f"#c={place}")
        if place == "decisions":
            page.locator(".place-decision > summary").first.click()
        sizes = page.locator(".place").evaluate("""place => [...place.querySelectorAll('*')].filter(e => e.offsetParent &&
            [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())).map(e => parseFloat(getComputedStyle(e).fontSize))""")
        assert sizes and min(sizes) >= 13, place
        assert set(sizes) <= {13, 15, 17, 20, 24}, (place, sorted(set(sizes)))
        page.close()


def test_the_keyboard_reaches_every_row_and_shows_where_it_is(tmp_path, monkeypatch, browser):
    page = _page(browser, _open(tmp_path, monkeypatch), "#c=decisions")
    summary = page.locator(".place-decision > summary").first
    page.keyboard.press("Tab")
    for _ in range(40):
        if summary.evaluate("s => s === document.activeElement"):
            break
        page.keyboard.press("Tab")
    assert summary.evaluate("s => s === document.activeElement"), "Tab reaches the first decision"
    ring = summary.evaluate("s => { const c = getComputedStyle(s); return c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) > 0 || c.boxShadow !== 'none'; }")
    assert ring, "the focused row shows a ring"
    page.close()


@pytest.mark.parametrize("filled", [True, False])
def test_a_phone_holds_every_place_without_scrolling_sideways(tmp_path, monkeypatch, browser, filled):
    uri = _open(tmp_path, monkeypatch, filled=filled)
    for place in PLACES + ["sessions"]:
        page = _page(browser, uri, f"#c={place}", 390, 844, phone=True) if place != "sessions" else None
        if page is None:
            page = browser.new_page(viewport={"width": 390, "height": 844}, locale="en-US", is_mobile=True, has_touch=True)
            page.goto(uri + "#c=sessions")
            page.wait_for_selector("#main h1")
        if filled and place == "decisions":
            page.locator(".place-decision > summary").first.tap()
            page.wait_for_selector(".place-open")
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0, place
        outside = page.locator("#main").evaluate("""main => [...main.querySelectorAll('*')].filter(e => e.offsetParent &&
            e.getBoundingClientRect().right > innerWidth + 1).map(e => e.className).slice(0, 5)""")
        assert outside == [], (place, outside)
        if filled and place in ("opportunities", "works", "decisions"):
            heights = page.locator(".place-row").evaluate_all("rows => rows.map(r => r.getBoundingClientRect().height)")
            assert min(heights) >= 44, "a row is a full touch target"
        page.close()


def test_the_pages_speak_chinese(tmp_path, monkeypatch, browser):
    uri = _open(tmp_path, monkeypatch, zh=True)
    page = _page(browser, uri, "#c=principles", zh=True)
    assert [line.split(" · ")[0] for line in _texts(page, ".place-from-n")] == ["出自 4 项决定", "出自 3 项决定", "出自 3 项决定"]
    page.close()
    page = _page(browser, uri, "#c=decisions", zh=True)
    assert "未归入项目" in _texts(page, ".place-group-head")[-1]
    row = page.locator('.place-decision[data-path="decisions/storage.md"]')
    assert "决定" in row.locator(".place-when").inner_text()
    row.locator("summary").click()
    assert _texts(row, ".place-open dt") == ["选择", "为什么", "代价", "原则", "来源"]
    assert row.locator(".place-full").inner_text() == "打开完整页面 →"
    page.close()


def test_an_empty_place_speaks_chinese(tmp_path, monkeypatch, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page.goto(_open(tmp_path, monkeypatch, filled=False, zh=True) + "#c=principles")
    empty = page.locator('.place-empty[data-place="principles"]')
    empty.wait_for()
    assert empty.locator(".place-empty-lead").inner_text().startswith("「原则」")
    assert empty.locator("code.place-command").inner_text() == "co rem catchup --only abstract"
    page.close()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_disclosed_decision_uses_the_selected_skin_for_its_sheet_and_inset(tmp_path, monkeypatch, browser, theme):
    page = _page(browser, _open(tmp_path, monkeypatch), "#c=decisions", width=768)
    page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
    decision = page.locator(".place-decision").first
    decision.locator("summary").click()

    def uses_surface(selector, token):
        return decision.evaluate("""(node, [selector, token]) => {
          const probe = document.createElement('span');
          probe.style.backgroundColor = 'var(' + token + ')';
          node.append(probe);
          const target = node.closest(selector) || node.querySelector(selector);
          const matches = getComputedStyle(target).backgroundColor === getComputedStyle(probe).backgroundColor;
          probe.remove();
          return matches;
        }""", [selector, token])

    for skin, card_radius, inset_radius in [
        ("porcelain", "10px", "6px"), ("klein", "10px", "6px"),
        ("onion", "4px", "3px"), ("classic", "22px", "16px"),
    ]:
        page.evaluate("skin => setSkin(skin)", skin, isolated_context=False)
        assert uses_surface(".place-rows", "--paper"), skin
        assert uses_surface(".place-open", "--well"), skin
        assert decision.evaluate("n => getComputedStyle(n.closest('.place-rows')).borderTopLeftRadius") == card_radius
        assert decision.locator(".place-open").evaluate("n => getComputedStyle(n).borderTopLeftRadius") == inset_radius
    page.close()

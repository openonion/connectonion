"""Back returns to the directory entry that opened the record, in the offline reader."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))
pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1", reason="requires installed Chrome")


@pytest.fixture
def notebook(tmp_path_factory, monkeypatch):
    from connectonion.rem import reader
    from rem_reader_notebook import build

    root = tmp_path_factory.getbasetemp() / "back-to-list"
    uri = root / "reader.html"
    if uri.is_file():
        return uri.as_uri()
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    data = reader.snapshot(build(root / "rem", datetime(2026, 10, 1, tzinfo=timezone.utc)), local=True)
    for i in range(110):
        name = f"Sample person {i:03d}"
        data["records"].append({"category": "people", "path": f"people/p{i}.md", "title": name,
                                "written": True, "text": f"# {name}\n\n## Facts\n- Company: Studio\n"})
        site = f"site{i:03d}.test"
        data["records"].append({"category": "keys", "path": f"keys/k{i}.md", "title": site,
                                "written": True, "text": f"# {site}\n\n## Facts\n- Service: {site}\n- Account: Sample {i}\n"})
    uri.write_text(reader._page(data, live=False), encoding="utf-8")
    return uri.as_uri()


@pytest.fixture(scope="module")
def browser():
    from patchright.sync_api import sync_playwright

    with sync_playwright() as api:
        chrome = api.chromium.launch(channel="chrome", executable_path=os.environ.get("CHROME_BIN"))
        yield chrome
        chrome.close()


@pytest.fixture(params=[1440, 390], ids=["desktop", "phone"])
def page(browser, request):
    width = request.param
    context = browser.new_context(viewport={"width": width, "height": 900 if width == 1440 else 844},
                                  locale="en-US", is_mobile=width == 390, has_touch=width == 390)
    tab = context.new_page()
    tab.set_default_timeout(10000)
    errors = []
    tab.on("pageerror", lambda error: errors.append(str(error)))
    context.route("http*://**/*", lambda route: route.abort())
    yield tab
    context.close()
    assert not errors


def position(page):
    return page.evaluate("() => [scrollY, document.querySelector('.sheet-scroll')?.scrollTop || 0]")


def open_row(page, link):
    link.evaluate("a => a.scrollIntoView({block:'center'})")
    before = position(page)
    assert max(before) > 100
    if page.evaluate("navigator.maxTouchPoints"):
        link.tap()
    else:
        link.press("Enter")
    page.locator("#crumb a").wait_for(state="attached")
    return before


def test_keys_return_search_and_position(page, notebook):
    page.goto(notebook + "#c=keys")
    page.locator(".key-search").fill("Sample")
    link = page.locator(".key-row a").nth(65)
    before = open_row(page, link)
    page.locator(".key-page").wait_for()
    length = page.evaluate("history.length")
    page.go_back()
    assert page.locator(".key-search").input_value() == "Sample"
    assert position(page) == before
    assert page.evaluate("document.activeElement.matches('.key-row a')")
    page.evaluate("render()", isolated_context=False)
    assert page.locator(".key-search").input_value() == "Sample"
    assert position(page) == before
    page.go_forward()
    page.locator("#crumb a").press("Enter")
    assert page.locator(".key-search").input_value() == "Sample"
    assert position(page) == before
    assert page.evaluate("history.length") == length
    page.go_forward()
    page.locator(".key-page").wait_for()


def test_paged_directory_and_inner_scroller(page, notebook):
    page.goto(notebook + "#c=people")
    page.locator(".people-find").fill("Sample")
    page.locator(".people-more").click()
    rows = page.locator(".people-table td.c-name a")
    before = open_row(page, rows.nth(103))
    page.locator("#crumb a").click()
    assert page.locator(".people-find").input_value() == "Sample"
    assert rows.count() == 110
    assert position(page) == before


def test_search_kind_expanded_results_and_fresh_deep_link(page, notebook):
    page.goto(notebook + "#q=Sample")
    page.locator(".search-kinds [data-kind=people]").click()
    group = page.locator(".search-group[data-kind=people]")
    group.locator(".search-more").click()
    before = open_row(page, group.locator(".t a").nth(65))
    crumb = page.locator("#crumb a")
    assert crumb.get_attribute("href") == "#q=Sample"
    assert crumb.inner_text() == "Search"
    record = page.url
    page.reload()
    crumb.press("Enter")
    assert group.locator(".t a:visible").count() == 110
    assert page.locator(".search-kinds [aria-pressed=true]").get_attribute("data-kind") == "people"
    assert position(page) == before

    direct = page.context.new_page()
    direct.goto(record)
    assert direct.locator("#crumb a").get_attribute("href") == "#c=people"
    direct.close()


def test_initial_record_anchor_and_unrelated_navigation(page, notebook):
    from patchright.sync_api import expect

    page.goto(notebook + "#r=people%2Fmara-ostrowski.md&h=sources")
    expect(page.locator("#sources")).to_be_in_viewport()
    assert page.evaluate("scrollY") > 0
    crumb = page.locator("#crumb a")
    assert crumb.get_attribute("href") == "#c=people"
    page.evaluate("setSkin('classic')", isolated_context=False)
    crumb.click()
    people = page.locator(".people-find")
    people.fill("Mara")
    people.press("Enter")
    assert crumb.get_attribute("href") == "#c=people"
    # The rail is an ordinary new visit, even when the link it leads to equals the return link: People is in
    # Memory since the rail became three places (#3669), so the walk there is two visits and back is two steps.
    page.locator("#nav a[href='#view=memory']").first.evaluate("a => a.click()")
    page.locator("#main .hub a[href='#c=people']").first.evaluate("a => a.click()")
    people.wait_for()
    page.go_back()
    page.locator("#main .hub").wait_for()
    page.go_back()
    page.locator("#main .person-head").wait_for()
    assert page.evaluate("document.documentElement.dataset.skin") == "classic"


def test_org_filter_and_layout_survive_record_reload(page, notebook):
    page.goto(notebook + "#c=orgs")
    kind = page.locator(".org-kind-filters button").nth(1)
    kind.click()
    selected = kind.inner_text()
    page.locator(".org-table .c-name a").first.click()
    page.locator(".ov-page").wait_for()
    page.reload()
    page.locator("#crumb a").click()
    assert page.locator(".org-kind-filters [aria-pressed=true]").inner_text() == selected
    assert page.locator(".org-layout-switch [aria-pressed=true]").get_attribute("data-mode") == "flat"

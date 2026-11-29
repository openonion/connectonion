"""The graph and a topic page in a real browser (opt in with CO_REM_BROWSER_TEST=1).

An invented notebook: a topic stub that REM has not written yet, two people and a
project whose cited sentences name it, and a person who only shares the word.
"""

import os

import pytest


# #3104: the full memory opens by itself, so "folded until clicked" became "inside the full memory, below its
# summary line": never on the first screen beside the lead, but one scroll away rather than one click.
IN_FULL_MEMORY = """nodes => nodes.every(n => {
  const d = n.closest('details.deep-note');
  return !!d && d.open && n.getBoundingClientRect().top >= d.querySelector(':scope > summary').getBoundingClientRect().bottom - 1;
})"""

pytestmark = pytest.mark.skipif(
    os.environ.get("CO_REM_BROWSER_TEST") != "1",
    reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome",
)

TOPIC = "knowledge/heat-storage.md"


def notebook(root):
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    prepare(root)
    nb = Notebook(root)
    nb.stub_topic(TOPIC, "Heat storage", ["Heat storage", "thermal battery"])
    nb.write("people/mara-ostrowski.md", "# Mara Ostrowski\n## Facts\n- Role: Farm engineer\n\n## Insight\n"
             "- Mara is building a thermal battery for the Cove barns. [1]\n\n## Sources\n- [1] gmail:m1 — 2026-02-03 — Mara\n")
    nb.write("people/quinn-alder.md", "# Quinn Alder\n## Insight\n- Quinn priced heat storage for the dairy. [1]\n"
             "- Quinn works with [Mara Ostrowski](mara-ostrowski.md). [1]\n\n## Sources\n- [1] gmail:q1 — 2026-01-12 — Quinn\n")
    nb.write("projects/cove.md", "# Cove\n## What it is\n- Cove sells heat storage to farms. [1]\n\n## Sources\n- [1] gmail:c1 — 2026-01-10 — Cove\n")
    nb.write("people/ellis-park.md", "# Ellis Park\nEllis once said heat storage at a dinner.\n")
    return root


@pytest.fixture
def page(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    from connectonion.rem.reader import render
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    path = tmp_path / "reader.html"
    path.write_text(render(notebook(tmp_path / "rem"), local=True), encoding="utf-8")
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
        errors, requests = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: requests.append(request.url) if request.url.startswith("http") else None)
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(path.as_uri())
        yield page, path.as_uri()
        browser.close()
        assert not errors, errors
        assert not requests, requests


def test_knowledge_opens_the_graph_and_search_focuses_a_knowledge_entry(page):
    page, uri = page
    page.locator('#nav a[href="#c=knowledge"]').click()  # #3085: the rail's Knowledge is the graph
    page.locator(".gx-map canvas").wait_for()
    assert "1 tag page" in page.locator(".gx-says").inner_text()  # the counts are the sentence's, each beside its shape (#3085)
    assert page.locator(".gx-panel .gx-open").count() == 0  # the whole map has no green action
    page.locator(".gx-search").fill("thermal")
    page.locator(".gx-results li").first.click()
    assert "focus=knowledge%2Fheat-storage.md" in page.url
    panel = page.locator(".gx-panel")
    assert panel.locator("h2").inner_text() == "Heat storage"
    assert panel.locator(".gx-open").count() == 1
    assert panel.locator(".gx-open").get_attribute("href") == "#r=knowledge%2Fheat-storage.md"
    assert {"Mara Ostrowski", "Quinn Alder", "Cove"} <= set(panel.locator(".gx-item b").all_inner_texts())
    assert "Ellis Park" not in panel.inner_text()  # a shared word is not a link
    # The canvas draws something: the focused topic's pixels are not blank.
    assert page.evaluate("""() => { const c = document.querySelector('.gx-map canvas');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      for (let i = 3; i < d.length; i += 4) if (d[i]) return true; return false; }""")


def test_a_topic_page_is_a_record_with_cited_sentences_and_a_local_graph(page):
    page, uri = page
    for width, theme in ((1440, "light"), (390, "dark")):
        page.set_viewport_size({"width": width, "height": 900})
        page.emulate_media(color_scheme=theme)
        page.goto(uri + "#r=knowledge%2Fheat-storage.md")
        page.locator(".gx-topic h1").wait_for()
        assert page.locator(".gx-topic h1").inner_text() == "Heat storage"
        assert "REM has not written this page yet" in page.locator(".gx-topic .gx-lede").inner_text()
        rows = page.locator(".gx-link-row")
        names = page.locator(".gx-sec").first.locator(".gx-row-name a").all_inner_texts()
        assert names == ["Mara Ostrowski", "Quinn Alder", "Cove"]
        assert "thermal battery" in rows.first.locator("b").inner_text()
        assert "Mara is building a thermal battery" in rows.first.inner_text()
        assert "Ellis Park" in page.locator(".gx-sec", has_text="Maybe related").inner_text()
        assert page.locator(".gx-rail .gx-local-svg a:not(.centre)").count() == 3
        assert page.locator(".gx-local-foot a").get_attribute("href") == "#view=graph&focus=knowledge%2Fheat-storage.md"
        assert page.locator(".gx-topic .gx-open, .gx-topic .btn-act").count() == 0  # a record, not a to-do
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_person_and_project_pages_carry_a_local_graph_and_their_topics(page):
    page, uri = page
    page.goto(uri + "#r=people%2Fquinn-alder.md")
    block = page.locator(".gx-attach")
    block.wait_for()
    assert block.locator(".gx-local-svg a:not(.centre)").count() == 2
    assert block.locator(".gx-topic-line a").inner_text() == "Heat storage"
    page.goto(uri + "#r=projects%2Fcove.md")
    # The three-column record (#3470) keeps a page's place in the graph in its side column, never in the reading column.
    assert page.locator(".gx-attach").evaluate_all("nodes => nodes.length === 1 && !!nodes[0].closest('aside.page-nav')")
    assert page.locator(".gx-attach").is_visible()
    assert page.locator(".gx-attach .gx-topic-line a").inner_text() == "Heat storage"


def test_the_topic_list_and_graph_follow_the_chinese_interface(page):
    page, uri = page
    page.goto(uri + "#c=knowledge&view=entries")
    page.locator(".gx-topics").wait_for()
    assert page.locator(".gx-rows li").count() == 1
    page.locator(".settings-open").click()
    page.locator(".language-switch button[lang=zh]").click()
    page.keyboard.press("Escape")
    assert page.locator(".gx-topics h1").inner_text() == "知识"
    assert page.title() == "知识 · co rem"
    page.goto(uri + "#view=graph")
    page.locator(".gx-map canvas").wait_for()
    assert page.locator(".gx-map h1").inner_text() == "知识"
    assert page.locator(".knowledge-switch").inner_text().split() == ["知识图谱", "标签页"]


def test_with_no_topics_knowledge_says_rem_files_them_at_night(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    from connectonion.rem.reader import render
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/quinn-alder.md", "# Quinn Alder\n## Insight\n- Quinn priced heat storage. [1]\n\n## Sources\n- [1] gmail:q1 — 2026-01-12 — Quinn\n")
    path = tmp_path / "reader.html"
    path.write_text(render(root, local=True), encoding="utf-8")
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        for width in (1440, 390):
            page = browser.new_page(viewport={"width": width, "height": 900}, locale="en-US")
            page.goto(path.as_uri())
            page.locator("#nav a").first.wait_for(state="attached")  # behind a menu at 390
            # #2996: Knowledge is a rail place even before the night files an entry; it holds the graph too.
            assert page.locator('#nav > a[href="#c=knowledge"]').count() == 1
            page.goto(path.as_uri() + "#c=knowledge")
            page.locator(".gx-filed").wait_for()
            # D-60 (#2910): REM files knowledge itself on its night run; no command to copy.
            assert page.locator(".gx-filed").inner_text() == "REM files knowledge from your records on its night run."
            # #3085: nothing links yet, so the rail's Knowledge shows the entries and its switch says so.
            assert page.locator('.knowledge-switch [aria-current="page"]').all_inner_texts() == ["Tag pages"]
            assert page.locator("#main code, #main .cmd").count() == 0
            assert page.locator(".gx-topics .gx-rows").count() == 0  # no rule under an empty list
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.close()
        browser.close()


def test_the_rail_has_no_graph_entry_and_knowledge_follows_projects(page):
    """Owner, 2026-11-09: "我之前不是说了那个 graph，为什么要又有一个新的 graph 呢？" """
    page, uri = page
    labels = [text.split("\n")[0] for text in page.locator("#nav a").all_inner_texts()]
    assert "Knowledge graph" not in labels and "Tag pages" not in labels and "All" not in labels
    # #2996 made Knowledge the one place that holds the graph. #3091 put every place in one ordered rail:
    # what the notebook concluded starts with Knowledge, right after Projects, and Memory changes ends it.
    hrefs = page.locator("#nav > a").evaluate_all("links => links.map(a => a.getAttribute('href'))")
    # Keys (#3137) sits between Projects and Knowledge; Knowledge still opens the notebook's conclusions.
    assert hrefs[hrefs.index("#c=projects") + 1:hrefs.index("#c=projects") + 3] == ["#c=keys", "#c=knowledge"]
    # Activity was the team's invention (D-03): REM's run history is reached from Memory changes only.
    assert page.locator('.rail a[href="#view=activity"]').count() == 0
    if page.locator('.nav.more').is_visible():  # More holds only what the rail's height could not
        page.locator('.nav.more').click()
    page.locator('#nav a[href="#view=changes"]').click()
    activity = page.locator('#main a[href="#view=activity"]', has_text="REM activity")
    assert activity.inner_text() == "REM activity →"
    activity.click()
    page.get_by_role("heading", name="Activity", exact=True).wait_for()


def test_knowledge_switches_between_its_entries_and_the_graph(page):
    page, uri = page
    page.goto(uri + "#c=all")  # All records' old address, kept as a bookmark, opens the graph under Knowledge
    page.locator(".gx-map canvas").wait_for()
    assert page.title() == "Knowledge · co rem"
    assert page.locator('#nav a.active').get_attribute("href") == "#c=knowledge"
    switch = page.locator(".knowledge-switch")
    assert switch.locator('[aria-current="page"]').inner_text() == "Knowledge graph"
    switch.get_by_role("link", name="Tag pages").click()
    page.locator(".gx-topics .gx-rows").wait_for()
    assert page.locator(".gx-map").count() == 0
    assert page.locator('.knowledge-switch [aria-current="page"]').inner_text() == "Tag pages"
    assert page.evaluate("location.hash") == "#c=knowledge&view=entries"
    page.goto(uri + "#view=graph&focus=knowledge%2Fheat-storage.md")
    page.locator(".gx-map canvas").wait_for()
    assert page.locator('#nav a.active').get_attribute("href") == "#c=knowledge"
    assert page.locator(".gx-panel h2").inner_text() == "Heat storage"


def test_a_knowledge_entry_keeps_the_knowledge_name_in_its_crumb_and_title(page):
    page, uri = page
    page.goto(uri + "#r=knowledge%2Fheat-storage.md")
    assert page.locator(".gx-crumb").inner_text() == "Knowledge"
    page.goto(uri + "#c=knowledge&view=entries")
    assert page.locator(".gx-topics h1").inner_text() == "Knowledge"
    assert page.locator(".gx-rows li").count() == 1  # the list counts itself; no "1 tag page" heading
    assert page.title() == "Knowledge · co rem"


def test_the_map_never_draws_over_its_own_heading_tabs_or_legend(page):
    # The canvas once filled the whole map under a see-through heading: a node sat on the
    # Projects tab and another on the title. The map is drawn between the heading and the legend.
    page, uri = page
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 900 if width > 400 else 844})
        page.goto(uri + "#view=graph")
        page.locator(".gx-map canvas").wait_for()
        canvas = page.locator(".gx-map canvas").bounding_box()
        # A phone draws only the entries and what they link, so it has no filters (#3085).
        for selector in (".gx-head .knowledge-head", ".gx-bar", ".gx-says") + ((".gx-tabs",) if width > 720 else ()):
            box = page.locator(selector).bounding_box()
            assert canvas["y"] >= box["y"] + box["height"], (width, selector, canvas, box)
        if width > 720:
            for selector in (".gx-legend", ".gx-zoom"):
                box = page.locator(selector).bounding_box()
                assert canvas["y"] + canvas["height"] <= box["y"], (width, selector, canvas, box)
        # Fitted, every point sits inside the canvas it is drawn on.
        assert page.evaluate("""() => GRAPH.linked.filter(graphVisible).every(n => {
          const x = graphState.T.applyX(n.x), y = graphState.T.applyY(n.y);
          return x >= 0 && x <= graphState.W && y >= 0 && y <= graphState.H; })""", isolated_context=False)


def test_a_long_linked_page_name_wraps_on_a_phone(tmp_path, monkeypatch):
    """A linked page named by a whole question wraps in the topic's link rows on a 390px phone.

    `.gx-row-name a` was `white-space: nowrap`; a knowledge page named by a long question widened the
    page to 402px on a phone, so the phone could scroll sideways."""
    from patchright.sync_api import sync_playwright
    from connectonion.rem.reader import render
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = notebook(tmp_path / "rem")
    from connectonion.rem.files import Notebook
    long_title = "Where should a bare setup command keep its keys: the global keys file or the project's own environment file"
    Notebook(root).write("projects/keys-question.md", f"# {long_title}\n## What it is\n- It decides where heat storage settings live. [1]\n\n## Sources\n- [1] gmail:k1 — 2026-01-11 — Cove\n")
    path = tmp_path / "reader.html"
    path.write_text(render(root, local=True), encoding="utf-8")
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844}, locale="en-US")
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(path.as_uri() + "#r=knowledge%2Fheat-storage.md")
        name = page.locator(".gx-row-name a", has_text="Where should a bare setup command")
        name.first.wait_for()
        box = name.first.bounding_box()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert box["x"] + box["width"] <= 390 + 1
        browser.close()


def test_a_page_linked_to_many_draws_only_its_most_connected_and_says_so(tmp_path, monkeypatch):
    """The side drawing is a glance, not the map (#2995): past 24 neighbours it draws the 24 most connected and
    counts the rest in words. One entry of a real notebook put 91 marks, each a link, on its first screen."""
    from patchright.sync_api import sync_playwright
    from connectonion.rem.files import Notebook
    from connectonion.rem.reader import render
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = notebook(tmp_path / "rem")
    for n in range(30):
        Notebook(root).write(f"projects/barn-{n:02}.md", f"# Barn {n:02}\n## What it is\n- Barn {n:02} runs on heat storage. [1]\n\n"
                             f"## Sources\n- [1] gmail:b{n} — 2026-01-11 — Cove\n")
    path = tmp_path / "reader.html"
    path.write_text(render(root, local=True), encoding="utf-8")
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(path.as_uri() + "#r=knowledge%2Fheat-storage.md")
        local = page.locator(".gx-local").first
        local.wait_for()
        assert local.locator(".gx-local-svg a:not(.centre)").count() == 24
        assert local.locator(".gx-local-foot span").inner_text() == "33 directly linked; the 24 most connected are drawn"
        browser.close()

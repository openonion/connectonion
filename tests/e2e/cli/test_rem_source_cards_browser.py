"""#3165 deep hunt: source cards that opened empty on project pages (29/40, 32/40, 40/40 on the owner's notebook).
The live reader fetches the one original the snapshot left out; a link source offers its web page; nothing opens blank."""
import json
import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")
BASE = "http://rem.test/"
REPO = "project-source:" + "c" * 64


@pytest.fixture
def project_page(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    from connectonion.rem import reader as rem_reader
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("projects/harbour.md", "# Harbour\n\n## What it is\nHarbour reads mail into a notebook [1]. "
                         "Its release was cut on the web [2].\n\n## Sources\n- [1] " + REPO + " — 2026-10-26\n"
                         "- [2] https://github.com/example/harbour/releases/tag/v1 — 2026-10-27\n- [3] wechat:000000000003\n")
    html = rem_reader.render(root, local=True)
    asked = []

    def serve(route):
        path = route.request.url[len(BASE) - 1:].split("#")[0]
        if path.startswith("/rem/source"):
            asked.append(path)
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(
                {"excerpt": "Harbour reads mail and writes the notebook.", "truncated": False, "source": "project-source",
                 "time": "", "sender": "", "thread": "", "origin": "git:/repo/README.md"}))
        if path.startswith("/rem/"):
            return route.fulfill(status=200, body="{}", content_type="application/json")
        if path in ("/", "/index.html"):
            return route.fulfill(body=html, content_type="text/html")
        return route.abort()

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", reduced_motion="reduce")
        page = context.new_page()
        context.route("http*://**/*", serve)
        page.goto(BASE + "#r=projects%2Fharbour.md")
        page.locator(".deep-sources").wait_for()
        yield page, asked
        browser.close()


@pytest.mark.parametrize("width", [1440, 390])
def test_a_source_the_snapshot_left_out_is_fetched_when_its_card_opens(project_page, width):
    page, asked = project_page
    page.set_viewport_size({"width": width, "height": 900 if width > 400 else 844})
    # rem.test is not loopback, so the reader starts at Public only (#2840), which keeps original excerpts out of
    # sight; this test is about fetching the original, so it reads at this computer's default, Cover sensitive.
    page.evaluate(f"() => {{ REM.live = true; delete REM.source_context['{REPO}']; setPrivacy('cover', {{save: false}}); }}", isolated_context=False)
    title = page.locator(".deep-sources li#src-1 .src-title")
    assert not __import__("re").match(r"^[0-9a-f]{16,}", title.inner_text()), title.inner_text()  # never a hash as a name
    title.click()
    panel = page.locator("#evidence-panel")
    panel.get_by_text("Harbour reads mail and writes the notebook.").wait_for(timeout=5000)
    assert len(asked) == 1 and "isn't in this snapshot" not in panel.inner_text()
    if os.environ.get("REM_PR_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["REM_PR_SHOTS"], f"cards-fetched-{width}.png"))
    page.keyboard.press("Escape")
    page.locator(".deep-sources li#src-1 .src-title").click()  # asked once: the second open reads what came back
    panel.get_by_text("Harbour reads mail and writes the notebook.").wait_for()
    assert len(asked) == 1


def test_a_link_source_without_a_copy_offers_its_web_page(project_page):
    page, asked = project_page
    page.evaluate("() => { REM.live = true; for (const k of Object.keys(REM.source_context || {})) if (k.startsWith('https:')) delete REM.source_context[k]; }",
                  isolated_context=False)
    page.route("**/rem/source?**", lambda route: route.fulfill(status=404, body="not found"))
    page.locator(".deep-sources li#src-2 .src-title").click()
    panel = page.locator("#evidence-panel")
    link = panel.get_by_role("link", name="Open the web page ↗")
    link.wait_for(timeout=5000)
    assert link.get_attribute("href") == "https://github.com/example/harbour/releases/tag/v1"
    assert "REM kept this link" in panel.inner_text()
    if os.environ.get("REM_PR_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["REM_PR_SHOTS"], "cards-weblink-1440.png"))


def test_a_profile_cards_sources_can_be_opened_by_touch(tmp_path, monkeypatch):
    """Hover-only sources were unreachable on a phone: a touch device shows them and one tap opens the card."""
    from patchright.sync_api import sync_playwright
    from connectonion.rem import reader as rem_reader
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/wren-hale.md", "# Wren Hale\n\n## Facts\n- Email: wren@example.test [1]\n- Phone: +61 400 000 000 [1]\n\n"
                         "## Who they are\nWren plans the venue [1].\n\n## Sources\n- [1] gmail:18f0aa11bb22cc33\n")
    path = tmp_path / "reader.html"
    path.write_text(rem_reader.render(root, local=True))
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True).new_page()
        page.goto(path.as_uri() + "#r=people%2Fwren-hale.md")
        cite = page.locator(".person-head .pcard .pc-row .cite").first
        cite.wait_for()
        box = cite.bounding_box()
        assert box and box["width"] >= 24 and box["height"] >= 32 and cite.evaluate("n => getComputedStyle(n).opacity") != "0"
        cite.tap()
        page.locator("#evidence-panel").wait_for(state="visible")
        browser.close()


def _live_chat(page, width=390):
    page.set_viewport_size({"width": width, "height": 844})
    page.evaluate("() => { REM.live = true; setPrivacy('cover', {save:false}); }", isolated_context=False)
    return page.locator(".deep-sources li#src-3 .src-title")


@pytest.mark.parametrize("width", [390, 1280])
def test_interrupted_chat_recovers_without_another_tap(project_page, width):
    page, _ = project_page
    title = _live_chat(page, width)
    reads = []

    def reply(route):
        reads.append(route.request.url)
        if len(reads) == 1:
            return route.fulfill(status=503, body="")
        route.fulfill(json={"source": "wechat", "sender": "Ada", "excerpt": "See you at three."})

    page.route("**/rem/source?**", reply)
    title.click()
    panel = page.locator("#evidence-panel")
    if os.environ.get("REM_PR_SHOTS"):
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(os.environ["REM_PR_SHOTS"], f"interrupt-{width}.png"))
    panel.locator(".wechat-history [aria-current]").wait_for(timeout=4000)
    assert "See you at three." in panel.inner_text()
    if os.environ.get("REM_PR_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["REM_PR_SHOTS"], f"restored-{width}.png"))
    page.keyboard.press("Escape")
    title.click()
    assert "See you at three." in panel.inner_text()
    assert len(reads) == 2


def test_denied_source_does_not_claim_data_loss_or_retry(project_page):
    page, _ = project_page
    title = _live_chat(page)
    reads = []

    def deny(route):
        reads.append(route.request.url)
        route.fulfill(status=403, body="")

    page.route("**/rem/source?**", deny)
    title.click()
    page.locator("#evidence-panel").get_by_text("Access to this original is restricted.").wait_for(timeout=2000)
    page.wait_for_timeout(1000)
    assert len(reads) == 1


def test_closed_source_stops_recovery_and_can_be_reopened(project_page):
    page, _ = project_page
    title = _live_chat(page)
    reads = []

    def reply(route):
        reads.append(route.request.url)
        if len(reads) == 1:
            return route.abort()
        route.fulfill(json={"source": "wechat", "sender": "Ada", "excerpt": "Ready again."})

    page.route("**/rem/source?**", reply)
    title.click()
    panel = page.locator("#evidence-panel")
    panel.locator("[role=status]").filter(has_text="Reconnecting").wait_for(timeout=3000)
    panel.locator(".evidence-close").click()
    page.wait_for_timeout(1000)
    assert len(reads) == 1 and not panel.is_visible()
    title.click()
    panel.get_by_text("Ready again.").wait_for(timeout=3000)
    assert len(reads) == 2


def test_missing_original_is_terminal_for_this_open_only(project_page):
    page, _ = project_page
    title = _live_chat(page)
    reads = []

    def reply(route):
        reads.append(route.request.url)
        if len(reads) == 1:
            return route.fulfill(status=404, body="")
        route.fulfill(json={"source": "wechat", "sender": "Ada", "excerpt": "Newly available."})

    page.route("**/rem/source?**", reply)
    title.click()
    panel = page.locator("#evidence-panel")
    panel.get_by_text("REM did not keep a copy of this source.").wait_for(timeout=3000)
    page.wait_for_timeout(1000)
    assert len(reads) == 1
    page.keyboard.press("Escape")
    title.click()
    panel.get_by_text("Newly available.").wait_for(timeout=3000)
    assert len(reads) == 2


@pytest.mark.parametrize("width", [390, 1280])
def test_release_close_as_chat_arrives(project_page, width):
    page, _ = project_page
    title = _live_chat(page, width)
    inflight = []
    page.route("**/rem/source?**", lambda route: inflight.append(route))
    title.click()
    panel = page.locator("#evidence-panel")
    close = panel.locator(".evidence-close")
    box = close.bounding_box()
    page.mouse.move(box["x"] + 8, box["y"] + box["height"] - 8)
    page.mouse.down()
    assert len(inflight) == 1
    inflight[0].fulfill(json={"source": "wechat", "sender": "Ada", "excerpt": "See you at three."})
    panel.locator(".wechat-history [aria-current]").wait_for(timeout=3000)
    restored = close.bounding_box()
    page.mouse.up()
    assert abs(restored["y"] - box["y"]) <= 1
    assert not panel.is_visible()


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("scenario", ["recover", "close", "deny", "reverse", "late"])
def test_wechat_window_recovers_in_place(project_page, width, scenario):
    from urllib.parse import parse_qs, urlsplit

    page, _ = project_page
    title = _live_chat(page, width)
    reads, held = [], []

    def message(n):
        return {"id": f"wechat:{n:012x}", "source": "wechat", "sender": "Ada",
                "thread": "wechat:" + "a" * 64, "excerpt": f"Review note {n}"}

    def reply(route):
        query = parse_qs(urlsplit(route.request.url).query)
        if "view" not in query:
            return route.fulfill(json=message(3))
        side = query.get("side", ["initial"])[0]
        reads.append(side)
        if scenario == "late":
            held.append(route)
            return
        if scenario == "deny":
            return route.fulfill(status=403, body="")
        if reads.count(side) == 1:
            return route.fulfill(status=503, body="")
        # Put the quote in the middle, away from both automatic paging thresholds.
        initial = [*range(4, 16), 3, *range(16, 28)]
        numbers = {"initial": initial, "after": range(28, 31), "before": range(90, 93)}[side]
        route.fulfill(json={"messages": [message(n) for n in numbers],
                            "before": scenario == "reverse" and side == "initial",
                            "after": side == "initial"})

    page.route("**/rem/source?**", reply)
    title.click()
    panel = page.locator("#evidence-panel")
    current = panel.locator(".wechat-history [aria-current]")
    current.wait_for(timeout=3000)
    assert current.inner_text().endswith("Review note 3")
    status = panel.locator(".evidence-top")
    if scenario == "late":
        page.wait_for_function("() => document.querySelector('.wechat-history [aria-current]')")
        assert held
        page.locator(".evidence-close").click()
        held[0].fulfill(json={"messages": [message(3), message(4)]})
        page.wait_for_timeout(150)
        assert not panel.is_visible() and panel.locator("article").count() <= 1
        return
    if scenario == "deny":
        status.get_by_text("Access to more messages is restricted.").wait_for(timeout=2000)
        page.wait_for_timeout(950)
        assert reads == ["initial"] and current.is_visible()
    else:
        status.get_by_text("Connection interrupted. Reconnecting…").wait_for(timeout=2000)
    if scenario in ("close", "deny"):
        page.locator(".evidence-close").click()
        page.wait_for_timeout(950)
        assert reads == ["initial"] and not panel.is_visible()
        return
    rows = panel.locator(".wechat-history article")
    rows.nth(24).wait_for(timeout=3500)
    panel.evaluate("p=>p.scrollTop=p.scrollHeight")
    if scenario == "reverse":
        status.get_by_text("Connection interrupted. Reconnecting…").wait_for(timeout=2000)
        panel.evaluate("p=>p.scrollTop=0")
        first = panel.locator('article[data-message="wechat:000000000004"]')
        top = first.bounding_box()["y"]
        rows.nth(30).wait_for(timeout=5000)
        assert abs(first.bounding_box()["y"] - top) < 2
        assert reads == ["initial", "initial", "after", "after", "before", "before"]
        assert current.count() == 1 and rows.count() == 31
        return
    rows.nth(27).wait_for(timeout=3500)
    assert reads == ["initial", "initial", "after", "after"]
    assert rows.count() == 28 and current.count() == 1
    assert "Saved messages" in status.inner_text()


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("public", [False, True])
def test_wechat_quote_return_updates_the_same_row(project_page, width, public):
    page, _ = project_page
    title = _live_chat(page, width)
    row = page.locator(".deep-sources #src-3")
    requests = []

    def source(route):
        requests.append(route.request.url)
        route.fulfill(json={"source": "wechat", "sender": "Ada", "excerpt": "Meet at the studio."})

    page.route("**/rem/source?**", source)
    title.click()
    page.locator(".wechat-history [aria-current]").wait_for()
    page.locator(".evidence-close").click()
    assert title.evaluate("n => document.activeElement === n")
    if public:
        page.evaluate("setPrivacy('public', {save:false})", isolated_context=False)
        assert "Meet at" not in row.inner_text()
        assert "Ada" not in row.inner_text()
        assert "Ada" not in row.locator(".cite").get_attribute("title")
        assert "Ada" not in row.locator(".cite").get_attribute("aria-label")
        assert "ada" not in row.evaluate("n => n.search", isolated_context=False)
        assert "Meet at" not in row.text_content()
        page.evaluate("setPrivacy('all', {save:false})", isolated_context=False)
        assert "Meet at the studio." in title.inner_text()
    else:
        assert "Meet at the studio." in title.inner_text()
        assert "Ada" in title.inner_text()
        assert "not in this snapshot" not in row.locator(".cite").get_attribute("aria-label")
        assert not row.locator(".src-cited").is_visible()
        assert title.bounding_box()["height"] >= 44
        title.click()
        page.locator(".wechat-history [aria-current]").wait_for()
    assert len(requests) == 1


@pytest.mark.parametrize("late", [True, False])
def test_public_wechat_filter_ignores_private_notes_and_late_replies(project_page, late):
    page, _ = project_page
    title = _live_chat(page)
    page.evaluate("""() => {
      const r = byPath("projects/harbour.md");
      r.text = r.text.replace("wechat:000000000003", "wechat:000000000003 — ConfidentialStudio");
      for (let i = 4; i <= 23; i++) r.text += "\\n- [" + i + "] wechat:" + String(i).padStart(12, "0");
      drawKeepingView(true);
    }""", isolated_context=False)
    assert "ConfidentialStudio" in title.inner_text()
    held = []
    page.route("**/rem/source?**", lambda route: held.append(route))
    with page.expect_request("**/rem/source?**"):
        title.click()
    message = {"source": "wechat", "sender": "Ada", "excerpt": "Meet at the studio."}
    if not late:
        held[0].fulfill(json=message)
        page.locator(".wechat-history [aria-current]").wait_for()
        page.keyboard.press("Escape")
    page.evaluate("setPrivacy('public',{save:false})", isolated_context=False)
    if late:
        held[0].fulfill(json=message)
        page.wait_for_timeout(200)
        assert not page.locator("#evidence-panel").is_visible()
        assert not page.evaluate("Boolean(REM.source_context['wechat:000000000003'])", isolated_context=False)
    row = page.locator(".deep-sources #src-3")
    assert "ConfidentialStudio" not in row.inner_text()
    assert "Meet at" not in page.locator("body").inner_text()
    assert "Ada" not in row.locator(".cite").get_attribute("aria-label")
    field = page.locator(".deep-sources input")
    for needle in ("ConfidentialStudio", "Ada", "Meet at"):
        field.fill(needle)
        assert field.input_value() == needle
        assert not row.is_visible()
    field.fill("WeChat")
    assert row.is_visible()


@pytest.mark.parametrize("cached", [False, True])
def test_wechat_public_reopen_does_not_read_a_private_original(project_page, cached):
    page, _ = project_page
    title = _live_chat(page)
    reads = []

    def source(route):
        reads.append(route.request.url)
        route.fulfill(json={"source": "wechat", "sender": "Ada", "excerpt": "Meet at the studio."})

    page.route("**/rem/source?**", source)
    if cached:
        title.click()
        page.locator(".wechat-history [aria-current]").wait_for()
        page.keyboard.press("Escape")
    page.evaluate("setPrivacy('public',{save:false})", isolated_context=False)
    title.click()
    page.wait_for_timeout(300)
    panel = page.locator("#evidence-panel")
    assert len(reads) == int(cached)
    assert "Meet at" not in panel.text_content()
    assert "Ada" not in panel.text_content()
    assert "hidden" in panel.inner_text()
    page.keyboard.press("Escape")
    page.evaluate("setPrivacy('all',{save:false})", isolated_context=False)
    title.click()
    page.locator(".wechat-history [aria-current]").wait_for(timeout=4000)
    assert len(reads) == 1


@pytest.mark.parametrize("width", [390, 1280])
def test_passages_removes_wechat_subject_from_citation(project_page, width):
    page, _ = project_page
    title = _live_chat(page, width)
    page.evaluate("""() => {
      REM.source_context["wechat:000000000003"] = {
        source:"wechat", subject:"SecretStudio",sender:"Ada",excerpt:"PrivateMessage",
        time:"2026-12-20T03:00:00Z"
      };
      setPrivacy("all", {save:false});
      drawKeepingView(true);
    }""", isolated_context=False)
    assert "PrivateMessage" in title.inner_text()
    row = page.locator(".deep-sources li#src-3")
    for scope in ("passages", "public"):
        page.evaluate("level=>setPrivacy(level,{save:false})", scope, isolated_context=False)
        visible = row.evaluate("li=>[li.outerHTML,li.search].join(' ')", isolated_context=False)
        assert "WeChat" in visible
        for secret in ("SecretStudio", "PrivateMessage", "Ada", "000000000003"):
            assert secret.lower() not in visible.lower()
    page.evaluate("setPrivacy('all',{save:false})", isolated_context=False)
    assert "PrivateMessage" in title.inner_text()

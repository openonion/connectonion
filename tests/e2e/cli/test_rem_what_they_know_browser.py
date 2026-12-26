"""A person page says what they know from the owner, read-only, from the flow record (#3547).

The flow record is derived from the outbox and the drafts (connectonion/rem/flows.py). Here an invented notebook
(tests/fixtures/rem_reader_notebook.py) gets one reply the owner sent from its draft and one REM sent on its own;
the page lists both, newest first, in sentences that say who sent it and how. A person told nothing has no section.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fixtures"))

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

BASE = "http://rem.test/"
MARA, TOMAS = "people/mara-ostrowski.md", "people/tomas-reyes.md"


def _sent(root):
    from rem_reader_notebook import build
    from connectonion.rem.files import state_path, write_json
    build(root, datetime(2026, 10, 1, 12, tzinfo=timezone.utc))
    draft = {"version": "v1", "provider": "outlook", "to": "mara@fernhill.example", "status": "sent"}
    write_json(state_path(root, f"drafts/{'a' * 32}.json"), {**draft, "id": "a" * 32, "subject": "Re: Pilot usage export",
               "body": "Thanks Mara, the export is attached.", "sent_at": "2026-09-20T09:00:00+00:00"})
    write_json(state_path(root, f"drafts/{'b' * 32}.json"), {**draft, "id": "b" * 32, "subject": "Re: Training dates",
               "body": "The second session works on Tuesday.", "sent_at": "2026-09-28T09:00:00+00:00"})
    item = {"id": "reply:" + "c" * 32, "kind": "reply", "draft_id": "b" * 32, "keys": ["projects/harbour.md\nTraining dates"],
            "title": "Mara asked for training dates", "subject": "Re: Training dates", "to": "mara@fernhill.example",
            "provider": "outlook", "body": "The second session works on Tuesday.", "status": "sent", "by": "rem",
            "release_at": "2026-09-28T09:00:00+00:00"}
    write_json(state_path(root, "approvals.json"), {item["id"]: item})
    return root


@pytest.fixture
def reader(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    from connectonion.rem import reader as rem_reader
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    html = rem_reader.render(_sent(tmp_path / "rem"), local=True)
    errors = []

    def serve(route):
        path = route.request.url[len(BASE) - 1:].split("#")[0]
        if path.startswith("/rem/"):
            return route.fulfill(status=200, body=json.dumps({}), content_type="application/json")
        if path in ("/", "/index.html"):
            return route.fulfill(body=html, content_type="text/html")
        return route.abort()

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", reduced_motion="reduce")
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        context.route("http*://**/*", serve)
        page.goto(BASE)
        page.locator("#main .count-line .count").wait_for()

        def open_page(record, width=1440, language="en"):
            page.set_viewport_size({"width": width, "height": 900})
            page.evaluate("""([hash, language]) => { setInterfaceLanguage(language); location.hash = hash; render(); }""",
                          ["r=" + record.replace("/", "%2F"), language], isolated_context=False)
            page.locator("#main h1").first.wait_for()
            return page

        yield open_page
        browser.close()
    assert not errors, errors


@pytest.mark.parametrize("width", [1440, 390])
def test_a_person_page_says_what_they_know_from_me_newest_first(reader, width):
    page = reader(MARA, width)
    section = page.locator("#what-they-know")
    assert section.locator("h2").inner_text() == "What they know from me"
    rows = section.locator("li")
    assert rows.count() == 2
    assert rows.nth(0).inner_text().replace("\n", " ").endswith("REM wrote to them by Outlook, on its own: Re: Training dates")
    assert rows.nth(1).inner_text().replace("\n", " ").endswith("You wrote to them by Outlook: Re: Pilot usage export")
    # The reply belongs to a project's thread: its title links there. A reply on her own thread is plain words.
    assert rows.nth(0).locator("a").get_attribute("href") == "#r=projects%2Fharbour.md"
    assert rows.nth(1).locator("a").count() == 0
    # A record, not a queue: no count, no badge, no button.
    assert section.locator("button, .chip, .badge, .kind-badge, .wt .end").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)


def test_the_section_speaks_chinese_without_assuming_a_gender(reader):
    page = reader(MARA, language="zh")
    assert page.locator("#what-they-know h2").inner_text() == "对方从我这里知道的"
    # A full-width colon carries its own space: no second one before the subject.
    assert "REM 自己通过 Outlook 写给对方：Re: Training dates" in page.locator("#what-they-know li").first.inner_text()


def test_a_person_told_nothing_has_no_section(reader):
    page = reader(TOMAS)
    assert page.locator("#main .person-head").count() == 1
    assert page.locator("#what-they-know").count() == 0

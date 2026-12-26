"""Route Chrome actions to the authenticated Host handler on an isolated notebook."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from connectonion.rem import approvals, bots, drafts, reader, service, task_questions, task_records
from tests.unit.test_rem_live_reader import call, host  # noqa: F401
from tests.unit.test_rem_proactive import mail_thread

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem_knowledge_place_browser import browser  # noqa: E402,F401

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1", reason="requires Chrome")


@pytest.mark.parametrize("width", [390, 1280])
def test_review_email_from_a_bot_and_undo_before_delivery(host, browser, monkeypatch, width):
    root = host.root
    bots.provision(root)
    mail_thread(root)
    row = drafts.queue(root)[0]
    drafts.promote(root, {**row, "body": "Please see attached.", "sources": ["gmail:one"], "channel": "mail"})
    task = task_records.create(root, "Review the pilot")["id"]
    task_records.append(root, task, "owner", "hand", bot="bots/correspondence")
    task_records.ask(root, task, "bots/correspondence", "Send the reviewed plan?",
                     from_="bot-correspondence", draft_id=row["id"])
    host.routes.update(ensure_bot_owner=lambda sid: True, bot_turn=Mock(), bot_storage={}, bot_registry={})
    monkeypatch.setattr(reader, "owner_changed", Mock())
    client = Mock()
    client.reply.return_value = "accepted"
    monkeypatch.setattr(drafts, "mail_client", lambda *args, **kwargs: client)
    data = reader.snapshot(root, local=True)
    html = reader._page(data, live=True)
    errors, confirmations = [], []

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/rem":
            return route.fulfill(body=html, content_type="text/html")
        if path == "/rem/data.json":
            return route.fulfill(json=reader._detail_data(data, data))
        if path == "/rem/connections":
            return route.fulfill(json=data["connections"])
        if route.request.method != "POST":
            return route.fulfill(json={})
        status, _, body = pool.submit(call, host.routes, "POST", path, body=route.request.post_data.encode(),
                                      cookie=f"co_rem={host.token}").result()
        return route.fulfill(status=status, body=body, content_type="application/json")

    def review():
        form.locator(".btn-act").click()
        dialog = page.locator(".mail-confirm")
        confirmations.append(dialog.inner_text())
        assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
        dialog.get_by_role("button", name="Confirm send").click()

    # The ASGI test harness owns its event loop. Keep it separate from the browser loop.
    with ThreadPoolExecutor(max_workers=1) as pool:
        page = browser.new_page(viewport={"width": width, "height": 844}, locale="en-US")
        page.set_default_timeout(8000)
        page.route("**/*", serve)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8123/rem#r=bots%2Fcorrespondence")
        form = page.locator(".mail-review").first
        form.locator("input[type=file]").set_input_files(dict(name="notes.txt", mimeType="text/plain", buffer=b"abc"))
        form.locator("[aria-label=Bcc]").fill("bcc@example.test")
        page.goto("http://127.0.0.1:8123/rem#r=bots%2Fcode")
        page.locator(".bot-chat").wait_for()
        page.goto("http://127.0.0.1:8123/rem#r=bots%2Fcorrespondence")
        assert form.locator("[aria-label=Bcc]").input_value() == "bcc@example.test"
        form.locator(".btn-act").click()
        page.locator(".mail-confirm").wait_for()
        page.keyboard.press("Escape")
        review()
        form.get_by_text("Undo", exact=True).click()
        review()
        form.get_by_text("Undo", exact=True).wait_for()
        assert page.evaluate("document.body.scrollWidth <= innerWidth")
        page.close()

    assert not errors
    assert len(confirmations) == 2
    for value in ["fern@example.test", "team@example.test", "bcc@example.test", "notes.txt"]:
        assert all(value in message for message in confirmations)
    assert not client.reply.called and task_questions.pending(root)
    assert approvals.release(root, at=service.now() + timedelta(minutes=11))[0]["status"] == "sent"
    assert client.reply.call_count == 1 and client.reply.call_args.kwargs["bcc"] == "bcc@example.test"
    assert task_records.read(root, task)["status"] == "done"

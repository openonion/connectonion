"""A flow the policy stopped is a row in Today's one approve list, answered there (#3542).

The notebook is the one tests/unit/test_rem_policy_sends.py builds: Fern asked for a pilot review, REM prepared a
reply it would have sent by itself, and her policy opened nothing, so the reply is held back by one question. A
second question is not the owner's to answer: what goes to Bram needs Quinn's yes first. /rem/approve is answered
by the functions the Host calls (approvals.approve, approvals.decline), and the mail client is a recorder.
"""

import json
import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CO_REM_BROWSER_TEST") != "1",
                                reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome")

BASE = "http://rem.test/"
TOPMOST = """() => { const sheet = document.getElementById("approval-sheet"), box = sheet.getBoundingClientRect(), inset = 4;
  return [[box.left + inset, box.top + inset], [box.right - inset, box.top + inset], [box.left + inset, box.bottom - inset],
          [box.right - inset, box.bottom - inset]].every(([x, y]) => sheet.contains(document.elementFromPoint(x, y))); }"""


def asked(root, monkeypatch):
    """One ask that holds Fern's reply and is the owner's; one about Bram that waits on Quinn. Returns the mail recorder."""
    from connectonion.network.trust import flow, nodes
    from connectonion.rem import approvals
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    from tests.unit.test_rem_policy_sends import _daytime, prepared, with_policy
    prepare(root)
    monkeypatch.setattr("connectonion.rem.daily._clients", lambda sources: {})
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    _daytime(root, monkeypatch)
    row, client = prepared(root, monkeypatch)
    book = Notebook(root)
    book.write("people/quinn.md", "# Quinn Alder\n\n## Facts\n- Email: quinn@example.test\n")
    book.write("people/bram.md", "# Bram Okafor\n\n## Facts\n- Email: bram@example.test\n")
    (root / "people/bram.policy.md").write_text("---\nkind: person\n---\n", encoding="utf-8")
    nodes.set_topic(root, "people/bram", "Quinn's contract", ["contract"], "ask", by="people/quinn")
    with_policy(root)
    approvals.send_direct(root, row["id"])
    flow.should_flow(root, [{"title": "Quinn's contract terms", "tags": ["contract"], "level": "personal"}], ["people/bram"], "gmail")
    return client


@pytest.fixture
def today(tmp_path, monkeypatch, rem_clock):
    from patchright.sync_api import sync_playwright
    from connectonion.rem import approvals, reader as rem_reader
    root, errors = tmp_path / "rem", []
    client = asked(root, monkeypatch)

    def serve(route):
        path = route.request.url[len(BASE) - 1:].split("#")[0]
        if path == "/rem/approve":
            body = json.loads(route.request.post_data)
            reply = approvals.decline(root, body["ids"]) if body.get("action") == "decline" else approvals.approve(root, body["ids"], bodies=body.get("bodies"))
            return route.fulfill(status=200, body=json.dumps(reply), content_type="application/json")
        if path.startswith("/rem/"):
            return route.fulfill(status=200, body=json.dumps({}), content_type="application/json")
        if path in ("/", "/index.html"):
            return route.fulfill(body=rem_reader.render(root, local=True), content_type="text/html")
        return route.abort()

    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US", reduced_motion="reduce")
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        context.route("http*://**/*", serve)

        def open_sheet(width=1440, language="en"):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(BASE)
            page.locator("#main").wait_for()
            page.evaluate("""(language) => { REM.live = true; setInterfaceLanguage(language); location.hash = ""; render(); }""", language, isolated_context=False)
            page.locator("#approve-all").click()
            page.locator("#approval-sheet").wait_for()
            return page

        open_sheet.root, open_sheet.client, open_sheet.page = root, client, page
        yield open_sheet
        browser.close()
    assert not errors, errors


def row(page, name):
    return page.locator("#approval-sheet .flow-row", has=page.locator("strong", has_text=name))


@pytest.mark.parametrize("width", [1440, 390])
def test_today_says_what_was_stopped_for_whom_and_by_which_line(today, width):
    page = today.page
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(BASE)
    page.locator("#main").wait_for()
    page.evaluate("""() => { REM.live = true; render(); }""", isolated_context=False)
    # Today itself is drawn, with a worded way in: a kind the page did not know must never blank it.
    assert page.locator("#approve-all").inner_text() == "2 to decide before they go"
    # A notebook with no owner page has no face in the rail, and nothing prints the word for a missing value.
    assert page.evaluate("""() => { const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), bad = [];
        while (walk.nextNode()) if (walk.currentNode.nodeValue.trim() === "undefined" && walk.currentNode.parentElement.checkVisibility()) bad.push(walk.currentNode.parentElement.id || walk.currentNode.parentElement.className);
        return bad; }""", isolated_context=False) == []
    page.locator("#approve-all").click()
    assert page.locator("#approval-title").inner_text() == "2 to decide before they go"
    fern, bram = row(page, "Fern Vale"), row(page, "Bram Okafor")
    # What goes to whom leads; the reason is its own line, a sentence with her name and no node id or code.
    assert fern.locator(".approval-subject").inner_text() == "“Re: Pilot review” would go to Fern Vale."
    assert fern.locator(".flow-why").inner_text() == "You have not yet said this can be discussed with Fern Vale."
    assert bram.locator(".flow-why").inner_text() == "This is Quinn Alder's to release; it needs their yes."
    assert "people/" not in page.locator("#approval-sheet").inner_text()
    assert fern.locator("button").all_inner_texts() == ["Approve", "Don't send"]
    assert fern.locator(".flow-expires").inner_text().startswith("Unanswered, it is not sent after ")
    assert bram.locator(".kind-badge").inner_text() == "Waiting for Quinn Alder to agree"
    assert bram.locator(".flow-request").inner_text() == "May I share “Quinn's contract terms” with Bram Okafor?"
    assert bram.locator(".flow-acts button").all_inner_texts() == ["They agreed", "They did not agree"]
    # A question is never swept into a batch: no tick box, and no Confirm when there is nothing else.
    assert page.locator("#approval-sheet input[type=checkbox]").count() == 0 and page.locator("#approval-confirm").count() == 0
    assert page.evaluate(TOPMOST, isolated_context=False)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth", isolated_context=False)


def test_approve_releases_the_held_reply_into_the_usual_hold_and_the_item_leaves(today):
    from connectonion.network.trust import flow
    from connectonion.rem import approvals
    page = today()
    row(page, "Fern Vale").get_by_role("button", name="Approve").click()
    page.locator("#approval-sheet .flow-row .approval-result", has_text="Held for 10 minutes").wait_for()
    assert [ask["to"] for ask in flow.pending(today.root)] == [["people/bram"]]
    assert [item["status"] for item in approvals.pending(today.root) if item["kind"] == "reply"] == ["held"]
    today.client.reply.assert_not_called()   # inside the hold; Undo still stops it
    page.locator("#approval-sheet header button", has_text="Close").click()
    page.locator("#approval-sheet").wait_for(state="detached")
    assert page.locator("#approve-all").inner_text() == "1 to decide before it goes"


def test_dont_send_withholds_it_and_records_the_no(today):
    from connectonion.network.trust import record
    from connectonion.rem import approvals
    page = today()
    row(page, "Fern Vale").get_by_role("button", name="Don't send").click()
    page.locator("#approval-sheet .flow-row .approval-result", has_text="Not sent").wait_for()
    answer = [entry for entry in record.rows(today.root) if entry["flow"] == "answer"][-1]
    assert (answer["outcome"], answer["decided_by"]) == ("deny", "owner")
    assert [item for item in approvals.pending(today.root) if item.get("status") == "held"] == []
    today.client.reply.assert_not_called()
    assert today().locator("#approval-sheet .flow-row").count() == 1   # a fresh page: only Bram's is left


def test_the_other_persons_answer_is_recorded_as_theirs(today):
    from connectonion.network.trust import record
    page = today()
    row(page, "Bram Okafor").get_by_role("button", name="They agreed").click()
    page.locator("#approval-sheet .flow-row .approval-result", has_text="Marked done").wait_for()
    answer = [entry for entry in record.rows(today.root) if entry["flow"] == "answer"][-1]
    assert (answer["outcome"], answer["decided_by"]) == ("allow", "people/quinn")


def test_the_rows_speak_chinese(today):
    page = today(language="zh")
    assert page.locator("#approval-title").inner_text() == "2 件发出前等你决定"
    fern, bram = row(page, "Fern Vale"), row(page, "Bram Okafor")
    assert fern.locator(".approval-subject").inner_text() == "「Re: Pilot review」要发给 Fern Vale。"
    assert fern.locator(".flow-why").inner_text() == "你还没说过可以和 Fern Vale 聊这个。"
    assert bram.locator(".flow-why").inner_text() == "这是 Quinn Alder 的事，要对方同意。"
    assert bram.locator(".flow-request").inner_text() == "我可以把「Quinn's contract terms」告诉 Bram Okafor 吗？"
    assert fern.locator("button").all_inner_texts() == ["批准", "不发"]
    assert bram.locator(".kind-badge").inner_text() == "等 Quinn Alder 同意"
    assert bram.locator(".flow-acts button").all_inner_texts() == ["对方同意了", "对方不同意"]

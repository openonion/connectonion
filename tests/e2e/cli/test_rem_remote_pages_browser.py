"""The remote reader opens a page it was sent without, by asking its Host (#3699).

O Chat shows the remote page in a sandboxed frame with no network. The page carries
metadata only; opening a session or a person posts `oo-rem-query` to the parent,
which asks the Host and posts `oo-rem-result` back. Here the parent is a test page
that answers through the Host's own `page_record`, so the reader's whole path --
list, click, "Opening this page…", the page drawn from the answer -- runs in Chrome.
"""

import json

import pytest

from connectonion.rem import reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook

from .test_rem_open_snapshot_browser import _chrome, _sync_playwright

PARENT = """<!doctype html><meta charset="utf-8"><body style="margin:0">
<iframe id="rem" sandbox="allow-scripts allow-popups" style="width:100vw;height:100vh;border:0"></iframe>
<script>
const frame = document.getElementById('rem');
window.asked = [];
window.addEventListener('message', async event => {
  if (event.source !== frame.contentWindow || event.data?.type !== 'oo-rem-query') return;
  window.asked.push(event.data.params);
  const answer = await window.answerAsHost(JSON.stringify(event.data.params));
  frame.contentWindow.postMessage({ type: 'oo-rem-result', id: event.data.id, ...JSON.parse(answer) }, '*');
});
</script>"""


def _notebook(root):
    prepare(root)
    book = Notebook(root)
    book.write("sessions/budget-review.md",
               "# Budget review\n\n## Facts\n- Agent: Codex\n- Session: s-1\n- Status: ended\n\n"
               "## What you typed\n### 09:00\n> Check the quarterly budget against the ledger.\n"
               "### 09:05\n> Now write the summary for the finance channel.\n")
    book.write("people/ada-lovelace.md",
               "# Ada Lovelace\n\n## Facts\n- Email: ada@example.org\n\n"
               "## Notes\nWrote the first published algorithm for the Analytical Engine.\n")
    assert reader.refresh(root, ("remote", "full"))


def test_the_remote_reader_fetches_a_page_from_its_host_when_it_opens(tmp_path):
    sync_playwright = _sync_playwright()
    root = tmp_path / "rem"
    _notebook(root)
    html, _ = reader.cached_page(root, reader.REMOTE_PAGE)
    assert "Wrote the first published algorithm" not in html, "the body must not travel with the page"

    def ask_host(params):
        try:
            return json.dumps({"ok": True, "result": reader.page_record(root, json.loads(params)["record"])})
        except Exception as error:  # the Host's own answer for a failed query
            return json.dumps({"ok": False, "error": str(error)})

    with sync_playwright() as api:
        browser = _chrome(api)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.expose_function("answerAsHost", ask_host)
            parent = tmp_path / "o-chat.html"
            parent.write_text(PARENT, encoding="utf-8")
            page.goto(parent.as_uri())
            page.eval_on_selector("#rem", "(frame, html) => { frame.srcdoc = html }", html)
            frame = page.frame_locator("#rem")

            frame.locator("body").evaluate("() => { location.hash = '#r=people/ada-lovelace.md' }")
            frame.get_by_text("Wrote the first published algorithm").first.wait_for(timeout=20_000)

            frame.locator("body").evaluate("() => { location.hash = '#r=sessions/budget-review.md' }")
            frame.get_by_text("Now write the summary for the finance channel").first.wait_for(timeout=20_000)

            asked = page.evaluate("window.asked")
            assert {"op": "page", "record": "people/ada-lovelace.md"} in asked
            assert {"op": "page", "record": "sessions/budget-review.md"} in asked

            # A page already fetched is not asked for again.
            frame.locator("body").evaluate("() => { location.hash = '#r=people/ada-lovelace.md' }")
            frame.get_by_text("Wrote the first published algorithm").first.wait_for(timeout=10_000)
            assert page.evaluate("window.asked").count({"op": "page", "record": "people/ada-lovelace.md"}) == 1
        finally:
            browser.close()


def test_a_page_the_host_cannot_open_says_so_with_a_retry(tmp_path):
    sync_playwright = _sync_playwright()
    root = tmp_path / "rem"
    _notebook(root)
    html, _ = reader.cached_page(root, reader.REMOTE_PAGE)
    with sync_playwright() as api:
        browser = _chrome(api)
        try:
            page = browser.new_page()
            page.expose_function("answerAsHost", lambda params: json.dumps({"ok": False, "error": "The Host is offline"}))
            parent = tmp_path / "o-chat.html"
            parent.write_text(PARENT, encoding="utf-8")
            page.goto(parent.as_uri())
            page.eval_on_selector("#rem", "(frame, html) => { frame.srcdoc = html }", html)
            frame = page.frame_locator("#rem")
            frame.locator("body").evaluate("() => { location.hash = '#r=people/ada-lovelace.md' }")
            frame.get_by_role("alert").get_by_text("The Host is offline").wait_for(timeout=20_000)
            assert frame.get_by_role("button", name="Try again").is_visible()
        finally:
            browser.close()

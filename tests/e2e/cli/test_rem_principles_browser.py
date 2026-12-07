"""Principles as a place (#3588), in a real browser: one caveat for the place, each entry dated by what it rests on.

Opt in with CO_REM_BROWSER_TEST=1; needs installed Chrome. The notebook is invented.
"""

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("CO_REM_BROWSER_TEST") != "1",
    reason="opt in with CO_REM_BROWSER_TEST=1; requires installed Chrome",
)

INFERRED = "principles/measure-the-behaviour.md"
STATED = "principles/ship-previews.md"
PAGES = {
    INFERRED: """# Measure the behaviour

Pattern: three times the reported answer disagreed with what the system did.

Drawn from:
- [Trigger choice](../decisions/trigger-choice.md): the calendar said it was scheduled.
- [Receipts are written by the job](../decisions/receipts.md): the schedule said it ran.
- [Login is read from the credential](../decisions/login.md): the status said signed in.

Reach for it when a check would otherwise be "the API says it is fine".
""",
    STATED: "# Ship previews without asking\n\n“From now on, just ship the preview.” [1]\n\n## Sources\n- [1] codex:s9:4 — owner, 2025-11-20\n",
    "decisions/trigger-choice.md": "# Trigger choice\n\nA tick. “Use the interval tick.” [1]\n\n## Why\nThe calendar never fired.\n\n"
                                   "## Sources\n- [1] codex:s1:12 — owner, 2025-09-03\n",
    "decisions/receipts.md": "# Receipts are written by the job\n\nThe job writes it. “Write a receipt.” [1]\n\n## Why\nA schedule is a promise.\n\n"
                             "## Sources\n- [1] codex:s3:7 — owner, 2025-10-14\n",
    "decisions/login.md": "# Login is read from the credential\n\nRead the file. “Read the credential.” [1]\n\n## Why\nThe status lied.\n\n"
                          "## Sources\n- [1] codex:s4:2 — owner, 2025-12-01\n",
    "decisions/unrelated.md": "# Keep Markdown\n\nMarkdown. “Keep Markdown.” [1]\n\n## Why\nIt can be read.\n\n## Sources\n- [1] codex:s5:1 — owner, 2025-08-01\n",
}


@pytest.fixture
def page(tmp_path, monkeypatch):
    from patchright.sync_api import sync_playwright
    from connectonion.rem.config import prepare
    from connectonion.rem.files import Notebook
    from connectonion.rem.reader import render
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    prepare(tmp_path / "rem")
    for record, text in PAGES.items():
        Notebook(tmp_path / "rem").write(record, text)
    path = tmp_path / "reader.html"
    path.write_text(render(tmp_path / "rem", local=True), encoding="utf-8")
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("http*://**/*", lambda route: route.abort())
        page.goto(path.as_uri())
        yield page, path.as_uri()
        browser.close()
        assert not errors, errors


def show(page, uri, fragment, wait):
    page.goto("about:blank")
    page.goto(uri + fragment)
    page.locator(wait).first.wait_for()


def test_the_place_says_the_caveat_once_and_each_row_says_what_it_rests_on(page):
    page, uri = page
    show(page, uri, "#c=principles", "#main .place-card")  # the place is cards since #3095
    note = page.locator("#main .principles-note")
    assert note.count() == 1
    assert note.inner_text() == ("REM read 4 decisions. 1 reason came back in three or more of them: inferred from what you decided, "
                                 "not a rule you declared. 1 you said yourself.")
    cards = {card.locator(".place-sentence a").inner_text(): card for card in page.locator("#main .place-card").all()}
    inferred, stated = cards["Measure the behaviour"], cards["Ship previews without asking"]
    # The standing line is the record page's own: how many decisions, then the dates in the decisions' own evidence;
    # never the day the file was written.
    assert inferred.locator(".place-from-n").inner_text().startswith("From 3 decisions") and "last seen Dec 1" in inferred.locator(".place-from-n").inner_text()
    assert stated.locator(".place-from-n").inner_text().startswith("You said this yourself · Nov 20")
    assert "Pattern:" not in page.locator("#main").inner_text()


def test_a_principle_page_is_dated_by_its_decisions_and_opens_with_the_reason(page):
    page, uri = page
    show(page, uri, "#r=" + INFERRED.replace("/", "%2F"), ".entry h1")
    meta = page.locator(".entry .entry-meta").inner_text()
    assert meta.startswith("From 3 decisions · first seen Sep 3") and "last seen Dec 1" in meta and "Updated" not in meta
    first = page.locator(".entry .entry-text p").first.inner_text()
    assert first.startswith("Three times the reported answer")
    assert page.locator(".entry .entry-drawn li").count() == 3
    show(page, uri, "#r=" + STATED.replace("/", "%2F"), ".entry h1")
    assert page.locator(".entry .entry-meta").inner_text().startswith("You said this yourself · Nov 20")


def test_in_chinese_the_decisions_a_principle_names_read_by_their_chinese_titles(page):
    page, uri = page
    show(page, uri, "#c=principles", "#main .place-card")
    page.evaluate("""() => { byPath("decisions/trigger-choice.md").translations = { zh: "# 触发方式的选择\\n\\n用心跳。" };
      setInterfaceLanguage("zh"); location.hash = "#r=principles%2Fmeasure-the-behaviour.md"; render(); }""", isolated_context=False)
    page.locator(".entry .entry-drawn li").first.wait_for()
    links = page.locator(".entry .entry-drawn li a").all_inner_texts()
    # The one with a Chinese title reads in Chinese; one not translated yet keeps the words it was written with.
    assert links == ["触发方式的选择", "Receipts are written by the job", "Login is read from the credential"]
    assert page.locator(".entry .entry-meta").inner_text().startswith("出自 3 项决定")

"""The page `co rem open` prints loads in a real browser (#1828).

`co rem open` once printed chat.openonion.ai/<address>/wiki, a route O Chat did
not serve, and every test passed: they checked the string the CLI printed, never
whether a browser could show it. This one runs the default command on a tmp
notebook, opens the file:// page it names in headless Chrome, and uses it the
way a reader would. It skips, saying why, where no browser can be launched.
"""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connectonion.cli.main import app
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook


def _chrome(api):
    """Installed Chrome first (what the reader is opened in), then the bundled Chromium."""
    for channel in ("chrome", None):
        try:
            return api.chromium.launch(channel=channel, headless=True) if channel else \
                api.chromium.launch(headless=True)
        except Exception as error:  # not installed here: try the next, then skip
            reason = f"{type(error).__name__}: {str(error).splitlines()[0]}"
    pytest.skip(f"no Chrome or Chromium can be launched here ({reason})")


def _sync_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        try:
            from patchright.sync_api import sync_playwright
        except ImportError:
            pytest.skip("neither playwright nor patchright is installed")
    return sync_playwright


def test_default_open_page_loads_navigates_and_goes_back(tmp_path, monkeypatch):
    sync_playwright = _sync_playwright()
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    Notebook(root).write("people/alice.md", "# Alice\n\nWorks on Project Aurora.\n")
    Notebook(root).write("projects/aurora.md", "# Aurora\n\nA synthetic project.\n")

    result = CliRunner().invoke(app, ["rem", "--root", str(root), "--json", "open", "--no-launch"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    assert data["link"].startswith("file://") and Path(data["page"]).is_file()

    errors, console = [], []
    with sync_playwright() as api:
        browser = _chrome(api)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda msg: console.append(msg.text) if msg.type == "error" else None)
            page.route("http://**/*", lambda route: route.abort())
            page.route("https://**/*", lambda route: route.abort())
            page.goto(data["link"])
            home = page.locator("#main .home-brief")
            home.locator(".home-heading h1").wait_for()
            assert home.locator(".home-waiting a[href='#view=open']").is_visible()
            home_url = page.url
            # People lives in Memory since the rail became three places (#3669): two clicks, as the issue promises.
            page.locator("#nav a[href='#view=memory']").click()
            page.locator("#main .hub a[href='#c=people']").click()
            page.locator(".r4-people h1").wait_for()
            assert page.evaluate("location.hash") == "#c=people"
            assert "Alice" in page.locator("#main").inner_text()
            page.go_back()
            page.locator("#main .hub").wait_for()  # back to Memory, then back to the day
            page.go_back()
            home.locator(".home-heading h1").wait_for()
            assert page.url == home_url
            assert home.locator(".home-waiting a[href='#view=open']").is_visible()
            assert not errors, errors
            assert not console, console
        finally:
            browser.close()


def test_a_mapped_page_leads_with_what_is_known(tmp_path, monkeypatch):
    """A page the mapper just built is mostly "Unknown — not investigated yet".
    The reader once printed every one of those lines, so each page opened on
    what the assistant does not know (#1836). Known facts come first; the
    empty headings are counted once, beside the background queue status."""
    sync_playwright = _sync_playwright()
    monkeypatch.setattr("connectonion.rem.service.mail_available", lambda kind: False)
    root = tmp_path / "rem"
    prepare(root)
    notebook = Notebook(root)
    notebook.stub_person("people/quiet.md", "Quiet Person", handles=["quiet@example.com"])
    notebook.write("people/known.md", "# Known Person\n\nRuns the Aurora pilot with us.\n\n"
                   "## History\n- Observed mail count: 3; first: 2026-09-01; last: 2026-09-20.\n")
    # #1974: an investigated lead dates the last contact, and lists rank by that date, not the file's mtime.
    notebook.write("people/recent.md", "# Recent Person\n\nThe user's pilot client; owes the SOW [1]. "
                   "Last contact: 2026-09-10 [1].\n\n## Contact\n- Email: r@example.com\n")

    result = CliRunner().invoke(app, ["rem", "--root", str(root), "--json", "open", "--no-launch"])
    link = json.loads(result.stdout)["data"]["link"]
    with sync_playwright() as api:
        browser = _chrome(api)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(link + "#r=people/quiet.md")
            page.get_by_role("heading", name="Quiet Person").wait_for()
            text = page.locator("#main").inner_text()
            assert "Unknown" not in text
            status = page.locator('.missing.primary .lead')
            assert status.inner_text() == 'Page pending — background updates off'
            assert status.is_visible()
            assert status.evaluate('e => e.getBoundingClientRect().top >= 0 && e.getBoundingClientRect().bottom <= innerHeight')
            # #3104: the full memory opens by itself, even on a page only mapped so far; when all it held were the
            # facts the profile card already says, it is not drawn at all (#3131).
            note = page.locator('details.deep-note')
            assert page.locator('.factlist').count() == 0
            assert note.count() == 0 or note.get_attribute('open') is not None
            assert page.locator('.missing.primary .names').inner_text() == '8 sections will be written when it is investigated.'
            assert page.locator('.missing.primary button, .missing.primary code').count() == 0

            page.goto(link + "#c=people")
            page.locator(".r4-people h1").wait_for()
            # People opens on its table (#2991); without mail statistics the page's own activity orders it.
            titles = page.locator(".people-table tbody td.c-name a").all_inner_texts()
            assert titles.index("Known Person") < titles.index("Recent Person") < titles.index("Quiet Person")
        finally:
            browser.close()

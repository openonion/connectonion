"""An offline Home opens the selected request even when two people share a project."""

from pathlib import Path

from connectonion.rem import reader as rem_reader
from connectonion.rem.config import prepare
from connectonion.rem.files import Notebook

from test_rem_ui_truth_rc33 import _open_rendered


def _two_asks_one_topic(root: Path) -> None:
    """Two people have distinct requests about the same project."""
    prepare(root)
    book = Notebook(root)
    book.stub_project("projects/atlas.md", "Atlas rollout", [])
    book.write("people/ines.md", "# Ines Halvorsen\n\n## Open threads\n"
               "- Ines asked the user to sign off the Atlas rollout plan by Friday.\n\n"
               "## Sources\n- [1] outlook:fixture-ines — 2026-11-22\n")
    book.write("people/tomas.md", "# Tomás Reyes\n\n## Open threads\n"
               "- Tomás asked the user to approve the Atlas rollout budget.\n\n"
               "## Sources\n- [1] outlook:fixture-tomas — 2026-11-22\n")


def test_opening_a_row_that_shares_a_topic_keeps_the_page_and_opens_its_thread(tmp_path, monkeypatch):
    from datetime import date
    monkeypatch.setattr("connectonion.rem.today.notebook_today", lambda root: date(2026, 12, 1))
    root = tmp_path / "rem"
    _two_asks_one_topic(root)
    html_path = tmp_path / "reader.html"
    html_path.write_text(rem_reader.render(root, local=True), encoding="utf-8")

    pw, browser, page = _open_rendered(html_path, 1440, 900)
    try:
        page.goto(page.url + "#view=today")
        page.locator(".home-brief").wait_for()
        rows = page.locator(".home-waiting .waiting-row")
        assert rows.count() == 2
        first = rows.first.locator(".waiting-subject")
        item = first.get_attribute("href")
        title = first.inner_text()
        first.click()
        assert page.locator(".bau-detail .bau-ptitle").inner_text() == title
        assert page.evaluate("location.hash") == item
        assert page.locator(".bau-detail .bau-cta").is_visible()
        page.go_back()
        assert rows.count() == 2
    finally:
        browser.close()
        pw.stop()

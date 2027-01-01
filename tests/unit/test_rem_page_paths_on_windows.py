"""A page's name uses /, and so does every path co rem builds from it, on Windows too."""

from pathlib import Path, PureWindowsPath

import pytest

from connectonion.rem import bots, muse, page_runs, page_versions, tasks, tidy
from connectonion.rem.files import Notebook, write_json


def as_on_windows(path):
    """Path() there: a relative one prints with backslashes. The notebook's own folder stays real."""
    return Path(path) if Path(path).is_absolute() else PureWindowsPath(path)


@pytest.mark.parametrize("module, build, expected", [
    (page_runs, lambda root: page_runs.receipt_path(root, "people/ada.md"), "page-runs/people/ada.json"),
    (page_versions, lambda root: page_versions._path(root, "previous", "people/ada.md"), "previous/people/ada.json"),
    (muse, lambda root: muse.ledger_dir(root, "skills/catalog/ada.md"), "enrich/skills/catalog/ada"),
])
def test_the_state_of_a_page_is_found(module, build, expected, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "Path", as_on_windows)
    assert build(tmp_path) == tmp_path / ".state" / expected


def test_a_moved_page_keeps_its_links_in_a_nested_folder(tmp_path, monkeypatch):
    book = Notebook(tmp_path)
    index = tmp_path / "skills" / "catalog" / "index.md"
    index.parent.mkdir(parents=True)
    index.write_text("# Skills\n\n[Ada](./ada.md)\n", encoding="utf-8")
    monkeypatch.setattr(tidy, "Path", as_on_windows)
    tidy._moved_links(book, "skills/catalog/ada.md", "notes/ada.md")
    assert "[Ada](../../notes/ada.md)" in index.read_text(encoding="utf-8")


def test_an_older_bot_reply_is_still_read(tmp_path, monkeypatch):
    class Folder(type(Path())):
        def relative_to(self, *other):
            return PureWindowsPath(super().relative_to(*other))

    folder = Folder(tmp_path / ".state" / "tasks" / "do-1")
    folder.mkdir(parents=True)
    write_json(folder / "receipt.json", {"bot": "bots/helper", "result": "completed", "finished_at": "2026-12-01T00:00:00+00:00"})
    (folder / "result.md").write_text("Done.", encoding="utf-8")
    monkeypatch.setattr(tasks, "directory", lambda root, receipt_id: folder)
    assert [reply["content"] for _, reply in bots._legacy_replies(tmp_path, "bots/helper", "1")] == ["Done."]

r"""A project in D:\Projects is read like one in /home (#2482), in WSL and on Windows itself."""
import hashlib
import json
import re

import pytest

from connectonion.rem import source

WINDOWS = r"D:\Projects\Atlas"


@pytest.fixture
def wsl(monkeypatch, tmp_path):
    """D:\\ is tmp_path/d, as wslpath would answer."""
    def local_path(value):
        if not re.match(r"[A-Za-z]:[\\/]", value):
            return value
        return str(tmp_path / value[0].lower() / value[3:].replace("\\", "/"))
    from connectonion.rem import investigate, page_review, scan
    for module in (source, investigate, page_review, scan):
        monkeypatch.setattr(module, "local_path", local_path)
    folder = tmp_path / "d/Projects/Atlas"
    folder.mkdir(parents=True)
    return folder


def _row(cwd):
    return {"type": "user", "sessionId": "s1", "cwd": cwd, "entrypoint": "cli",
            "timestamp": "2026-12-01T10:00:00Z", "message": {"role": "user", "content": "Ship the reader."}}


def test_a_claude_code_session_from_windows_belongs_to_the_folder_wsl_sees(wsl):
    row = _row(WINDOWS)
    assert source._claude_meta(row)["cwd"] == str(wsl)
    assert source._claude_message(row, source.timestamp("2026-11-01T00:00:00Z"))["cwd"] == str(wsl)


def test_a_file_cited_by_its_windows_path_is_read(wsl):
    from connectonion.rem.project_pages import live_file_snapshot
    (wsl / "README.md").write_text("A local project.\n")
    digest = hashlib.sha256((wsl / "README.md").read_bytes()).hexdigest()
    page = f"# Atlas\n\n## Paths\n- {WINDOWS}\n\n## Sources\n"
    assert live_file_snapshot(page, f"file:{WINDOWS}\\README.md@{digest}")["text"] == "A local project.\n"


def test_a_file_outside_the_project_is_named_as_that(wsl):
    from connectonion.rem.project_pages import outside_project
    (wsl / "README.md").write_text("in\n")
    (wsl.parent / "other.md").write_text("out\n")
    page = f"# Atlas\n\n## Paths\n- {WINDOWS}\n\n## Sources\n"
    assert outside_project(page, "file:D:\\Projects\\other.md@" + "0" * 64)
    assert not outside_project(page, f"file:{WINDOWS}\\README.md@" + "0" * 64)
    assert not outside_project(page, "file:D:\\Projects\\gone.md@" + "0" * 64)


def test_a_worktree_made_on_windows_leads_home(wsl):
    from connectonion.rem.scan import main_checkout
    (wsl / ".git").mkdir()
    worktree = wsl.parent / "atlas-fix"
    worktree.mkdir()
    (worktree / ".git").write_text("gitdir: D:/Projects/Atlas/.git/worktrees/atlas-fix\n")
    assert main_checkout(str(worktree)) == str(wsl)


def test_a_removed_claude_worktree_says_its_home_in_windows_spelling():
    from connectonion.rem.scan import main_checkout
    assert main_checkout(WINDOWS + r"\.claude\worktrees\agent-1") == WINDOWS
    assert main_checkout(WINDOWS + r"\.claude\worktrees\agent-1\docs") == WINDOWS + r"\docs"


def test_windows_keeps_its_own_paths_on_the_page(monkeypatch):
    """No wslpath: this is Windows itself, where D:\\ is the folder's own name."""
    from connectonion.rem import investigate
    from connectonion.rem.map import _listed_paths
    monkeypatch.setattr(source.shutil, "which", lambda name: None)
    source.local_path.cache_clear()
    page = f"# Atlas\n\n## Paths\n- {WINDOWS}\n- `D:\\Old\\Atlas` — recorded folder\n- Sessions: 3\n\n## Sources\n"
    assert investigate.project_paths(page) == [WINDOWS, r"D:\Old\Atlas"]
    assert _listed_paths(page) == [WINDOWS, r"D:\Old\Atlas"]
    source.local_path.cache_clear()


def test_merging_two_pages_keeps_the_windows_folder():
    from connectonion.rem.merge import _merged
    page = "# Atlas\n\n## Paths\n- {}\n- Sessions: 3\n\n## Sources\n- (none yet)\n"
    merged, _ = _merged(page.format("/srv/atlas"), page.format(WINDOWS))
    assert f"- /srv/atlas\n- {WINDOWS}\n- Sessions: 3" in merged


@pytest.mark.parametrize("cited", [
    r"file:C:\Users\me\.claude\projects\d--atlas\s1.jsonl", r"file:C:\Users\me\.codex\sessions\2026\s1.jsonl"])
def test_an_assistants_own_folders_stay_off_limits_in_windows_spelling(cited):
    from connectonion.rem.page_review import PRIVATE_STORE
    assert PRIVATE_STORE.search(cited)


def test_a_shared_project_view_hides_a_windows_folder():
    from connectonion.rem.project_data import _shared_repository
    shown = _shared_repository({"verification": [{"command": ["git", "-C", WINDOWS], "error": f"not found: {WINDOWS}"}]})
    assert "Projects" not in json.dumps(shown)

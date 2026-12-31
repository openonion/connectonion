"""Preview-bound writes in synthetic vaults; no registry, model, or real notes."""

import os
import sys
from hashlib import sha256

import pytest

from connectonion.useful_tools import obsidian as api
from tests.unit.test_obsidian import isolated_home  # noqa: F401


WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="Windows file rules")


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "Vault"
    (root / "Course").mkdir(parents=True)
    (root / "Private").mkdir()
    (root / "Course/A.md").write_bytes(b"---\r\ntags: [demo]\r\n---\r\nOriginal")
    return root


def apply(change, vault, path, content, *, folders=("Course",)):
    preview = change(vault, path, content, folders=folders)
    return change(vault, path, content, folders=folders, yes=True, expect=preview["expect"])


def test_create_preview_and_confirmation(vault):
    preview = api.create_note(vault, "Course/New.md", "# 中文\n", folders=["Course"])
    assert preview["preview"] is True
    assert not (vault / "Course/New.md").exists()
    result = api.create_note(vault, "Course/New.md", "# 中文\n", folders=["Course"],
                             yes=True, expect=preview["expect"])
    assert result["preview"] is False
    assert (vault / "Course/New.md").read_bytes() == "# 中文\n".encode()
    assert result["sha256"] == sha256("# 中文\n".encode()).hexdigest()


def test_create_never_overwrites_and_does_not_make_directories(vault):
    original = (vault / "Course/A.md").read_bytes()
    with pytest.raises(api.ObsidianError, match="already exists"):
        api.create_note(vault, "Course/A.md", "replace", folders=["Course"])
    with pytest.raises(api.ObsidianError):
        api.create_note(vault, "Course/Missing/New.md", "new", folders=["Course"])
    assert (vault / "Course/A.md").read_bytes() == original
    assert not (vault / "Course/Missing").exists()


def test_append_preserves_frontmatter_and_crlf_and_used_token_fails(vault):
    note = vault / "Course/A.md"
    before = note.read_bytes()
    preview = api.append_note(vault, "Course/A.md", "Added", folders=["Course"])
    assert note.read_bytes() == before
    api.append_note(vault, "Course/A.md", "Added", folders=["Course"], yes=True, expect=preview["expect"])
    assert note.read_bytes() == before + b"\r\nAdded"
    with pytest.raises(api.ObsidianError, match="preview"):
        api.append_note(vault, "Course/A.md", "Added", folders=["Course"], yes=True, expect=preview["expect"])
    assert note.read_bytes() == before + b"\r\nAdded"


@pytest.mark.parametrize("original,content,expected", [(b"", "", b""), (b"a\n", "b", b"a\nb"),
                                                      (b"a", "b", b"a\nb"), (b"a", "", b"a")])
def test_append_newlines_and_empty_input(vault, original, content, expected):
    note = vault / "Course/A.md"
    note.write_bytes(original)
    inode = note.stat().st_ino
    result = apply(api.append_note, vault, "Course/A.md", content)
    assert note.read_bytes() == expected
    assert result["changed"] == bool(content)
    if not content:
        assert note.stat().st_ino == inode


def test_empty_create_is_allowed(vault):
    apply(api.create_note, vault, "Course/Empty.md", "")
    assert (vault / "Course/Empty.md").read_bytes() == b""


@pytest.mark.parametrize("path", ["../outside.md", "/tmp/out.md", "C:/out.md", "Course/../out.md",
                                  "Course\\out.md", "Course/out.txt", "Private/out.md", "Course/a\n.md",
                                  ".obsidian/x.md", ".trash/x.md", ".git/x.md"])
def test_unsafe_paths_are_rejected_without_creating_files(vault, path):
    before = set(vault.rglob("*"))
    with pytest.raises(ValueError):
        api.create_note(vault, path, "new", folders=["Course"])
    assert set(vault.rglob("*")) == before


def test_symlink_and_hardlink_append_are_refused(vault, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("private")
    (vault / "Course/link.md").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        api.append_note(vault, "Course/link.md", "new", folders=["Course"])
    os.link(outside, vault / "Course/hard.md")
    with pytest.raises(api.ObsidianError, match="hard link"):
        api.append_note(vault, "Course/hard.md", "new", folders=["Course"])
    assert outside.read_text() == "private"


def test_symlink_parent_is_refused(vault):
    (vault / "Course/alias").symlink_to(vault / "Private", target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        api.create_note(vault, "Course/alias/A.md", "new", folders=["Course"])
    assert not (vault / "Private/A.md").exists()


@pytest.mark.parametrize("change", [api.create_note, api.append_note])
def test_confirmation_is_required(change, vault):
    with pytest.raises(ValueError, match="expect"):
        change(vault, "Course/New.md", "new", folders=["Course"], yes=True)
    with pytest.raises(ValueError, match="expect"):
        change(vault, "Course/New.md", "new", folders=["Course"], expect="0" * 64)


@pytest.mark.parametrize("alteration", ["content", "path", "scope", "vault", "file"])
def test_preview_is_bound_to_target_scope_content_and_version(vault, tmp_path, alteration):
    path, content, folders, root = "Course/A.md", "Added", ["Course"], vault
    preview = api.append_note(root, path, content, folders=folders)
    (vault / "Course/B.md").write_bytes((vault / path).read_bytes())
    if alteration == "content":
        content = "Other"
    elif alteration == "path":
        path = "Course/B.md"
    elif alteration == "scope":
        folders = ["."]
    elif alteration == "vault":
        root = tmp_path / "Second"
        (root / "Course").mkdir(parents=True)
        (root / path).write_bytes((vault / path).read_bytes())
    else:
        (vault / path).write_text("Edited elsewhere")
    before = (root / path).read_bytes()
    with pytest.raises(api.ObsidianError, match="preview"):
        api.append_note(root, path, content, folders=folders, yes=True, expect=preview["expect"])
    assert (root / path).read_bytes() == before


def test_create_rejects_replaced_parent_after_preview(vault):
    preview = api.create_note(vault, "Course/New.md", "new", folders=["Course"])
    (vault / "Course").rename(vault / "Old")
    (vault / "Course").mkdir()
    with pytest.raises(api.ObsidianError, match="preview"):
        api.create_note(vault, "Course/New.md", "new", folders=["Course"], yes=True, expect=preview["expect"])
    assert not (vault / "Course/New.md").exists()


def test_failed_staging_preserves_original_and_cleans_temp(vault, monkeypatch):
    note = vault / "Course/A.md"
    before = note.read_bytes()
    preview = api.append_note(vault, "Course/A.md", "more", folders=["Course"])
    def fail_fsync(fd):
        raise OSError("simulated disk failure")
    monkeypatch.setattr(api.os, "fsync", fail_fsync)
    with pytest.raises(api.ObsidianError):
        api.append_note(vault, "Course/A.md", "more", folders=["Course"], yes=True, expect=preview["expect"])
    assert note.read_bytes() == before
    assert sorted(p.name for p in note.parent.iterdir()) == ["A.md"]


def test_append_missing_invalid_utf8_and_readonly_fail(vault):
    with pytest.raises(api.ObsidianError, match="never creates"):
        api.append_note(vault, "Course/Missing.md", "x", folders=["Course"])
    note = vault / "Course/A.md"
    note.write_bytes(b"\xff")
    with pytest.raises(api.ObsidianError):
        api.append_note(vault, "Course/A.md", "x", folders=["Course"])
    assert note.read_bytes() == b"\xff"
    note.chmod(0o444)
    with pytest.raises(api.ObsidianError, match="read-only"):
        api.append_note(vault, "Course/A.md", "x", folders=["Course"])


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps only the read-only bit")
def test_append_preserves_mode(vault):
    note = vault / "Course/A.md"
    note.chmod(0o640)
    apply(api.append_note, vault, "Course/A.md", "x")
    assert note.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("operation,path", [("create", "Course/New.md"), ("append", "Course/A.md")])
def test_editor_change_during_staging_is_preserved(vault, monkeypatch, operation, path):
    change = api.create_note if operation == "create" else api.append_note
    preview = change(vault, path, "CLI text", folders=["Course"])
    def edit_during_flush(fd):
        (vault / path).write_text("Editor text\n")
    monkeypatch.setattr(api.os, "fsync", edit_during_flush)
    with pytest.raises(api.ObsidianError):
        change(vault, path, "CLI text", folders=["Course"], yes=True, expect=preview["expect"])
    assert (vault / path).read_text() == "Editor text\n"
    assert not list((vault / "Course").glob(".co-note-*.tmp"))


def test_write_never_indexes_or_reads_sibling_notes(vault, monkeypatch):
    (vault / "Private/Broken.md").write_bytes(b"\xff")
    def forbidden(*args, **kwargs):
        pytest.fail("a single write must not index or parse other notes")
    monkeypatch.setattr(api, "_build_scope_index", forbidden)
    monkeypatch.setattr(api, "_load_scope_notes", forbidden)
    apply(api.create_note, vault, "Course/New.md", "New")
    apply(api.append_note, vault, "Course/A.md", "Added")
    assert (vault / "Private/Broken.md").read_bytes() == b"\xff"


def test_parent_replaced_while_staging_is_not_written(vault, monkeypatch):
    preview = api.create_note(vault, "Course/New.md", "new", folders=["Course"])
    def swap_during_flush(fd):
        (vault / "Course").rename(vault / "Old")
        (vault / "Course").mkdir()
    monkeypatch.setattr(api.os, "fsync", swap_during_flush)
    with pytest.raises(api.ObsidianError):
        api.create_note(vault, "Course/New.md", "new", folders=["Course"], yes=True, expect=preview["expect"])
    assert not (vault / "Course/New.md").exists()
    assert not (vault / "Old/New.md").exists()
    assert not list((vault / "Old").glob(".co-note-*.tmp"))


def test_busy_directory_refuses_without_writing(vault):
    preview = api.create_note(vault, "Course/New.md", "new", folders=["Course"])
    with api._locked_directory(vault / "Course", "create"):
        with pytest.raises(api.ObsidianError, match="Another CLI write"):
            api.create_note(vault, "Course/New.md", "new", folders=["Course"], yes=True, expect=preview["expect"])
    assert sorted(p.name for p in (vault / "Course").iterdir()) == ["A.md"]


@WINDOWS
def test_windows_streams_and_invalid_names_are_refused(vault):
    for name in ("A.md:x.md", "a?.md", "a|b.md"):
        with pytest.raises(ValueError, match="Windows note names"):
            api.create_note(vault, f"Course/{name}", "new", folders=["Course"])
    assert sorted(p.name for p in (vault / "Course").iterdir()) == ["A.md"]


@WINDOWS
def test_windows_change_keeps_the_spelling_of_the_name(vault):
    apply(api.append_note, vault, "Course/a.md", "Added")
    assert [p.name for p in (vault / "Course").iterdir()] == ["A.md"]
    assert (vault / "Course/A.md").read_bytes().endswith(b"Original\r\nAdded")


@WINDOWS
def test_windows_junction_is_refused(vault):
    import _winapi
    _winapi.CreateJunction(str(vault / "Private"), str(vault / "Course/alias"))
    with pytest.raises(ValueError):
        api.create_note(vault, "Course/alias/A.md", "new", folders=["Course"])
    assert not (vault / "Private/A.md").exists()


@WINDOWS
def test_windows_folder_cannot_move_while_it_is_locked(vault):
    with api._locked_directory(vault / "Course", "create"):
        with pytest.raises(PermissionError):
            (vault / "Course").rename(vault / "Old")
    assert sorted(p.name for p in (vault / "Course").iterdir()) == ["A.md"]


@WINDOWS
def test_windows_note_held_open_elsewhere_is_left_alone(vault):
    note = vault / "Course/A.md"
    before = note.read_bytes()
    preview = api.append_note(vault, "Course/A.md", "Added", folders=["Course"])
    with note.open("rb"):
        with pytest.raises(api.ObsidianError):
            api.append_note(vault, "Course/A.md", "Added", folders=["Course"], yes=True, expect=preview["expect"])
    assert note.read_bytes() == before
    assert [p.name for p in note.parent.iterdir()] == ["A.md"]


def replace(vault, old, content, **extra):
    return api.replace_in_note(vault, "Course/A.md", old, content, folders=["Course"], **extra)


def test_replace_changes_one_passage_and_no_other_byte(vault):
    note = vault / "Course/A.md"
    before = "---\r\ntags: [demo]\r\n---\r\nDue 周五.\r\nKeep\t this \n".encode()
    note.write_bytes(before)
    preview = replace(vault, "Due 周五", "Due 周一")
    assert note.read_bytes() == before
    assert (preview["old"], preview["content"]) == ("Due 周五", "Due 周一")
    replace(vault, "Due 周五", "Due 周一", yes=True, expect=preview["expect"])
    assert note.read_bytes() == before.replace("周五".encode(), "周一".encode())


def test_an_empty_replacement_removes_the_passage(vault):
    preview = replace(vault, "Original", "")
    replace(vault, "Original", "", yes=True, expect=preview["expect"])
    assert (vault / "Course/A.md").read_bytes().endswith(b"---\r\n")


@pytest.mark.parametrize("body,old,said", [(b"one", "two", "does not contain"), (b"a b a", "a", "more than once"),
                                           (b"aaa", "aa", "more than once")])
def test_replace_never_guesses_the_place(vault, body, old, said):
    (vault / "Course/A.md").write_bytes(body)
    with pytest.raises(api.ObsidianError, match=said):
        replace(vault, old, "x")
    assert (vault / "Course/A.md").read_bytes() == body


@pytest.mark.parametrize("old", ["", "two\nlines", "a\ttab"])
def test_replace_needs_text_within_one_line(vault, old):
    with pytest.raises(ValueError, match="one line"):
        replace(vault, old, "x")


def test_a_confirmation_does_not_cover_another_passage(vault):
    (vault / "Course/A.md").write_bytes(b"one two")
    token = replace(vault, "one", "x")["expect"]
    with pytest.raises(api.ObsidianError, match="preview again"):
        replace(vault, "two", "x", yes=True, expect=token)
    assert (vault / "Course/A.md").read_bytes() == b"one two"


def test_replace_never_creates_a_note(vault):
    with pytest.raises(api.ObsidianError, match="replace never creates"):
        api.replace_in_note(vault, "Course/None.md", "a", "b", folders=["Course"])

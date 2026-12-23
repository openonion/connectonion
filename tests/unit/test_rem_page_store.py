"""People and project pages live in notebook.db; their Markdown files are read-only copies (#3662)."""
import logging
import os
import shutil
import sqlite3
import stat

import pytest

from connectonion.rem import page_store, store, task_db, task_records
from connectonion.rem.files import Notebook, RemError, maintenance_lock, state_path

ADA, LIN, KILN = "people/ada.md", "people/lin.md", "projects/kiln.md"


def _settle(root):
    """What every command that writes does first."""
    with maintenance_lock(root):
        pass


@pytest.fixture
def old(tmp_path):
    """A notebook as 1.9.8 leaves it: pages are files."""
    for folder in ("people", "projects"):
        (tmp_path / folder).mkdir()
    (tmp_path / ADA).write_bytes("# Ada 林\n\n- Email: ada@kiln.example\n".encode())
    (tmp_path / LIN).write_bytes(b"# Lin\r\n\r\nMet in May.\r\n")
    (tmp_path / "people/lin.policy.md").write_text("autonomy: ask\n")
    (tmp_path / KILN).write_text("# Kiln\n")
    (tmp_path / "orgs").mkdir()
    (tmp_path / "orgs/kiln.md").write_text("# Kiln Pty\n")
    for index, record in enumerate((ADA, LIN)):
        os.utime(tmp_path / record, ns=(0, 1_700_000_000_000_000_000 + index))
    return tmp_path


def _files(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.glob("*/*.md"))}


def test_the_first_lock_moves_every_page_and_changes_no_file(old):
    book, files = Notebook(old), _files(old)
    before = {record: (book.read(record), book.stamp(record)[:2]) for record in (ADA, LIN, KILN)}
    assert not page_store.stored(book.root, "people")
    _settle(old)
    assert all(page_store.stored(book.root, record) for record in before) and not page_store.stored(book.root, "orgs")
    assert _files(old) == files
    assert {record: (book.read(record), book.stamp(record)) for record in before} == before
    assert book.list("people") == [ADA, LIN] and book.list("projects") == [KILN]   # a policy file is not a page
    assert not stat.S_IMODE((old / ADA).stat().st_mode) & 0o222    # a copy, so an editor says so
    assert stat.S_IMODE((old / "people/lin.policy.md").stat().st_mode) & 0o200
    assert not task_db.active(old)                                 # Tasks move only when asked


def test_moving_does_not_make_the_index_build_again(old):
    store.refresh(old)
    _settle(old)
    assert store.refresh(old)["rebuilt"] == []
    Notebook(old).write(ADA, "# Ada\n\nNew.\n")
    assert store.refresh(old)["rebuilt"] == ["pages"]


def test_an_edited_copy_changes_nothing_and_a_removed_one_is_written_again(old):
    _settle(old)
    book, saved = Notebook(old), Notebook(old).read(ADA)
    (old / ADA).chmod(0o600)
    (old / ADA).write_text("# Someone else\n")
    (old / LIN).unlink()
    _settle(old)
    assert book.read(ADA) == saved and book.exists(LIN)
    assert (old / LIN).read_bytes() == b"# Lin\r\n\r\nMet in May.\r\n"
    book.write(ADA, saved + "\nMore.\n")
    assert (old / ADA).read_text(encoding="utf-8") == saved + "\nMore.\n"


def test_a_page_whose_copy_is_missing_is_not_started_over(old):
    _settle(old)
    (old / ADA).unlink()
    assert not Notebook(old).stub_person(ADA, "Ada")
    assert Notebook(old).read(ADA).startswith("# Ada 林")


def test_the_copies_can_all_be_written_again_from_the_database(old):
    _settle(old)
    files = _files(old)
    for record in (ADA, LIN, KILN):
        (old / record).unlink()
    _settle(old)
    assert _files(old) == files
    shutil.rmtree(old / "people")
    _settle(old)
    assert _files(old) == {name: text for name, text in files.items() if not name.endswith(".policy.md")}


def test_a_page_is_saved_when_its_copy_cannot_be_written_and_the_copy_follows(old, monkeypatch, caplog):
    _settle(old)
    book, write = Notebook(old), page_store.atomic_write

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(page_store, "atomic_write", full)
    with caplog.at_level(logging.WARNING):
        assert book.write(ADA, "# Ada\n\nMoved to Leeds.\n")
    assert "people/ada.md (No space left on device)" in caplog.text
    assert "Leeds" in book.read(ADA) and "Leeds" not in (old / ADA).read_text(encoding="utf-8")
    monkeypatch.setattr(page_store, "atomic_write", write)
    _settle(old)
    assert "Leeds" in (old / ADA).read_text(encoding="utf-8")


def test_a_link_put_where_a_copy_goes_is_never_followed_and_stops_nothing(old, tmp_path, caplog):
    _settle(old)
    outside = tmp_path / "outside.md"
    outside.write_text("mine\n")
    (old / ADA).unlink()
    (old / ADA).symlink_to(outside)
    with caplog.at_level(logging.WARNING):
        page_store.write(Notebook(old).root, ADA, "# Ada\n\nMoved to Leeds.\n")
        _settle(old)
    assert "Symlinks are not supported" in caplog.text and outside.read_text() == "mine\n"
    (old / ADA).unlink()
    _settle(old)
    assert "Leeds" in (old / ADA).read_text(encoding="utf-8")


def test_an_interrupted_move_leaves_the_files_in_charge_and_starts_again(old, monkeypatch):
    book, files, row, calls = Notebook(old), _files(old), page_store._row, []

    def cut_off(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return row(*args, **kwargs)

    monkeypatch.setattr(page_store, "_row", cut_off)
    with pytest.raises(KeyboardInterrupt):
        _settle(old)
    monkeypatch.setattr(page_store, "_row", row)
    assert not page_store.stored(book.root, "people") and book.list("people") == [ADA, LIN]
    assert _files(old) == files
    _settle(old)
    assert page_store.records(book.root, "people") == [ADA, LIN]


def test_a_deleted_page_does_not_come_back_from_a_copy_that_could_not_be_removed(old, monkeypatch):
    _settle(old)
    book, write_file = Notebook(old), page_store._write_file

    def busy(file, body):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(page_store, "_write_file", busy)
    assert book.delete(LIN)
    assert (old / LIN).is_file()
    _settle(old)
    assert book.list("people") == [ADA]
    monkeypatch.setattr(page_store, "_write_file", write_file)
    _settle(old)
    assert not (old / LIN).exists() and book.list("people") == [ADA]


def test_an_archived_page_moved_back_is_a_page_again(old):
    """What docs/cli/rem.md says to do when tidying archived the wrong page."""
    _settle(old)
    book = Notebook(old)
    kept = book.archive(LIN)
    assert kept == state_path(book.root, "archived/" + LIN) and kept.read_bytes() == b"# Lin\r\n\r\nMet in May.\r\n"
    assert not book.exists(LIN) and not (old / LIN).exists()
    kept.rename(old / LIN)
    with pytest.raises(RemError, match="co rem sync"):
        book.read(LIN)
    _settle(old)
    assert book.read(LIN) == "# Lin\n\nMet in May.\n"


def test_a_page_that_cannot_be_read_is_named_stays_a_file_and_comes_in_once_fixed(old, capsys, monkeypatch):
    from connectonion.rem import files
    monkeypatch.setattr(files, "_WARNED", set())
    (old / "people/latin.md").write_bytes("# Zoé\n".encode("latin-1"))
    _settle(old)
    book = Notebook(old)
    assert "skipped people/latin.md" in capsys.readouterr().err and book.list("people") == [ADA, LIN]
    with pytest.raises(RemError, match="not UTF-8"):
        book.read("people/latin.md")
    (old / "people/latin.md").write_text("# Zoé\n", encoding="utf-8")
    _settle(old)
    assert book.read("people/latin.md") == "# Zoé\n"


def test_a_page_moves_between_the_database_and_a_file(old):
    _settle(old)
    book = Notebook(old)
    book.move(LIN, "orgs/lin.md")
    assert (old / "orgs/lin.md").read_bytes() == b"# Lin\r\n\r\nMet in May.\r\n"
    assert not book.exists(LIN) and not (old / LIN).exists()


def test_a_category_that_follows_later_moves_into_the_same_table(old, monkeypatch):
    """An upgrade from the version that had moved only people."""
    monkeypatch.setattr(page_store, "CATEGORIES", ("people",))
    _settle(old)
    book = Notebook(old)
    book.write(ADA, "# Ada\n\nMoved to Leeds.\n")
    monkeypatch.undo()
    assert not page_store.stored(book.root, KILN) and book.read(KILN) == "# Kiln\n"
    _settle(old)
    assert page_store.stored(book.root, KILN) and book.list("projects") == [KILN]
    assert "Leeds" in book.read(ADA) and book.list("people") == [ADA, LIN]


def test_two_writes_never_share_a_time(old, monkeypatch):
    """What is built from a page compares it, so a clock that is set back must not hide a change."""
    _settle(old)
    book, first = Notebook(old), Notebook(old).stamp(ADA)[0]
    monkeypatch.setattr(page_store.time, "time_ns", lambda: 5)
    book.write(ADA, "# Ada\n\n1\n")
    book.write(ADA, "# Ada\n\n2\n")
    assert book.stamp(ADA)[0] == first + 2


def test_a_lost_database_is_filled_again_from_the_copies(old):
    _settle(old)
    book = Notebook(old)
    book.write(ADA, "# Ada\n\nMoved to Leeds.\n")
    (old / "notebook.db").unlink()
    assert "Leeds" in book.read(ADA)
    _settle(old)
    assert page_store.stored(book.root, "people") and "Leeds" in book.read(ADA)


def test_a_lost_database_can_still_be_rebuilt_once_pages_have_moved(old):
    """A lost database stops every command that takes the lock (#4026), but not the one that brings it back."""
    task_id = task_records.create(old, "Send the plan", at="2026-10-04T10:00:00Z")["id"]
    task_db.migrate(old, write=True)
    assert page_store.stored(old, "people")
    task_records.append(old, task_id, "owner", "done", at="2026-10-05T10:00:00Z")
    Notebook(old).write(ADA, "# Ada\n\nNew.\n")
    (old / "notebook.db").unlink()

    with pytest.raises(RemError, match="notebook.db is missing"):
        _settle(old)
    assert not (old / "notebook.db").exists()

    assert task_db.migrate(old, write=True)["imported"] == 1
    assert task_records.read(old, task_id)["status"] == "done"
    assert page_store.read(old, ADA) == "# Ada\n\nNew.\n" and page_store.records(old, "people") == [ADA, LIN]


def test_an_older_database_put_back_while_rem_runs_takes_the_pages_in_again(old):
    task_db.migrate(old, write=True)
    with sqlite3.connect(old / "notebook.db") as db:  # as a backup from before pages moved
        db.execute("DROP TABLE pages")
        db.execute("DELETE FROM meta WHERE key GLOB 'page*'")
    with pytest.raises(RemError, match="Try again"):
        Notebook(old).read(ADA)
    assert Notebook(old).read(ADA).startswith("# Ada 林")
    _settle(old)
    assert page_store.records(old, "people") == [ADA, LIN]


def test_a_file_that_is_not_our_database_is_left_alone(old):
    (old / "notebook.db").write_text("someone else's file")
    with pytest.raises(RemError, match="notebook.db"):
        _settle(old)
    assert (old / "notebook.db").read_text() == "someone else's file"


def test_the_database_is_private_and_whole(old):
    _settle(old)
    assert stat.S_IMODE((old / "notebook.db").stat().st_mode) == 0o600 or os.name == "nt"
    with sqlite3.connect(old / "notebook.db") as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT count(*) FROM pages").fetchone() == (3,)

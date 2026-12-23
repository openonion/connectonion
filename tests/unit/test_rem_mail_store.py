"""Saved mail lives in notebook.db; the files of the old layout are brought in once (#3662)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from connectonion.rem import mail_store, notebook_db, task_db, task_records as tasks
from connectonion.rem.files import RemError, state_path
from connectonion.rem.mail_archive import mail_metadata, retain_message


def old_file(root, kind, provider, message_id, value):
    path = state_path(root, f"mail/{kind}/{provider}/{hashlib.sha256(message_id.encode()).hexdigest()}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def mail(provider, message_id, body, **fields):
    return {"provider": provider, "id": message_id, "from": "Mia <mia@example.test>", "to": ["you@example.test"],
            "cc": [], "date": "2026-10-04T12:30:00Z", "subject": "计划 Plan", "body": body, **fields}


@pytest.fixture
def old_layout(tmp_path):
    """Both folders, both providers, one mail in both, metadata with the conversation, one damaged file."""
    first = mail("gmail", "m1", "第一封\nFirst")
    files = [
        old_file(tmp_path, "messages", "gmail", "m1", first),
        old_file(tmp_path, "messages", "outlook", "m1", mail("outlook", "m1", "Same ID, other mailbox")),
        old_file(tmp_path, "observed", "gmail", "m1", mail("gmail", "m1", "A later rendering")),
        old_file(tmp_path, "observed", "gmail", "m2", mail("gmail", "m2", "Second", retained_at="2026-10-05",
                                                           input_scope="Read during investigation")),
        old_file(tmp_path, "observed-metadata", "gmail", "m2", {
            "type": "mail", "source": "gmail", "id": "m2", "subject": "计划 Plan", "thread": "t2"}),
        old_file(tmp_path, "observed", "gmail", "cut", '{"provider": "gmail", "id": "cut", "bo'),
    ]
    state_path(tmp_path, "source-inventory.jsonl").write_text(
        json.dumps({"type": "mail", "source": "gmail", "id": "m1", "thread": "t1"}) + "\n")
    return tmp_path, first, files


def test_old_files_come_in_once_unchanged_and_stay_where_they_are(old_layout, caplog):
    root, first, files = old_layout
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files}

    assert mail_store.find(root, "gmail", "m1") == first
    assert mail_store.count(root) == {"gmail": 2, "outlook": 1}
    assert mail_store.count(root, first_window=True) == {"gmail": 1, "outlook": 1}
    assert mail_store.find(root, "outlook", "m1")["body"] == "Same ID, other mailbox"
    second = mail_store.find(root, "gmail", "m2")
    assert (second["body"], second["retained_at"], second["input_scope"]) == ("Second", "2026-10-05", "Read during investigation")
    assert {row["id"]: row["thread"] for row in mail_store.headers(root) if row["source"] == "gmail"} == {"m1": "t1", "m2": "t2"}
    assert "1 saved mail file(s) could not be read" in caplog.text
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files} == before

    # The old folders are not a second store: what appears there afterwards is not read.
    old_file(root, "messages", "gmail", "m3", mail("gmail", "m3", "Too late"))
    mail_store._READY.clear()
    assert mail_store.find(root, "gmail", "m3") is None
    if sys.platform != "win32":
        assert os.stat(root / "notebook.db").st_mode & 0o777 == 0o600


def test_an_import_cut_short_leaves_nothing_and_the_next_use_finishes_it(old_layout, monkeypatch):
    root, first, files = old_layout
    put, calls = mail_store._put, []

    def full_disk(*args, **kwargs):
        calls.append(1)
        if len(calls) == 3:
            raise sqlite3.OperationalError("database or disk is full")
        put(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(mail_store, "_put", full_disk)
        with pytest.raises(RemError, match="could not safely read or save mail"):
            mail_store.find(root, "gmail", "m1")
    with sqlite3.connect(root / "notebook.db") as db:
        assert db.execute("SELECT count(*) FROM sqlite_master").fetchone() == (0,)
    assert all(path.is_file() for path in files) and not task_db.active(root)
    assert mail_store.find(root, "gmail", "m1") == first
    assert mail_store.count(root) == {"gmail": 2, "outlook": 1}


def test_a_copy_that_differs_from_its_file_stops_the_import(old_layout, monkeypatch):
    root, _, _ = old_layout
    monkeypatch.setattr(mail_store, "_json", lambda value: "{}")
    with pytest.raises(RemError, match="differs from the file. Nothing was changed"):
        mail_store.find(root, "gmail", "m1")
    assert not notebook_db.holds(root, "mail")


def test_making_the_file_never_lets_go_of_a_lock_another_thread_holds(tmp_path):
    """Closing a descriptor of the file would drop it, and two writers would then be inside one database."""
    notebook_db.create(tmp_path)
    with closing(sqlite3.connect(notebook_db.path(tmp_path), isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        notebook_db.create(tmp_path)
        other = subprocess.run([sys.executable, "-c", "import sqlite3, sys; "
                                "sqlite3.connect(sys.argv[1], timeout=0).execute('BEGIN IMMEDIATE')",
                                str(notebook_db.path(tmp_path))], capture_output=True, text=True)
    assert "database is locked" in other.stderr


def test_workers_that_arrive_together_import_once(old_layout):
    root, first, _ = old_layout
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(lambda _: mail_store.find(root, "gmail", "m1"), range(16)))
    assert found == [first] * 16
    assert mail_store.count(root) == {"gmail": 2, "outlook": 1}


def test_reading_a_notebook_without_saved_mail_creates_nothing(tmp_path):
    assert mail_store.find(tmp_path, "gmail", "m1") is None
    assert mail_store.cited(tmp_path, "gmail:0123456789ab") is None
    assert mail_store.count(tmp_path) == {} and mail_store.revision(tmp_path) == 0
    assert mail_store.headers(tmp_path) == list(mail_store.listing(tmp_path)) == mail_store.search(tmp_path, "plan") == []
    assert list(tmp_path.iterdir()) == []


def test_the_first_body_kept_stays_and_a_header_only_mail_gains_one(tmp_path):
    headers = {"from": "mia@example.test", "subject": "Plan"}
    assert mail_store.save(tmp_path, "gmail", "m1", {"subject": "Listed"}, None)["body"] is None
    assert mail_store.find(tmp_path, "gmail", "m1") is None
    before = mail_store.revision(tmp_path)
    assert mail_store.save(tmp_path, "gmail", "m1", headers, "First", thread="t")["subject"] == "Plan"
    assert mail_store.revision(tmp_path) > before
    assert mail_store.save(tmp_path, "gmail", "m1", {"subject": "Other"}, "Later", thread="u") == {
        "provider": "gmail", "id": "m1", **headers, "body": "First"}
    assert [row["thread"] for row in mail_store.headers(tmp_path)] == ["t"]
    assert mail_store.count(tmp_path, first_window=True) == {}
    assert mail_store.keep_in_first_window(tmp_path, "gmail", "m1") and not mail_store.keep_in_first_window(tmp_path, "gmail", "m2")
    assert mail_store.count(tmp_path, first_window=True) == {"gmail": 1}


def test_tasks_and_mail_share_the_file_in_either_order(tmp_path):
    row = {"id": "m1", "from": "mia@example.test", "to": [], "cc": [], "subject": "Plan", "date": "2026-10-04"}
    for name, mail_first in (("mail-first", True), ("tasks-first", False)):
        root = tmp_path / name
        root.mkdir()
        task_id = tasks.create(root, "Send the plan", at="2026-10-04T10:00:00Z")["id"]
        if mail_first:
            retain_message(root, "gmail", row, "Body", fetched_at="")
            assert not task_db.active(root) and tasks.read(root, task_id)["title"] == "Send the plan"
        assert task_db.migrate(root, write=True)["imported"] == 1
        if not mail_first:
            retain_message(root, "gmail", row, "Body", fetched_at="")
        assert task_db.active(root) and tasks.read(root, task_id)["title"] == "Send the plan"
        assert task_db.verify(root)["tasks"] == 1
        task_db.backup(root, tmp_path / f"{name}.db")
        for file in (root / "notebook.db", tmp_path / f"{name}.db"):
            with sqlite3.connect(file) as db:
                assert db.execute("SELECT body FROM mail").fetchall() == [("Body",)]


def test_a_lost_database_is_not_replaced_by_one_that_holds_only_mail(tmp_path):
    """Tasks say how to get the file back (#4026); mail saved meanwhile must not start a new one in its place."""
    row = {"id": "m1", "from": "mia@example.test", "to": [], "cc": [], "subject": "Plan", "date": "2026-10-04"}
    retain_message(tmp_path, "gmail", row, "Body", fetched_at="")
    task_id = tasks.create(tmp_path, "Send the plan", at="2026-10-04T10:00:00Z")["id"]
    task_db.migrate(tmp_path, write=True)
    tasks.append(tmp_path, task_id, "owner", "done", at="2026-10-05T10:00:00Z")
    saved = (tmp_path / "notebook.db").rename(tmp_path / "saved.db")

    with pytest.raises(RemError, match="notebook.db is missing"):
        retain_message(tmp_path, "gmail", {**row, "id": "m2"}, "Later", fetched_at="")
    assert not (tmp_path / "notebook.db").exists()

    saved.rename(tmp_path / "notebook.db")
    retain_message(tmp_path, "gmail", {**row, "id": "m2"}, "Later", fetched_at="")
    assert mail_store.count(tmp_path) == {"gmail": 2}

    (tmp_path / "notebook.db").unlink()
    assert task_db.migrate(tmp_path, write=True)["imported"] == 1
    assert tasks.read(tmp_path, task_id)["status"] == "done"
    retain_message(tmp_path, "gmail", row, "Body", fetched_at="")
    assert mail_store.count(tmp_path) == {"gmail": 1}


def test_search_and_short_citations_find_the_saved_original(tmp_path):
    for number, (sender, body) in enumerate([("Mia <mia@example.test>", "Hello\nThe term sheet is 100% ready."),
                                             ("Noor <noor@example.test>", "Nothing here"),
                                             ("Avery <avery@example.test>", "条款清单 term sheet, again")], 1):
        mail_store.save(tmp_path, "gmail", f"m{number}", {"from": sender, "date": f"2026-10-0{number}", "subject": f"No {number}"}, body)
    found = mail_store.search(tmp_path, "TERM sheet")
    assert [(row["date"], row["text"]) for row in found] == [
        ("2026-10-03", "条款清单 term sheet, again"), ("2026-10-01", "The term sheet is 100% ready.")]
    assert [row["subject"] for row in mail_store.search(tmp_path, "100%")] == ["No 1"]
    assert [row["subject"] for row in mail_store.search(tmp_path, "noor@")] == ["No 2"]
    assert mail_store.cited(tmp_path, found[0]["source"])["id"] == "m3" == mail_store.cited(tmp_path, "gmail:m3")["id"]
    assert mail_store.cited(tmp_path, "outlook:" + found[0]["source"].split(":")[1]) is None
    shown = mail_store.written_out(mail_store.cited(tmp_path, "gmail:m1"))
    assert shown.startswith(f"Mail: {found[1]['source']}\nDate: 2026-10-01\nFrom: Mia") and shown.endswith("100% ready.\n")
    with pytest.raises(RemError, match="nonempty"):
        mail_store.search(tmp_path, " ")


def test_linked_old_folders_are_refused(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "mail.json").write_text("{}")
    folder = state_path(tmp_path, "mail/observed-metadata")
    folder.mkdir(parents=True)
    (folder / "outlook").symlink_to(outside, target_is_directory=True)
    with pytest.raises(RemError, match="Symlinks"):
        mail_metadata(tmp_path)


def test_cli_searches_and_shows_saved_mail(tmp_path):
    from typer.testing import CliRunner

    from connectonion.cli.main import app

    mail_store.save(tmp_path, "gmail", "m1", {"from": "Mia <mia@example.test>", "date": "2026-10-04", "subject": "Terms"},
                    "The term sheet is ready.\nBest, Mia")
    run = lambda *arguments: CliRunner().invoke(app, ["rem", "--root", str(tmp_path), *arguments])
    found = run("--json", "search", "term sheet", "--mail")
    assert found.exit_code == 0, found.output
    [row] = json.loads(found.output)["data"]
    assert row["text"] == "The term sheet is ready." and row["subject"] == "Terms"
    shown = run("show", row["source"])
    assert shown.exit_code == 0 and "Best, Mia" in shown.output and "Subject: Terms" in shown.output

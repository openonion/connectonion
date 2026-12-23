from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from connectonion.rem import task_db
from connectonion.rem import task_records as tasks
from connectonion.rem.files import RemError

AT = "2026-12-07T10:00:00Z"
LATER = "2026-12-07T10:01:00Z"


def task_with_context(root):
    task = tasks.create(root, "核对结果", source=["device:fixture", "note:fixture"], at=AT)
    task_id = task["id"]
    tasks.ask(root, task_id, "night", "认领？", options=["是我的", "不是"], from_="mail:fixture", at=AT)
    tasks.add_context(root, task_id, for_="bots/reader", by="night",
                      items=[{"page": "people/example.md", "rev": "checked", "note": "first note"}], at=AT)
    return task_id


def test_migration_keeps_ids_history_and_canonical_bytes(tmp_path):
    root = tmp_path / "notebook"
    task_id = task_with_context(root)
    original = (root / "tasks" / f"{task_id}.md").read_text(encoding="utf-8").encode("utf-8")
    before = tasks.read(root, task_id)
    assert task_db.migrate(root)["would_import"] == 1
    assert not (root / "notebook.db").exists()
    assert task_db.migrate(root, write=True)["imported"] == 1
    assert task_db.migrate(root, write=True)["imported"] == 0
    assert tasks.read(root, task_id) == before
    assert task_db.verify(root) == {"tasks": 1, "changes": 4}
    first_export = tmp_path / "first"
    task_db.export(root, first_export)
    assert (first_export / "tasks" / f"{task_id}.md").read_bytes() == original
    task_db.migrate(first_export, write=True)
    second_export = tmp_path / "second"
    task_db.export(first_export, second_export)
    assert (second_export / "tasks" / f"{task_id}.md").read_bytes() == original


def test_regular_task_writers_switch_together_and_keep_source_dedup(tmp_path):
    root = tmp_path / "note"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    old = (root / "tasks" / f"{task_id}.md").read_bytes()
    assert tasks.ensure_question(root, "Duplicate", "Confirm?", source="device:fixture",
                                 evidence="mail:changed", options=("yes", "no"))["id"] == task_id
    tasks.append(root, task_id, "owner", "answer", at=LATER, q="q1")
    tasks.append(root, task_id, "owner", "done", at=LATER)
    tasks.append(root, task_id, "owner", "done", at=LATER)
    assert tasks.read(root, task_id)["status"] == "done"
    assert tasks.read(root, task_id)["asking"] is None
    assert task_db.verify(root)["changes"] == 6
    assert (root / "tasks" / f"{task_id}.md").read_bytes() == old


def test_failed_write_rolls_back_event_projection_and_journal(tmp_path):
    root = tmp_path / "note"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    before = tasks.read(root, task_id)
    copy = root / "markdown" / "tasks" / f"{task_id}.md"
    original = copy.read_bytes()
    with sqlite3.connect(root / "notebook.db") as db:
        db.execute("""CREATE TRIGGER reject_answer BEFORE INSERT ON changes
                      WHEN NEW.kind = 'task-event' BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
    with pytest.raises(RemError, match="notebook.db"):
        tasks.append(root, task_id, "owner", "answer", at=LATER, q="q1")
    assert tasks.read(root, task_id) == before
    assert copy.read_bytes() == original
    assert task_db.verify(root)["changes"] == 4


def _answered_then_lost(tmp_path):
    """A task answered and finished after the move, in a notebook whose database then went missing (#4026)."""
    root = tmp_path / "note"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    tasks.append(root, task_id, "owner", "answer", at=LATER, q="q1")
    tasks.append(root, task_id, "owner", "done", at=LATER)
    return root, task_id, task_db.path(root).rename(tmp_path / "saved.db")


@pytest.mark.parametrize("missing", ["marker", "copies"])
def test_missing_database_never_reopens_a_completed_task(tmp_path, missing):
    root, task_id, saved = _answered_then_lost(tmp_path)
    original = root / "tasks" / f"{task_id}.md"
    old = original.read_bytes()
    if missing == "marker":  # A notebook migrated before markers were introduced.
        (root / ".tasks-sqlite").unlink(missing_ok=True)
    else:
        (root / "markdown" / "tasks" / original.name).unlink()

    actions = [lambda: tasks.read(root, task_id), lambda: tasks.listing(root),
               lambda: tasks.create(root, "New", at=LATER), lambda: task_db.verify(root)]
    if missing == "copies":  # nothing to rebuild from but the old files
        actions += [lambda: task_db.migrate(root), lambda: task_db.migrate(root, write=True)]
    for action in actions:
        with pytest.raises(RemError, match="notebook.db is missing"):
            action()
    assert not task_db.path(root).exists()
    assert list(original.parent.iterdir()) == [original]
    assert original.read_bytes() == old

    saved.rename(task_db.path(root))
    assert task_db.verify(root) == {"tasks": 1, "changes": 6}
    assert tasks.read(root, task_id)["status"] == "done"
    assert task_db.migrate(root, write=True)["imported"] == 0


def test_a_lost_database_is_rebuilt_from_the_copies_not_the_old_files(tmp_path):
    root, task_id, _ = _answered_then_lost(tmp_path)
    with pytest.raises(RemError, match="co rem task migrate --sqlite"):
        tasks.listing(root)
    assert task_db.migrate(root) == {"active": False, "imported": 0, "would_import": 1}
    assert task_db.migrate(root, write=True)["imported"] == 1
    assert tasks.read(root, task_id)["status"] == "done"
    assert task_db.verify(root) == {"tasks": 1, "changes": 6}


def test_a_lost_database_names_the_newest_backup_and_the_command(tmp_path):
    import shlex
    import shutil
    root = tmp_path / "my notes"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    for name in ("first.db", "second copy.db"):
        task_db.backup(root, tmp_path / name)
    task_db.path(root).unlink()
    with pytest.raises(RemError) as stopped:
        tasks.listing(root)
    line, = (line for line in str(stopped.value).splitlines() if "newest backup" in line)
    command, source, target = shlex.split(line.partition(": ")[2], posix=True)
    assert command in ("cp", "copy") and source.endswith("second copy.db") and "first.db" not in str(stopped.value)
    shutil.copy(source, target)
    assert tasks.read(root, task_id)["status"] == "open"
    assert task_db.verify(root)["changes"] == 4

    task_db.path(root).unlink()
    (tmp_path / "second copy.db").write_text("not a database")
    with pytest.raises(RemError) as stopped:
        tasks.listing(root)
    assert "newest backup" not in str(stopped.value)


def test_missing_database_after_empty_migration_says_how_to_start_again(tmp_path):
    root = tmp_path / "note"
    task_db.migrate(root, write=True)
    task_db.path(root).unlink()
    with pytest.raises(RemError, match="delete .tasks-sqlite"):
        task_db.migrate(root, write=True)
    (root / ".tasks-sqlite").unlink()
    assert tasks.listing(root) == []
def _disagree(root, task_id):
    """The file stays intact, but the task no longer matches its journal (#4024)."""
    with sqlite3.connect(task_db.path(root)) as db:
        db.execute("UPDATE tasks SET title = 'Out of sync' WHERE id = ?", (task_id,))
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_backup_restores_the_question_and_its_context(tmp_path):
    root, restored = tmp_path / "note", tmp_path / "restored"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    restored.mkdir()
    report = task_db.backup(root, task_db.path(restored))
    assert report == {"backup": str(task_db.path(restored)), "checked": True}
    assert task_db.verify(restored) == {"tasks": 1, "changes": 4}
    assert tasks.read(restored, task_id) == tasks.read(root, task_id)


def test_backup_is_saved_and_says_the_journal_disagrees(tmp_path):
    root, destination = tmp_path / "note", tmp_path / "snapshot.db"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    _disagree(root, task_id)
    report = task_db.backup(root, destination)
    assert report["checked"] is False and "do not agree" in report["problem"]
    with sqlite3.connect(destination) as db:
        assert db.execute("SELECT title FROM tasks").fetchone() == ("Out of sync",)
    assert not list(tmp_path.glob(".task-backup-*"))


def test_a_lost_database_never_names_a_backup_that_failed_its_check(tmp_path):
    root = tmp_path / "note"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    task_db.backup(root, tmp_path / "good.db")
    _disagree(root, task_id)
    task_db.backup(root, tmp_path / "bad.db")
    task_db.path(root).unlink()
    with pytest.raises(RemError) as stopped:
        tasks.listing(root)
    line, = (line for line in str(stopped.value).splitlines() if "newest backup" in line)
    assert "good.db" in line and "bad.db" not in str(stopped.value)


def test_backup_command_does_not_call_a_mismatch_checked(tmp_path):
    import json
    from typer.testing import CliRunner
    from connectonion.cli.main import app
    root = tmp_path / "note"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)

    def backup(name, *options):
        result = CliRunner().invoke(app, ["rem", "--root", str(root), *options, "task", "backup", str(tmp_path / name)])
        assert result.exit_code == 0, result.output
        return " ".join(result.output.split())

    assert "Wrote a checked SQLite snapshot" in backup("good.db")
    _disagree(root, task_id)
    said = backup("bad.db")
    assert "did not pass the check" in said and "do not agree" in said and "checked SQLite" not in said
    assert json.loads(backup("json.db", "--json"))["data"]["checked"] is False
    assert (tmp_path / "bad.db").exists()


def test_concurrent_sqlite_writes_and_online_backup(tmp_path):
    root = tmp_path / "note"
    task_db.migrate(root, write=True)

    records = [tasks.create(tmp_path / f"source-{index}", f"Task {index}", at=AT) for index in range(2)]

    def save(record):
        task_db.save_many(root, [record, record])
        return record["id"]

    with ThreadPoolExecutor(2) as pool:
        assert len(set(pool.map(save, records))) == 2

    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    task_db.backup(root, snapshot / "notebook.db")
    assert task_db.verify(snapshot) == {"tasks": 2, "changes": 2}
    with pytest.raises(RemError, match="already exists"):
        task_db.backup(root, snapshot / "notebook.db")


def test_bad_import_and_unknown_database_preserve_the_files(tmp_path):
    root = tmp_path / "note"
    task_id = task_with_context(root)
    primary = root / "tasks" / f"{task_id}.md"
    original = primary.read_bytes()
    invalid = root / "tasks" / ("t-" + "Z" * 26 + ".md")
    invalid.write_bytes(original)
    with pytest.raises(RemError, match="does not match"):
        task_db.migrate(root, write=True)
    assert not (root / "notebook.db").exists()
    assert primary.read_bytes() == original

    with sqlite3.connect(root / "notebook.db") as db:
        db.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(RemError, match="schema"):
        tasks.read(root, task_id)
    with pytest.raises(RemError, match="schema"):
        task_db.migrate(root, write=True)


def test_cli_preview_import_put_export_and_verify(tmp_path):
    import json

    from typer.testing import CliRunner

    from connectonion.cli.main import app

    root = tmp_path / "notes"
    task_id = task_with_context(root)
    runner = CliRunner()
    args = ["rem", "--root", str(root), "--json", "task"]

    preview = runner.invoke(app, [*args, "migrate", "--sqlite", "--dry-run"])
    assert preview.exit_code == 0, (preview.output, preview.exception)
    assert json.loads(preview.stdout)["data"]["would_import"] == 1
    schema = runner.invoke(app, [*args, "schema"])
    assert schema.exit_code == 0
    assert "done" in json.loads(schema.stdout)["data"]["properties"]["verb"]["enum"]
    imported = runner.invoke(app, [*args, "migrate", "--sqlite", "--write"])
    assert imported.exit_code == 0, (imported.output, imported.exception)
    event = {"task": task_id, "at": LATER, "who": "owner", "verb": "done", "data": {"draft": "d-42"}}
    for _ in range(2):
        result = runner.invoke(app, [*args, "put"], input=json.dumps(event))
        assert result.exit_code == 0, (result.output, result.exception)
        assert json.loads(result.stdout)["data"]["status"] == "done"
    result = runner.invoke(app, [*args, "put"], input=json.dumps({**event, "data": {"status": "invalid"}}))
    assert result.exit_code != 0
    assert "data:" in result.output
    checked = runner.invoke(app, [*args, "verify"])
    assert json.loads(checked.stdout)["data"] == {"tasks": 1, "changes": 5}
    got = runner.invoke(app, [*args, "get", task_id])
    assert json.loads(got.stdout)["data"]["draft"] == "d-42"
    output = tmp_path / "export"
    exported = runner.invoke(app, [*args, "export", str(output)])
    assert exported.exit_code == 0, (exported.output, exported.exception)
    assert tasks.read(output, task_id)["status"] == "done"


def test_cli_keeps_pending_question_bindings(tmp_path):
    from connectonion.rem import task_events

    root = tmp_path / "notes"
    task_db.migrate(root, write=True)
    task = {"task": "t-" + "0" * 26, "at": AT, "who": "owner", "verb": "create", "data": {"title": "Example"}}
    task_events.put(root, task)
    ask = {**task, "verb": "ask", "data": {"q": "q1", "text": "Proceed?", "options": ["yes", "no"]}}
    assert task_events.put(root, ask)["asking"]["q"] == "q1"
    wrong = {**task, "at": LATER, "verb": "answer", "data": {"q": "q2"}}
    with pytest.raises(RemError, match="no unanswered question"):
        task_events.put(root, wrong)
    assert task_events.put(root, {**wrong, "data": {"q": "q1"}})["asking"] is None


def test_task_dry_run_does_not_carry_over_the_legacy_notebook(tmp_path, monkeypatch):
    from pathlib import Path

    from typer.testing import CliRunner

    from connectonion.cli.main import app

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    legacy = tmp_path / ".co" / "wiki"
    legacy.mkdir(parents=True)
    runner = CliRunner()
    for flag in ("--dry-run", "--write"):
        result = runner.invoke(app, ["rem", "task", "migrate", "--sqlite", flag])
        assert result.exit_code == 1, (result.output, result.exception)
        assert "older co wiki notebook" in result.output
        assert legacy.is_dir()
        assert not (tmp_path / ".co" / "rem").exists()


def test_markdown_export_round_trips_unicode_line_separators(tmp_path):
    from connectonion.rem import task_events

    root = tmp_path / "notes"
    task_db.migrate(root, write=True)
    title = "First\u2028second\u0085third\u2029fourth"
    event = {"task": "t-" + "0" * 26, "at": AT, "who": "owner", "verb": "create", "data": {"title": title}}
    task_events.put(root, event)
    out = tmp_path / "export"
    task_db.export(root, out)
    assert tasks.read(out, event["task"])["title"] == title
    assert task_db.migrate(out, write=True)["imported"] == 1
    assert task_db.verify(out) == {"tasks": 1, "changes": 1}
    with pytest.raises(RemError, match="who:"):
        task_events.put(root, {**event, "who": "owner\u2028night"})


def test_read_only_markdown_follows_commits_and_rebuilds_without_import(tmp_path):
    root = tmp_path / "note"
    task_id = task_with_context(root)
    source = root / "tasks" / f"{task_id}.md"
    copy = root / "markdown" / "tasks" / source.name
    original = source.read_bytes()
    task_db.migrate(root)
    assert not copy.exists()
    task_db.migrate(root, write=True)
    assert copy.read_bytes() == original
    assert not copy.stat().st_mode & 0o222

    copy.chmod(0o600)
    copy.write_text("external edit", encoding="utf-8")
    tasks.append(root, task_id, "owner", "answer", at=LATER, q="q1")
    expected = copy.read_bytes()
    assert tasks.parse(expected.decode()) == tasks.read(root, task_id)
    assert expected != original and source.read_bytes() == original
    assert not copy.stat().st_mode & 0o222
    copy.chmod(0o600)
    copy.unlink()
    assert task_db.migrate(root, write=True)["imported"] == 0
    assert copy.read_bytes() == expected
    assert task_db.verify(root)["changes"] == 5


def test_failed_publication_retries_from_committed_rows_on_next_write(tmp_path, caplog):
    root = tmp_path / "note"
    task_db.migrate(root, write=True)
    folder = root / "markdown" / "tasks"
    folder.parent.mkdir(exist_ok=True)
    if folder.exists():
        folder.rmdir()
    folder.write_text("blocked")
    task = tasks.create(root, "Private task", at=AT)
    assert tasks.read(root, task["id"])["title"] == "Private task"
    assert "Markdown" in caplog.text and "Private task" not in caplog.text
    folder.unlink()
    tasks.create(root, "Another", at=LATER)
    assert len(list(folder.glob("*.md"))) == 2
    assert task_db.verify(root) == {"tasks": 2, "changes": 2}


def test_read_only_copy_never_follows_a_link(tmp_path):
    root = tmp_path / "note"
    target = tmp_path / "elsewhere"
    target.mkdir()
    task_id = task_with_context(root)
    (root / "markdown").symlink_to(target, target_is_directory=True)
    task_db.migrate(root, write=True)
    assert tasks.read(root, task_id)["asking"]
    assert not list(target.iterdir())


def test_failed_rebuild_retries_only_blocked_copy_and_allows_new_tasks(tmp_path):
    root = tmp_path / "note"
    task_id = task_with_context(root)
    task_db.migrate(root, write=True)
    folder = root / "markdown" / "tasks"
    copy = folder / f"{task_id}.md"
    copy.chmod(0o600)
    copy.unlink()
    copy.mkdir()  # Simulate one obstructed destination during the rebuild.
    report = task_db.migrate(root, write=True)
    assert report["markdown_pending"] == 1
    other = tasks.create(root, "Unaffected", at=AT)
    other_copy = folder / (other["id"] + ".md")
    assert other_copy.is_file()
    modified = other_copy.stat().st_mtime_ns
    copy.rmdir()
    tasks.create(root, "Retry", at=LATER)
    assert tasks.parse(copy.read_text(encoding="utf-8")) == tasks.read(root, task_id)
    assert other_copy.stat().st_mtime_ns == modified


def test_cli_reports_incomplete_publication_and_rebuilds_same_root(tmp_path):
    import json

    from typer.testing import CliRunner

    from connectonion.cli.main import app

    root = tmp_path / "copy"
    task_id = task_with_context(root)
    blocked = root / "markdown"
    blocked.write_text("blocked")
    args = ["rem", "--root", str(root), "--json", "task", "migrate", "--sqlite", "--write"]
    runner = CliRunner()
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    reply = json.loads(result.stdout)
    assert reply["data"]["markdown_pending"] == 1
    assert str(root) in str(reply["next"])
    blocked.unlink()
    rebuilt = runner.invoke(app, args)
    assert rebuilt.exit_code == 0, rebuilt.output
    assert "markdown_pending" not in json.loads(rebuilt.stdout)["data"]
    assert (blocked / "tasks" / f"{task_id}.md").is_file()


def test_batched_reads_preserve_history_contexts_and_personal_order(tmp_path, monkeypatch):
    from connectonion.rem import work

    task_with_context(tmp_path)
    for i in range(12):
        tasks.create(tmp_path, f"Imported {i}", source=[f"mail:{i}"], at=AT)
    tasks.create(tmp_path, "Other source", source=["other", work.PREFIX + "x"], at=AT)
    for key in ["a", "b"]:
        work.command(tmp_path, dict(action="compose", title="Weekly", key=key * 32))
    personal = work.rows(tmp_path)
    assert len(personal) == 2
    legacy = tasks.listing(tmp_path)
    task_db.migrate(tmp_path, write=True)
    expected = [task_db.read(tmp_path, t["id"]) for t in legacy]
    assert expected == legacy
    queries = []
    connect = sqlite3.connect

    def traced(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(lambda sql: queries.append(sql) if sql.startswith("SELECT") else None)
        return db

    monkeypatch.setattr(sqlite3, "connect", traced)
    assert tasks.listing(tmp_path) == expected
    assert len(queries) <= 4  # whether Tasks have moved, then one per table
    queries.clear()
    decoded = []
    parse_line = tasks._parse_line

    def track(line):
        decoded.append(line)
        return parse_line(line)

    monkeypatch.setattr(tasks, "_parse_line", track)
    assert work.rows(tmp_path) == personal
    assert len(decoded) == 2
    assert len(queries) <= 4  # whether Tasks have moved, then one per table
    queries.clear()
    decoded.clear()
    assert work.command(tmp_path, dict(action="compose", title="Weekly", key="a" * 32)) in personal
    assert len(decoded) == 1
    assert len(queries) <= 4

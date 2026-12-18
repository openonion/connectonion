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
    with sqlite3.connect(root / "notebook.db") as db:
        db.execute("""CREATE TRIGGER reject_answer BEFORE INSERT ON changes
                      WHEN NEW.kind = 'task-event' BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
    with pytest.raises(RemError, match="notebook.db"):
        tasks.append(root, task_id, "owner", "answer", at=LATER, q="q1")
    assert tasks.read(root, task_id) == before
    assert task_db.verify(root)["changes"] == 4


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

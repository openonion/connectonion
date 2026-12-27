"""CLI for the opt-in Task database."""

import json
from pathlib import Path
import sys

from rich.markup import escape
import typer

from .rem_help import verbatim

MIGRATE = ["task", "migrate", "--sqlite"]
VERIFY = ["task", "verify"]


def is_storage_command(args):
    if args[:1] != ["task"] or len(args) < 2:
        return False
    if args[1] == "migrate":
        return "--sqlite" in args or "--write" not in args or "--dry-run" in args
    return args[1] in ("get", "schema", "put", "verify", "export", "backup")


def _input():
    from ...rem.files import RemError

    text = sys.stdin.read(65_537)
    if len(text) > 65_536:
        raise RemError("Task event input is limited to 65,536 characters.")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise RemError("Expected one JSON task event on stdin. See `co rem task schema`.") from None


def _pretty(value):
    return escape(json.dumps(value, ensure_ascii=False, indent=2))


def sqlite_migrate(ctx, handle, write):
    from ...rem import migrate, task_db
    from ...rem.files import RemError

    def operation(root):
        if ctx.obj["default_root"] and not root.exists() and migrate.old_root().is_dir():
            raise RemError("Found an older co wiki notebook. Copy it and specify the copy with --root.")
        report = task_db.migrate(root, write=write)
        if "markdown_pending" in report:
            return report, [*MIGRATE, "--write"]
        return report, VERIFY if report["active"] else [*MIGRATE, "--write"]

    def draw(report):
        if not report["active"]:
            return f"Task records to import: {report['would_import']}. No files written."
        if "markdown_pending" in report:
            return "Tasks are in notebook.db. Markdown refresh incomplete. Retry on this notebook with --write."
        if report["imported"]:
            return f"Imported Task records: {report['imported']}. notebook.db now stores Tasks."
        if write:
            return "Task SQLite storage is active. Refreshed read-only copies in markdown/tasks/."
        return "Task SQLite storage is active. No new Task records were imported."

    handle(ctx, operation, ["task", "migrate", "--help"], draw=draw)


def add_task_db_commands(app, handle):
    @app.command("get", cls=verbatim("co rem task get"))
    def get(ctx: typer.Context, task_id: str):
        from ...rem import task_db, task_records

        def draw(task):
            return escape(task_records.render(task["id"], task["history"], task["context"]).rstrip())
        handle(ctx, lambda root: (task_records.read(root, task_id), VERIFY if task_db.active(root) else MIGRATE),
               ["task", "--help"], draw=draw)

    @app.command("schema", cls=verbatim("co rem task schema"))
    def schema(ctx: typer.Context):
        from ...rem import task_events

        handle(ctx, lambda root: (task_events.schema(), ["task", "put", "--help"]), ["task", "--help"], draw=_pretty)

    @app.command("put", cls=verbatim("co rem task put"))
    def put(ctx: typer.Context):
        from ...rem import task_events

        def operation(root):
            task = task_events.put(root, _input())
            return task, ["task", "get", task["id"]]
        handle(ctx, operation, ["task", "schema"], draw=lambda task: f"{task['id']} · {task['status']}")

    @app.command("verify", cls=verbatim("co rem task verify"))
    def verify(ctx: typer.Context):
        from ...rem import task_db

        handle(ctx, lambda root: (task_db.verify(root), ["task", "export", "--help"]), MIGRATE,
               draw=lambda info: f"Verified Task records: {info['tasks']}. Changes replayed: {info['changes']}.")

    @app.command("export", cls=verbatim("co rem task export"))
    def export(ctx: typer.Context, directory: Path):
        from ...rem import task_db

        handle(ctx, lambda root: (task_db.export(root, directory), VERIFY), VERIFY,
               draw=lambda report: escape(f"Exported {report['tasks']} Tasks to {report['directory']}."))

    @app.command("backup", cls=verbatim("co rem task backup"))
    def backup(ctx: typer.Context, file: Path):
        from ...rem import task_db

        def draw(report):
            if report["checked"]:
                return escape(f"Wrote a checked SQLite snapshot to {report['backup']}.")
            return escape(f"Saved a SQLite snapshot to {report['backup']}, but it did not pass the check. "
                          f"{report['problem']} The snapshot has the same problem as the original.")
        handle(ctx, lambda root: (task_db.backup(root, file), VERIFY), VERIFY, draw=draw)

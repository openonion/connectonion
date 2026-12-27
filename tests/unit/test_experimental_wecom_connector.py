"""co wecom hands wecom-cli 1.2.1+ the calls its own reference documents (#4088)."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, native
from connectonion.cli.main import app

runner = CliRunner()


@pytest.fixture
def calls(monkeypatch):
    captured = []
    monkeypatch.setattr(native.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(native.subprocess, "run",
                        lambda args, **kwargs: captured.append(args) or SimpleNamespace(returncode=0))
    return captured


@pytest.mark.parametrize("args,command,body", [
    (["contacts", "张三; no shell"], ["contact", "users", "search"], {"keywords": ["张三; no shell"]}),
    (["todos"], ["todo", "list"], {"status_filter": ["proceed"], "limit": 20}),
    (["todos", "--search", "报销", "--status", "finished", "-n", "5", "--cursor", "c1"], ["todo", "list"],
     {"status_filter": ["finished"], "limit": 5, "keywords": ["报销"], "cursor": "c1"}),
])
def test_reads_pass_one_json_argument(args, command, body, calls):
    result = runner.invoke(app, ["wecom", *args])
    assert result.exit_code == 0, result.output
    assert calls[0][:-1] == ["/bin/wecom-cli", *command, "--json"]
    assert json.loads(calls[0][-1]) == body


def test_check_asks_for_the_one_line_status(calls):
    assert runner.invoke(app, ["wecom", "check"]).exit_code == 0
    assert calls == [["/bin/wecom-cli", "auth", "show", "--status"]]


@pytest.mark.parametrize("due,kind", [("2027-01-05", "date"), ("2027-01-05 09:00:00", "datetime")])
def test_creating_a_todo_previews_then_sends_the_same_body(due, kind, calls):
    args = ["wecom", "todo-create", "寄合同", "--due", due, "--assign", "wo1", "--input-file", "-"]
    preview = runner.invoke(app, args, input="details")
    body = json.loads(preview.stdout)["body"]
    assert not calls
    assert body == {"items": [{"title": "寄合同", "description": "details", "follower_ids": ["wo1"],
                               "deadline": {"type": kind, "value": due}}]}
    assert runner.invoke(app, args + ["--yes"], input="details").exit_code == 0
    assert calls[0][1:3] == ["todo", "create"] and json.loads(calls[0][-1]) == body


def test_an_unclear_deadline_is_refused(calls):
    assert runner.invoke(app, ["wecom", "todo-create", "x", "--due", "Tuesday"]).exit_code == 2


def test_missing_wecom_cli_is_one_line(monkeypatch):
    monkeypatch.setattr(native.shutil, "which", lambda name: None)
    failure = runner.invoke(app, ["wecom", "todos"]).exception
    assert isinstance(failure, api.ExperimentError) and "wecom-cli" in str(failure)

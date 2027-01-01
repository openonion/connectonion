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


@pytest.mark.parametrize("args,command,body", [
    (["calendar"], ["calendar", "schedules", "list"], {}),
    (["calendar", "--from", "2027-01-04", "--to", "2027-01-08 18:00"], ["calendar", "schedules", "list"],
     {"begin_time": "2027-01-04 00:00:00", "end_time": "2027-01-08 18:00:00"}),
    (["docs", "上线 计划"], ["doc", "search"], {"keywords": ["上线 计划"], "limit": 10}),
    (["doc", "D1"], ["doc", "contents", "get"], {"docid": "D1", "content_type": "markdown"}),
    (["meetings", "--to", "2027-01-08"], ["meeting", "list"], {"end_time": "2027-01-08 23:59:59", "limit": 20}),
    (["meetings", "--search", "周会", "--cursor", "c"], ["meeting", "search"],
     {"keywords": ["周会"], "limit": 20, "cursor": "c"}),
    (["meeting", "M1"], ["meeting", "get"], {"meeting_ids": [{"meeting_id": "M1"}]}),
    (["meeting", "M1", "--sub", "S2"], ["meeting", "get"],
     {"meeting_ids": [{"meeting_id": "M1", "sub_meeting_id": "S2"}]}),
    (["meeting", "M1", "--transcript"], ["meeting", "original", "get"], {"meeting_id": "M1"}),
    (["chats"], ["message", "aibot", "sessions", "list"], {}),
])
def test_calendar_documents_meetings_and_chats_are_one_call(args, command, body, calls):
    result = runner.invoke(app, ["wecom", *args])
    assert result.exit_code == 0, result.output
    assert calls[0][:-1] == ["/bin/wecom-cli", *command, "--json"] and len(calls) == 1
    assert json.loads(calls[0][-1]) == body


@pytest.mark.parametrize("args,command,body", [
    (["event-create", "Review", "--start", "2027-01-05 14:00", "--end", "2027-01-05 15:00", "--invite", "u1",
      "--location", "Room 4", "--input-file", "-"], ["calendar", "schedules", "create"],
     {"subject": "Review", "begin_time": "2027-01-05 14:00:00", "end_time": "2027-01-05 15:00:00",
      "attendees": [{"userid": "u1"}], "location": "Room 4", "description": "details"}),
    (["todo-done", "T1"], ["todo", "finish"], {"items": [{"todo_id": "T1", "finished_all": False}]}),
    (["todo-done", "T1", "--everyone"], ["todo", "finish"], {"items": [{"todo_id": "T1", "finished_all": True}]}),
    (["send", "**Done**", "--chat", "C1"], ["message", "aibot", "send"],
     {"chat_id": "C1", "msg_type": "markdown", "markdown": {"content": "**Done**"}}),
])
def test_other_writes_preview_and_call_only_with_yes(args, command, body, calls):
    preview = runner.invoke(app, ["wecom", *args], input="details")
    assert preview.exit_code == 0, preview.output
    assert "preview" in json.loads(preview.stdout) and not calls
    assert runner.invoke(app, ["wecom", *args, "--yes"], input="details").exit_code == 0
    assert calls[0][:-1] == ["/bin/wecom-cli", *command, "--json"] and json.loads(calls[0][-1]) == body


@pytest.mark.parametrize("args", [
    ["event-create", "x", "--start", "2027-01-05", "--end", "2027-01-05 15:00"],
    ["event-create", "x", "--start", "2027-01-05 15:00", "--end", "2027-01-05 14:00"],
    ["calendar", "--from", "Tuesday"],
    ["send", "--chat", "C1"],
    ["send", " ", "--chat", "C1"],
    ["send", "字" * 7000, "--chat", "C1"],
    ["send", "hi"],
])
def test_an_unclear_request_is_refused_before_wecom_cli_is_called(args, calls):
    assert runner.invoke(app, ["wecom", *args]).exit_code == 2
    assert not calls


def test_an_unclear_deadline_is_refused(calls):
    assert runner.invoke(app, ["wecom", "todo-create", "x", "--due", "Tuesday"]).exit_code == 2


def test_missing_wecom_cli_is_one_line(monkeypatch):
    monkeypatch.setattr(native.shutil, "which", lambda name: None)
    failure = runner.invoke(app, ["wecom", "todos"]).exception
    assert isinstance(failure, api.ExperimentError) and "wecom-cli" in str(failure)

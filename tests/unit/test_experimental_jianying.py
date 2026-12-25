"""`co jianying` (#4407) against a stand-in for JianYing's MCP server, a small program on stdin and stdout.

The tool names, inputs and read-only marks follow the catalogue in @capcut/jianying-mcp 0.8.120. Nothing is
downloaded and JianYing is never opened.
"""

import json
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, jianying
from connectonion.cli.main import app

runner = CliRunner()

# Answers each tools/call with the next receipt for that tool, repeating the last one, and logs what it was sent.
SERVER = '''
import json, sys
plan, log = sys.argv[1:]
answers = json.load(open(plan, encoding="utf-8"))
sys.stdin.reconfigure(encoding="utf-8"); sys.stdout.reconfigure(encoding="utf-8")
def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False), flush=True)
print("npm notice: not JSON", flush=True)
for line in sys.stdin:
    message = json.loads(line)
    with open(log, "a", encoding="utf-8") as out:
        out.write(line)
    method, number = message.get("method"), message.get("id")
    if method == "initialize":
        send({"id": 99, "method": "ping"})
        send({"id": number, "result": {"protocolVersion": "2025-06-18", "capabilities": {}}})
    elif method == "tools/list":
        send({"id": number, "result": {"tools": answers["tools"]}})
    elif method == "tools/call":
        queue = answers[message["params"]["name"]]
        receipt = queue.pop(0) if len(queue) > 1 else queue[0]
        if receipt == "die":
            print("EACCES: no permission for the npm folder", file=sys.stderr, flush=True)
            sys.exit(1)
        if receipt == "refuse":
            send({"id": number, "error": {"code": -32602, "message": "bad input"}})
            continue
        send({"method": "notifications/progress", "params": {}})
        failed = receipt.pop("isError", False)
        send({"id": number, "result": {"content": [{"type": "text", "text": json.dumps(receipt)}], "isError": failed}})
'''
BEAT = {"pollAfterMs": 1, "nextTool": "get_task", "nextArguments": {"kind": "editor", "taskId": "t1", "cursor": 4}}
RUNNING = {"taskId": "t1", "projectId": "p1", "status": "running", "terminal": False, "heartbeat": BEAT}
DONE = {"taskId": "t1", "projectId": "p1", "status": "completed", "terminal": True, "lastMessage": "剪好了"}
TOOLS = [
    {"name": "get_task", "description": "查询任务。更多", "annotations": {"readOnlyHint": True}, "inputSchema": {}},
    {"name": "respond_interaction", "description": "回传确认。更多", "annotations": {"readOnlyHint": False}, "inputSchema": {}},
    {"name": "unmarked", "description": "没有标注"},
]


@pytest.fixture
def server(monkeypatch, tmp_path):
    """`answers[tool]` is the list of receipts it gives, in turn."""
    script, plan, log = tmp_path / "server.py", tmp_path / "plan.json", tmp_path / "log.jsonl"
    script.write_text(SERVER, encoding="utf-8")
    log.write_text("", encoding="utf-8")
    fake = SimpleNamespace(answers={"tools": TOOLS})

    def command():
        plan.write_text(json.dumps(fake.answers), encoding="utf-8")
        return [sys.executable, str(script), str(plan), str(log)]

    def sent(method="tools/call"):
        messages = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return [message["params"] for message in messages if message.get("method") == method]

    fake.sent = sent
    fake.log = log
    monkeypatch.setattr(jianying, "_command", command)
    monkeypatch.setattr(jianying, "CALL_SECONDS", 20)
    return fake


def run(*args, stdin=None):
    return runner.invoke(app, ["jianying", *args], input=stdin)


# -- Reading ------------------------------------------------------------------------

def test_status_introduces_co_and_prints_the_receipt_unchanged(server):
    server.answers["get_jianying_installation"] = [{"status": "installed", "名": "剪映"}]
    result = run("status")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"status": "installed", "名": "剪映"}
    hello = server.sent("initialize")[0]
    assert hello["clientInfo"]["name"] == "co" and hello["capabilities"] == {}
    assert '"id": 99, "result": {}' in server.log.read_text(encoding="utf-8")  # answered the server's ping


def test_drafts_searches_and_pages(server):
    server.answers["list_projects"] = [{"projects": [], "hasMore": False}]
    assert run("drafts", "口播", "-n", "5", "--cursor", "c1").exit_code == 0
    assert run("drafts").exit_code == 0
    assert [call["arguments"] for call in server.sent()] == [
        {"kind": "editor", "pageSize": 5, "query": "口播", "cursor": "c1"}, {"kind": "editor", "pageSize": 20}]


def test_task_waits_until_the_edit_ends(server):
    server.answers["get_task"] = [RUNNING, RUNNING, DONE]
    result = run("task", "t1", "--wait", "60")
    assert json.loads(result.stdout) == DONE
    # Never JianYing's cursor: the last answer has to hold the whole log, not only what is new.
    assert [call["arguments"] for call in server.sent()] == [{"kind": "editor", "taskId": "t1"}] * 3
    assert "co jianying export p1" in result.stderr


def test_task_without_wait_asks_once(server):
    server.answers["get_task"] = [RUNNING, DONE]
    result = run("task", "t1")
    assert json.loads(result.stdout) == RUNNING
    assert "co jianying task t1 --wait 600" in result.stderr


@pytest.mark.parametrize("asking", [
    {"interactions": [{"kind": "questions", "interactionId": "i1"}]},
    {"cardPresentation": {"arguments": {"cardId": "c"}}},
    {"status": "waiting_user"},
])
def test_task_stops_waiting_when_jianying_needs_an_answer(asking, server):
    server.answers["get_task"] = [{**RUNNING, **asking}, DONE]
    result = run("task", "t1", "--wait", "60")
    assert json.loads(result.stdout) == {**RUNNING, **asking}
    assert "co jianying tools respond_interaction" in result.stderr


@pytest.mark.parametrize("beat", [None, {"pollAfterMs": None}, {"pollAfterMs": 1, "nextTool": "get_jianying_login_state"}])
def test_task_does_not_invent_a_wait_jianying_did_not_ask_for(beat, server):
    server.answers["get_task"] = [{**RUNNING, "heartbeat": beat}, DONE]
    assert json.loads(run("task", "t1", "--wait", "60").stdout)["status"] == "running"
    assert len(server.sent()) == 1


# -- Editing ------------------------------------------------------------------------

def test_edit_previews_without_starting_jianying(server, tmp_path, monkeypatch):
    (tmp_path / "talk.mp4").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    result = run("edit", "去掉停顿", "--file", "talk.mp4")
    preview = json.loads(result.stdout)
    assert result.exit_code == 0 and server.sent("initialize") == []
    assert preview["target"] == {"draft": "new"}
    assert preview["body"]["request"] == "去掉停顿"
    assert preview["body"]["files"] == [str((tmp_path / "talk.mp4").resolve())]
    assert "剪映积分" in preview["body"]["tell_the_user"]
    assert "points" in preview["note"] and "new draft" in preview["note"]


def test_the_preview_of_a_change_says_there_is_no_copy(server):
    assert "no copy" in json.loads(run("edit", "字幕大一点", "--draft", "p1").stdout)["note"]


def test_a_new_edit_sends_the_words_unchanged_and_names_the_request_before_the_answer(server, tmp_path):
    server.answers["create_and_submit_task"] = [RUNNING]
    clip = tmp_path / "talk.mp4"
    clip.write_bytes(b"")
    result = run("edit", "-", "-f", str(clip), "--name", "周报", "--yes", stdin="去掉停顿，\n加字幕\n")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == RUNNING
    call = server.sent()[0]
    sent = call["arguments"]
    assert call["name"] == "create_and_submit_task"
    assert sent["user_request"] == "去掉停顿，\n加字幕"
    assert sent["attachments"] == [{"path": str(clip.resolve())}]
    assert sent["kind"] == "editor" and sent["name"] == "周报" and "projectId" not in sent
    assert result.stderr.index(f"--request-id {sent['requestId']}") < result.stderr.index("co jianying task t1")


def test_repeating_a_request_id_sends_the_same_request(server):
    server.answers["create_and_submit_task"] = [RUNNING]
    for _ in range(2):
        assert run("edit", "剪", "--request-id", "r1", "--yes").exit_code == 0
    first, second = (call["arguments"] for call in server.sent())
    assert first == second and first["requestId"] == "r1"


def test_each_draft_keeps_one_conversation_and_each_edit_its_own_request(server):
    server.answers["open_and_submit_task"] = [RUNNING]
    for draft in ("p1", "p1", "p/2 中"):
        assert run("edit", "剪", "--draft", draft, "--yes").exit_code == 0
    sent = [call["arguments"] for call in server.sent()]
    assert [one["projectId"] for one in sent] == ["p1", "p1", "p/2 中"]
    talks = [one["hostConversationId"] for one in sent]
    assert talks[0] == talks[1] != talks[2]
    assert all(set(talk) <= set("abcdefghijklmnopqrstuvwxyz0123456789-") for talk in talks)
    assert len({one["requestId"] for one in sent}) == 3


def test_an_edit_that_did_not_start_says_so(server):
    server.answers["create_and_submit_task"] = [{"status": "not_submitted", "code": "login_required"}]
    result = run("edit", "剪", "--request-id", "r1", "--yes")
    assert result.exit_code == 1
    assert json.loads(result.stdout)["code"] == "login_required"
    assert "has not started" in result.stderr and "--request-id r1" in result.stderr


def test_edit_checks_what_jianying_would_refuse(server, tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"")
    for args in (["edit", "剪", "-f", str(tmp_path / "gone.mp4")], ["edit", "字" * 3000], ["edit", " "],
                 ["edit", "剪", *["-f", str(clip)] * 11], ["edit", "剪", "--draft", "p", "--name", "n"]):
        result = run(*args, "--yes")
        assert result.exit_code != 0, args
    assert server.sent("initialize") == []


def test_cancel_acts_only_with_yes(server):
    server.answers["cancel_task"] = [{"status": "cancelling"}]
    assert "not returned" in json.loads(run("cancel", "t1").stdout)["note"]
    assert server.sent() == []
    assert run("cancel", "t1", "--yes").exit_code == 0
    assert server.sent()[0]["arguments"] == {"kind": "editor", "taskId": "t1", "confirmed": True}


# -- Exporting ----------------------------------------------------------------------

def test_export_waits_and_repeats_the_same_request(server, tmp_path):
    beat = {"pollAfterMs": 1, "tool": "export_video", "arguments": {}}
    server.answers["export_video"] = [{"status": "exporting", "heartbeat": beat}, {"status": "completed", "terminal": True}]
    out = tmp_path / "final.mp4"
    args = ["export", "p1", "--out", str(out), "--resolution", "1080P", "--fps", "30"]
    assert json.loads(run(*args).stdout)["body"]["title"] == "final"
    assert server.sent() == []
    result = run(*args, "--yes")
    assert json.loads(result.stdout)["status"] == "completed"
    first, second = (call["arguments"] for call in server.sent())
    assert first == second
    assert first == {"projectId": "p1", "requestId": first["requestId"], "confirmed": True, "format": "MP4",
                     "directory": str(tmp_path.resolve()), "title": "final", "resolution": "1080P", "frameRate": 30}


def test_an_unfinished_export_names_the_id_that_continues_it(server, tmp_path):
    beat = {"pollAfterMs": 3000, "tool": "export_video"}
    server.answers["export_video"] = [{"status": "exporting", "heartbeat": beat}]
    result = run("export", "p1", "-o", str(tmp_path / "a.mov"), "--wait", "0", "--yes")
    assert f"--request-id {server.sent()[0]['arguments']['requestId']}" in result.stderr.splitlines()[-1]


def test_export_never_aims_at_a_file_that_is_there(server, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"mine")
    for name in ("a.mp4", "a.avi", "gone/a.mp4"):
        assert run("export", "p1", "-o", str(tmp_path / name), "--yes").exit_code == 1
    assert server.sent("initialize") == []


# -- JianYing's other tools ---------------------------------------------------------------

def test_tools_marks_what_acts(server):
    listed = json.loads(run("tools").stdout)
    assert {tool["name"]: tool["effect"] for tool in listed} == {
        "get_task": "reads", "respond_interaction": "acts", "unmarked": "acts"}
    assert listed[0]["description"] == "查询任务"
    assert json.loads(run("tools", "get_task").stdout) == TOOLS[0]


def test_call_runs_a_read_and_previews_the_rest(server):
    server.answers.update(get_task=[DONE], respond_interaction=[{"accepted": True}])
    assert json.loads(run("call", "get_task", '{"kind": "editor", "taskId": "t1"}').stdout) == DONE
    answer = ["call", "respond_interaction", '{"confirmed": true}']
    preview = json.loads(run(*answer).stdout)
    assert "the user agreed" in " ".join(preview["note"].split())
    assert [call["name"] for call in server.sent()] == ["get_task"]
    assert json.loads(run(*answer, "--yes").stdout) == {"accepted": True}
    assert server.sent()[1]["arguments"] == {"confirmed": True}


@pytest.mark.parametrize("args", [["call", "gone"], ["call", "get_task", "{"], ["call", "get_task", "[]"], ["tools", "gone"]])
def test_a_wrong_tool_or_argument_is_not_sent(args, server):
    assert run(*args).exit_code == 1
    assert server.sent() == []


# -- When something fails -------------------------------------------------------------

def test_a_failure_prints_jianyings_receipt_and_exits_1(server):
    server.answers["get_task"] = [{"isError": True, "code": "editor_native_instance_changed"}]
    result = run("task", "t1")
    assert result.exit_code == 1
    assert json.loads(result.stdout) == {"code": "editor_native_instance_changed"}


def test_a_dead_connector_says_what_it_printed(server):
    server.answers["get_task"] = ["die"]
    result = run("task", "t1")
    assert result.exit_code == 1 and "EACCES" in str(result.exception)


def test_a_protocol_error_is_an_error(server):
    server.answers["get_task"] = ["refuse"]
    result = run("task", "t1")
    assert result.exit_code == 1 and "bad input" in str(result.exception)


def test_a_silent_connector_does_not_hang(monkeypatch):
    monkeypatch.setattr(jianying, "_command", lambda: [sys.executable, "-c", "import sys; sys.stdin.read()"])
    monkeypatch.setattr(jianying, "START_SECONDS", 0.2)
    result = run("status")
    assert result.exit_code == 1 and "No answer" in str(result.exception)


@pytest.mark.parametrize("system,machine,command", [
    ("Darwin", "arm64", jianying.PACKAGE), ("Windows", "AMD64", ["cmd.exe", "/d", "/c", *jianying.PACKAGE]),
    ("Windows", "ARM64", None), ("Linux", "x86_64", None),
])
def test_it_starts_the_way_jianyings_guide_says(system, machine, command, monkeypatch):
    monkeypatch.setattr(jianying.platform, "system", lambda: system)
    monkeypatch.setattr(jianying.platform, "machine", lambda: machine)
    monkeypatch.setattr(jianying.shutil, "which", lambda name: "/bin/npx")
    if command:
        assert jianying._command() == command
        monkeypatch.setattr(jianying.shutil, "which", lambda name: None)
    with pytest.raises(api.ExperimentError):
        jianying._command()

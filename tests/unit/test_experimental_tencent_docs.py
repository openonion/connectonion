"""`co tencent-docs` (#4246), offline: a stand-in for Tencent's MCP server that answers JSON-RPC like the real transport."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()


def tool(name, *inputs, **more):
    return {"name": name, "description": f"{name} for you", **more,
            "inputSchema": {"type": "object", "properties": {i.rstrip("?"): {} for i in inputs},
                            "required": [i for i in inputs if not i.endswith("?")]}}


OLD = [tool("search_space_file", "search_key"), tool("create_smartcanvas_by_markdown", "title", "markdown", "parent_id?")]
NEW = [tool("manage.search_file", "search_key", "search_type?"),
       tool("create_smartcanvas_by_mdx", "title", "mdx", "content_format?")]
BOTH = [tool("get_content", "file_id"), tool("batch_update_sheet_range", "file_id", "rows"),
        tool("delete_space_node", "node_id"), tool("get_user_info", annotations={"readOnlyHint": True})]


@pytest.fixture
def server(monkeypatch):
    """server.tools and server.data (or a whole result, or an RPC error) can be replaced; server.calls is what ran."""
    server = SimpleNamespace(tools=NEW + BOTH, data={"list": [], "has_next": False}, result=None, error=None,
                             stream=False, calls=[], headers=[], methods=[], settings={"TENCENT_DOCS_TOKEN": "tok-12345"})

    def respond(method, url, *, json, headers, **_):
        server.methods.append(json["method"])
        server.headers.append(dict(headers))
        if "id" not in json:
            return httpx.Response(202)
        if server.error:
            return answer({"jsonrpc": "2.0", "id": json["id"], "error": server.error})
        if json["method"] == "tools/list":
            half = len(server.tools) // 2
            first = "cursor" not in json["params"]
            result = {"tools": server.tools[:half], "nextCursor": "2"} if first else {"tools": server.tools[half:]}
        elif json["method"] == "tools/call":
            server.calls.append((json["params"]["name"], json["params"]["arguments"]))
            result = server.result or {"content": [{"type": "text", "text": dumps(server.data)}]}
        else:
            result = {"protocolVersion": "2025-06-18"}
        return answer({"jsonrpc": "2.0", "id": json["id"], "result": result})

    def answer(message):
        session = {"Mcp-Session-Id": "s-1"}
        if not server.stream:
            return httpx.Response(200, json=message, headers=session)
        log = dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}})
        return httpx.Response(200, text=f"event: message\r\ndata: {log}\r\n\r\ndata: {dumps(message)}\r\n\r\n",
                              headers={**session, "content-type": "text/event-stream; charset=utf-8"})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: server.settings.get(name))
    return server


dumps = json.dumps


def co(*args):
    result = runner.invoke(app, ["tencent-docs", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def refused(*args):
    result = runner.invoke(app, ["tencent-docs", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


@pytest.mark.parametrize("tools, expected", [(OLD, "search_space_file"), (NEW, "manage.search_file")])
def test_search_uses_whichever_name_the_server_offers(server, tools, expected):
    server.tools = tools + BOTH
    co("search", "budget")
    assert server.calls == [(expected, {"search_key": "budget"})]


def test_the_answer_can_come_as_an_event_stream(server):
    server.stream = True
    server.data = {"list": [{"file_id": "a1", "file_name": "预算"}], "has_next": True}
    assert json.loads(co("search", "预算")) == server.data


def test_the_token_goes_in_the_header_tencent_names_and_the_session_is_kept(server):
    co("search", "budget")
    assert server.headers[0]["Authorization"] == "tok-12345"
    assert "Mcp-Session-Id" not in server.headers[0] and server.headers[-1]["Mcp-Session-Id"] == "s-1"
    assert server.methods[:2] == ["initialize", "notifications/initialized"]


@pytest.mark.parametrize("document", ["bLkQdUHejxNj", "https://docs.qq.com/aio/bLkQdUHejxNj?p=x"])
def test_read_prints_the_text_alone(server, document):
    server.data = {"content": "# Budget\n\nRent 1200"}
    assert co("read", document).startswith("# Budget\n\nRent 1200\n")
    assert server.calls == [("get_content", {"file_id": "bLkQdUHejxNj"})]


@pytest.mark.parametrize("document", ["my budget", "预算", "https://example.com/aio/abc"])
def test_what_is_no_document_is_refused_before_anything_is_sent(server, document):
    assert "co tencent-docs search" in refused("read", document)
    assert not server.methods


def test_an_empty_document_is_said_to_be_empty(server):
    server.data = {"content": " \n"}
    assert "no text" in refused("read", "a1")


def test_create_previews_without_asking_the_server_anything(server, tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("# 纪要", encoding="utf-8")
    preview = json.loads(co("create", "Notes", "--input-file", str(notes)))
    assert preview["body"] == "# 纪要" and "makes two" in preview["note"]
    assert not server.methods


@pytest.mark.parametrize("tools, expected", [
    (OLD, ("create_smartcanvas_by_markdown", {"title": "Notes", "markdown": "# Hi"})),
    (NEW, ("create_smartcanvas_by_mdx", {"title": "Notes", "mdx": "# Hi", "content_format": "markdown"})),
])
def test_create_sends_markdown_once_under_either_name(server, tmp_path, tools, expected):
    server.tools = tools + BOTH
    notes = tmp_path / "notes.md"
    notes.write_text("# Hi", encoding="utf-8")
    co("create", "Notes", "--input-file", str(notes), "--yes")
    assert server.calls == [expected]


def test_an_empty_file_makes_no_document(server, tmp_path):
    empty = tmp_path / "empty.md"
    empty.write_text("\n", encoding="utf-8")
    assert "must not be empty" in refused("create", "Notes", "--input-file", str(empty), "--yes")
    assert not server.methods


def test_when_no_known_tool_fits_nothing_is_called(server):
    server.tools = [tool("manage.search_file", "search_key", "space_id"), *BOTH]
    assert "co tencent-docs tools search" in refused("search", "budget")
    assert not server.calls


def test_tools_lists_every_page_and_a_word_adds_the_inputs(server):
    assert len(json.loads(co("tools"))) == len(server.tools)
    found = json.loads(co("tools", "sheet"))
    assert [one["name"] for one in found] == ["batch_update_sheet_range"] and "inputSchema" in found[0]


def test_call_previews_until_yes(server):
    inputs = {"file_id": "a1", "rows": [["1"]]}
    assert json.loads(co("call", "batch_update_sheet_range", dumps(inputs)))["body"] == inputs
    assert not server.calls
    co("call", "batch_update_sheet_range", dumps(inputs), "--yes")
    assert server.calls == [("batch_update_sheet_range", inputs)]


def test_a_tool_marked_as_only_reading_runs_at_once(server):
    co("call", "get_user_info")
    assert server.calls == [("get_user_info", {})]


@pytest.mark.parametrize("args, said", [
    (["batch_update_sheet_range", '{"id": 1}'], "no input called id; file_id is missing; rows is missing"),
    (["delete_space_node", '{"node_id": "a"}'], "Deleting is left out"),
    (["no_such_tool"], "co tencent-docs tools"),
    (["get_user_info", "[1]"], "JSON object"),
    (["get_user_info", "{oops"], "not valid JSON"),
])
def test_call_refuses_what_cannot_work_even_with_yes(server, args, said):
    assert said in refused("call", *args, "--yes")
    assert not server.calls


@pytest.mark.parametrize("code, said", [(400006, "token was refused"), (400012, "expired"), (400007, "membership")])
def test_tencents_codes_become_a_sentence_with_a_next_step(server, code, said):
    server.error = {"code": code, "message": "NOPE"}
    message = refused("search", "budget")
    assert said in message and "Next:" in message


def test_a_failure_inside_a_normal_answer_is_a_failure(server):
    server.data = {"error": "code 400005 PERMISSION_DENIED", "trace_id": "t"}
    assert "may not open" in refused("read", "a1")


def test_a_tool_error_shows_what_tencent_said(server):
    server.result = {"isError": True, "content": [{"type": "text", "text": "title too long"}]}
    assert "title too long" in refused("read", "a1")


def test_a_web_page_instead_of_an_answer_is_one_line(server, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *_, **__: httpx.Response(200, text="<html>login</html>"))
    assert "not an MCP answer" in refused("search", "budget")


def test_silence_says_that_a_write_may_have_happened(server, monkeypatch):
    def silent(*_, **__):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(httpx, "request", silent)
    assert "may have happened" in refused("search", "budget")


def test_without_a_token_the_setting_is_named(server):
    server.settings.clear()
    assert "co env set TENCENT_DOCS_TOKEN" in refused("search", "budget")

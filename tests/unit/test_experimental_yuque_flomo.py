"""`co yuque` and `co flomo` (#4220), offline. Yuque's answers have the fields its own MCP server reads; notes are invented."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
HIT = {"id": 101, "type": "doc", "title": "<em>入职</em>指南", "summary": "领<em>电脑</em>", "url": "/team/hr/start",
       "target": {"id": 101, "book": {"id": 1, "name": "HR"}, "updated_at": "2026-12-01"}}
DOC = {"doc_id": 101, "title": "入职指南", "url": "/team/hr/start", "yfm": "## 第一天\n\n领电脑"}


def note_tool(name, *inputs, **more):
    return {"name": name, "description": name, **more,
            "inputSchema": {"properties": {i.rstrip("?"): {} for i in inputs},
                            "required": [i for i in inputs if not i.endswith("?")]}}


@pytest.fixture
def web(monkeypatch):
    """Both services. web.asked holds (method, url, params, body, headers); web.called holds flomo's tool calls."""
    web = SimpleNamespace(asked=[], called=[], status=200, notes={"memos": [{"content": "定价"}]},
                          settings={"YUQUE_TOKEN": "yq-12345", "FLOMO_TOKEN": "fl-12345"},
                          yuque={"search": {"meta": {"total": 25, "pageSize": 20}, "data": [HIT]}, "yfm/docs": {"data": DOC},
                                 "repos/team/hr/docs/start": {"data": {"id": 101}},
                                 "notes": {"success": True, "data": {"id": 7, "note_url": "https://www.yuque.com/n/7"}}},
                          tools=[note_tool("memo_search", "query", "limit?", annotations={"readOnlyHint": True}),
                                 note_tool("memo_create", "content"), note_tool("memo_batch_create", "content"),
                                 note_tool("memo_update", "id", "content"), note_tool("tag_search", "query")])

    def respond(method, url, *, params=None, headers=None, **more):
        body = more.get("json")
        web.asked.append((method, url, params, body, headers))
        if web.status != 200:
            return httpx.Response(web.status, json={"message": "no"})
        if "/api/v2/" in url:
            return httpx.Response(200, json=web.yuque[url.split("/api/v2/")[1]])
        if "id" not in body:
            return httpx.Response(202)
        result = {"protocolVersion": "2025-06-18", "tools": web.tools}
        if body["method"] == "tools/call":
            web.called.append((body["params"]["name"], body["params"]["arguments"]))
            text = web.notes if isinstance(web.notes, str) else json.dumps(web.notes)
            result = {"content": [{"type": "text", "text": text}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: web.settings.get(name))
    return web


def co(*args, **more):
    result = runner.invoke(app, list(args), **more)
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def refused(*args):
    result = runner.invoke(app, list(args))
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def test_yuque_search_gives_ids_links_and_says_that_there_is_more(web):
    found = json.loads(co("yuque", "search", "入职"))
    assert found["docs"] == [{"id": 101, "title": "入职指南", "summary": "领电脑", "book": "HR", "updated": "2026-12-01",
                              "link": "https://www.yuque.com/team/hr/start"}]
    assert found["total"] == 25 and found["more"] is True
    assert web.asked[0][2] == {"q": "入职", "type": "doc", "page": 1} and web.asked[0][4]["X-Auth-Token"] == "yq-12345"


def test_yuques_other_search_shape_and_its_last_page(web):
    web.yuque["search"] = {"data": {"total": 1, "items": [HIT]}}
    found = json.loads(co("yuque", "search", "入职"))
    assert found["total"] == 1 and found["more"] is False


@pytest.mark.parametrize("document", ["https://www.yuque.com/team/hr/start?view=x#top", "team/hr/start"])
def test_a_link_is_looked_up_and_then_read_by_its_number(web, document):
    assert co("yuque", "show", document).startswith("# 入职指南\n\n## 第一天")
    assert [asked[1].split("/api/v2/")[1] for asked in web.asked] == ["repos/team/hr/docs/start", "yfm/docs"]
    assert web.asked[1][2] == {"doc_id": "101"}


@pytest.mark.parametrize("document", ["入职指南", "https://evil.example/team/hr/start", "../../user", "a/../b"])
def test_what_is_no_document_is_refused_before_the_token_is_sent(web, document):
    assert "co yuque search" in refused("yuque", "show", document)
    assert not web.asked


def test_a_sheet_has_no_text_and_gets_its_link(web):
    web.yuque["yfm/docs"] = {"data": {**DOC, "yfm": ""}}
    assert "https://www.yuque.com/team/hr/start" in refused("yuque", "show", "101")


def test_a_space_has_its_own_address(web):
    web.settings["YUQUE_HOST"] = "https://space.yuque.com/api/v2"
    co("yuque", "show", "101")
    assert web.asked[0][1] == "https://space.yuque.com/api/v2/yfm/docs"


def test_the_token_never_crosses_the_internet_unencrypted(web):
    web.settings["YUQUE_HOST"] = "http://space.yuque.com"
    assert "https://" in refused("yuque", "show", "101")
    assert not web.asked


def test_a_yuque_note_is_previewed_and_then_sent_once(web):
    assert json.loads(co("yuque", "add", "问用户"))["body"] == {"body": "问用户"}
    assert not web.asked
    assert json.loads(co("yuque", "add", "问用户", "--yes").splitlines()[0])["id"] == 7
    assert [(asked[0], asked[3]) for asked in web.asked] == [("POST", {"body": "问用户"})]


@pytest.mark.parametrize("app_name", ["yuque", "flomo"])
def test_a_note_can_come_from_stdin_and_an_empty_one_is_refused(web, app_name):
    assert "from stdin" in co(app_name, "add", "-", input="from stdin")
    assert "empty" in refused(app_name, "add", "  ", "--yes")
    assert not web.asked


@pytest.mark.parametrize("args, setting", [(["yuque", "search", "a"], "YUQUE_TOKEN"), (["flomo", "search", "a"], "FLOMO_TOKEN")])
def test_a_refused_and_a_missing_token_both_name_the_setting(web, args, setting):
    web.status = 401
    assert f"co env set {setting}" in refused(*args) and "refused the token" in refused(*args)
    web.settings.clear()
    assert f"co env set {setting}" in refused(*args)


def test_flomo_finds_the_one_tool_that_searches_notes(web):
    assert json.loads(co("flomo", "search", "定价")) == web.notes
    assert web.called == [("memo_search", {"query": "定价"})] and web.asked[0][4]["Authorization"] == "Bearer fl-12345"


def test_flomo_adds_through_the_tool_that_needs_only_the_text(web):
    assert "makes two" in json.loads(co("flomo", "add", "问用户 #产品"))["note"] and not web.asked
    co("flomo", "add", "问用户 #产品", "--yes")
    assert web.called == [("memo_create", {"content": "问用户 #产品"})]


@pytest.mark.parametrize("tools", [[note_tool("find", "query")],
                                   [note_tool("note_create", "content"), note_tool("memo_create", "content")]])
def test_with_no_tool_or_two_that_fit_flomo_uses_none(web, tools):
    web.tools = tools
    assert "co flomo tools" in refused("flomo", "add", "x", "--yes")
    assert not web.called


def test_flomos_plain_text_is_printed_as_text(web):
    web.notes = "两条笔记\n第二行"
    assert co("flomo", "search", "x").startswith("两条笔记\n第二行")


def test_any_other_flomo_tool_is_checked_and_previewed(web):
    assert "no input called text" in refused("flomo", "call", "memo_batch_create", '{"text": "x"}', "--yes")
    assert "Run memo_batch_create" in json.loads(co("flomo", "call", "memo_batch_create", '{"content": "x"}'))["preview"]
    assert not web.called
    co("flomo", "call", "memo_search", '{"query": "x"}')
    assert web.called == [("memo_search", {"query": "x"})]


def test_flomo_changes_no_existing_note(web):
    assert "left out" in refused("flomo", "call", "memo_update", '{"id": 1, "content": "x"}', "--yes")
    assert not web.asked

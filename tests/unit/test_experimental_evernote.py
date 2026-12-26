"""co evernote: sign in without a key, find and read notes, and never leave a half-made one unnamed."""

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.main import app

NOTE = "7f3c0a52-1b7e-4f0e-9d53-2a6c1e0b9f11"
HOME = "11111111-2222-4333-8444-555555555555"


def tool(name, required, *others):
    return {"name": name, "description": name, "inputSchema": {
        "type": "object", "properties": {one: {} for one in (*required, *others)}, "required": list(required)}}


class Evernote:
    """Its sign-in and its MCP server. .answers holds what each tool returns."""

    def __init__(self):
        self.asked, self.called, self.access, self.given = [], [], set(), 0
        self.login = "https://accounts.evernote.com"
        self.plan = 200
        self.tools = [tool("search_notes", ["query"], "maxResults"), tool("get_note", ["noteId"]),
                      tool("search_notebooks", [], "query", "maxResults"), tool("create_note", ["title"], "notebookId"),
                      tool("edit_note", ["noteId"], "mode", "content")]
        self.answers = {
            "search_notes": {"content": [], "structuredContent": {"hits": [{"guid": NOTE}], "totalResultCount": 1}},
            "get_note": {"content": [{"type": "text", "text": "The plumber is Ada."}], "structuredContent": {"tags": []}},
            "create_note": {"content": [{"type": "text", "text": f"Created {NOTE} in {HOME}"}]},
            "edit_note": {"content": [{"type": "text", "text": "ok"}]}}

    def answer(self, method, url, **kwargs):
        host, path = urlparse(url).netloc, urlparse(url).path
        self.asked.append((method, host + path, kwargs))
        if path == "/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(200, json={"authorization_servers": [self.login], "scopes_supported": ["notes"]})
        if path == "/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={"authorization_endpoint": self.login + "/authorize",
                                             "token_endpoint": self.login + "/token",
                                             "registration_endpoint": self.login + "/register"})
        if path == "/register":
            return httpx.Response(201, json={"client_id": "program"})
        if path == "/token":
            self.given += 1
            self.access = {f"access-{self.given}"}
            return httpx.Response(200, json={"access_token": f"access-{self.given}", "expires_in": 3600,
                                             "refresh_token": f"refresh-{self.given}"})
        if path == "/mcp":
            return self.mcp(kwargs)
        return httpx.Response(404)

    def mcp(self, kwargs):
        if kwargs["headers"]["Authorization"].removeprefix("Bearer ") not in self.access:
            return httpx.Response(401)
        if self.plan != 200:
            return httpx.Response(self.plan)
        message = kwargs["json"]
        if "id" not in message:
            return httpx.Response(202)
        result = {"initialize": {"protocolVersion": "2025-06-18"}, "tools/list": {"tools": self.tools}}.get(message["method"])
        if result is None:
            name = message["params"]["name"]
            self.called.append((name, message["params"]["arguments"]))
            result = self.answers[name]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    server, saved = Evernote(), {}
    server.saved = saved
    monkeypatch.setattr(httpx, "request", server.answer)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", saved.get)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: saved.update({name: value}))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "note.md").write_text('Price < 5 & rising\n\n- call "Lee"\n', encoding="utf-8")
    return server


def run(*args):
    result = CliRunner().invoke(app, ["evernote", *args])
    result.said = f"{result.output} {result.exception}"
    assert "access-" not in result.said and "refresh-" not in result.said
    return result


def start():
    link = next(line for line in run("connect").output.splitlines() if line.startswith("https://"))
    return link, {name: values[0] for name, values in parse_qs(urlparse(link).query).items()}


@pytest.fixture
def signed_in(fake):
    _, asked = start()
    assert run("connect", f"{asked['redirect_uri']}?code=abc&state={asked['state']}").exit_code == 0
    return fake


def test_the_program_registers_itself_and_the_link_goes_to_evernote(fake):
    link, asked = start()
    assert urlparse(link).hostname == "accounts.evernote.com"
    assert asked["client_id"] == "program" and asked["code_challenge_method"] == "S256" and asked["scope"] == "notes"
    registered = next(kwargs["json"] for _, where, kwargs in fake.asked if where.endswith("/register"))
    assert registered["redirect_uris"] == [asked["redirect_uri"]]


@pytest.mark.parametrize("login", ["https://login.example.com", "http://accounts.evernote.com",
                                   "https://evernote.com.example.com", "https://notevernote.com"])
def test_a_sign_in_somewhere_else_is_stopped(login, fake):
    fake.login = login
    result = run("connect")
    assert result.exit_code == 1 and "not Evernote's" in result.said
    assert len(fake.asked) == 1


def test_a_second_connect_leaves_the_working_sign_in_alone(signed_in):
    start()
    assert run("search", "plumber").exit_code == 0


def test_an_address_from_another_sign_in_is_refused(fake):
    start()
    result = run("connect", "http://127.0.0.1:3001/callback?code=abc&state=other")
    assert result.exit_code == 1 and "Next: co evernote connect" in result.said
    assert fake.given == 0


def test_a_token_that_ended_is_renewed_once(signed_in):
    signed_in.access.clear()
    assert run("search", "plumber").exit_code == 0
    assert signed_in.given == 2 and "refresh-2" in signed_in.saved["EVERNOTE_SIGN_IN"]


def test_not_connected_says_so(fake):
    assert "Next: co evernote connect" in run("search", "plumber").said


def test_a_free_account_gets_one_clear_line(signed_in):
    signed_in.plan = 403
    assert "paid plans" in run("search", "plumber").said


def test_search_can_stay_in_one_notebook(signed_in):
    result = run("search", "plumber", "--notebook", "My Home", "--limit", "5")
    assert json.loads(result.stdout.splitlines()[0])["totalResultCount"] == 1
    assert signed_in.called == [("search_notes", {"query": 'notebook:"My Home" plumber', "maxResults": 5})]


def test_show_prints_the_words_of_the_note_and_not_only_its_tags(signed_in):
    answer = json.loads(run("show", NOTE).stdout.splitlines()[0])
    assert answer == {"note": "The plumber is Ada.", "details": {"tags": []}}


def test_a_note_that_is_not_there(signed_in):
    signed_in.answers["get_note"] = {"isError": True, "content": [{"type": "text", "text": "Note not found"}]}
    result = run("show", NOTE)
    assert result.exit_code == 1 and "Note not found" in result.said


def test_create_previews_without_signing_in(fake):
    result = run("create", "Lee", "--input-file", "note.md")
    assert result.exit_code == 0 and "preview" in result.output
    assert fake.asked == []


def test_create_puts_the_text_in_line_by_line(signed_in):
    result = run("create", "Lee", "--input-file", "note.md", "--notebook-id", HOME, "--yes")
    assert json.loads(result.stdout.splitlines()[0]) == {"created": NOTE, "title": "Lee"}
    assert signed_in.called == [
        ("create_note", {"title": "Lee", "notebookId": HOME}),
        ("edit_note", {"noteId": NOTE, "mode": "append", "content":
                       '<div>Price &lt; 5 &amp; rising</div><div><br/></div><div>- call "Lee"</div>'})]


def test_a_half_made_note_is_named_so_that_nobody_makes_a_second(signed_in):
    signed_in.answers["edit_note"] = {"isError": True, "content": [{"type": "text", "text": "Busy"}]}
    result = run("create", "Lee", "--input-file", "note.md", "--yes", "--notebook-id", HOME)
    assert result.exit_code == 1
    assert f"co evernote show {NOTE}" in result.said and "Busy" in result.said


def test_a_changed_tool_stops_create_before_an_empty_note_exists(signed_in):
    signed_in.tools[-1] = tool("edit_note", ["noteId", "version"], "mode", "content")
    result = run("create", "Lee", "--input-file", "note.md", "--yes")
    assert result.exit_code == 1 and "version is missing" in result.said
    assert signed_in.called == []


@pytest.mark.parametrize("title,text", [("", "text"), ("x" * 256, "text"), ("Lee", "  \n"), ("Lee", "a\x01b")])
def test_a_note_that_evernote_cannot_hold_is_refused_first(title, text, fake, tmp_path):
    (tmp_path / "note.md").write_text(text, encoding="utf-8")
    assert run("create", title, "--input-file", "note.md", "--yes").exit_code == 1
    assert fake.asked == []

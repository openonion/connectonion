"""co otter (#4235), offline: sign in without a key, find a meeting, read it. Invented meetings only."""

import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment, secret_store
from connectonion.cli.main import app

SEARCH = ["query", "created_after", "created_before", "attended_by", "cursor", "page_size"]
MEETING = {"id": "abc123", "title": "Spring launch", "text": "Ada: The launch date is 3 March.\nLee: Agreed."}


def tool(name, inputs, required=()):
    return {"name": name, "inputSchema": {"type": "object", "properties": {one: {} for one in inputs}, "required": list(required)}}


class Otter:
    """Its sign-in and its MCP server. .answers holds what each tool returns."""

    def __init__(self):
        self.asked, self.called, self.access, self.given = [], [], set(), 0
        self.login, self.describes_itself, self.refuses = "https://login.example.com", True, False
        self.tools = [tool("otter_search", SEARCH), tool("otter_fetch", ["id"], ["id"])]
        self.answers = {"otter_search": {"structuredContent": {"result": {"meetings": [{"id": "abc123"}], "next_cursor": "2"}}},
                        "otter_fetch": {"structuredContent": {"result": MEETING}}}

    def answer(self, method, url, **kwargs):
        host, path = urlparse(url).netloc, urlparse(url).path
        self.asked.append((host + path, kwargs))
        if path == "/.well-known/oauth-protected-resource/mcp" and self.describes_itself:
            return httpx.Response(200, json={"authorization_servers": [self.login], "scopes_supported": ["meetings"]})
        if path == "/.well-known/oauth-authorization-server":
            site = f"https://{host}"
            return httpx.Response(200, json={"authorization_endpoint": site + "/authorize", "token_endpoint": site + "/token",
                                             "registration_endpoint": site + "/register"})
        if path == "/register":
            return httpx.Response(201, json={"client_id": "program"})
        if path == "/token":
            if self.refuses:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.given += 1
            self.access = {f"access-{self.given}"}
            return httpx.Response(200, json={"access_token": f"access-{self.given}", "expires_in": 3600,
                                             "refresh_token": f"refresh-{self.given}"})
        return self.mcp(kwargs) if path == "/mcp" else httpx.Response(404)

    def mcp(self, kwargs):
        if kwargs["headers"]["Authorization"].removeprefix("Bearer ") not in self.access:
            return httpx.Response(401)
        message = kwargs["json"]
        if "id" not in message:
            return httpx.Response(202)
        result = {"initialize": {"protocolVersion": "2025-06-18"}, "tools/list": {"tools": self.tools}}.get(message["method"])
        if result is None:
            self.called.append((message["params"]["name"], message["params"]["arguments"]))
            result = self.answers[message["params"]["name"]]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    server, saved = Otter(), {}
    server.saved = saved
    monkeypatch.setattr(httpx, "request", server.answer)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", saved.get)
    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path / "co")
    monkeypatch.setattr(secret_store, "put", lambda folder, name, value: saved.update({name: value}))
    monkeypatch.chdir(tmp_path)
    return server


def run(*args):
    result = CliRunner().invoke(app, ["otter", *args])
    result.said = f"{result.output} {result.exception}"
    assert "access-" not in result.said and "refresh-" not in result.said
    return result


def start():
    link = next(line for line in run("connect").output.splitlines() if line.startswith("https://"))
    return urlparse(link).hostname, {name: values[0] for name, values in parse_qs(urlparse(link).query).items()}


@pytest.fixture
def signed_in(fake):
    _, asked = start()
    assert run("connect", f"{asked['redirect_uri']}?code=abc&state={asked['state']}").exit_code == 0
    return fake


def test_the_program_registers_itself_and_prints_the_sign_in_page_that_otter_names(fake):
    host, asked = start()
    assert host == "login.example.com" and asked["resource"] == "https://mcp.otter.ai/mcp"
    assert asked["client_id"] == "program" and asked["code_challenge_method"] == "S256" and asked["scope"] == "meetings"


def test_a_server_that_names_no_sign_in_site_is_its_own(fake):
    fake.describes_itself = False
    host, asked = start()
    assert host == "mcp.otter.ai" and "scope" not in asked


@pytest.mark.parametrize("login", ["http://login.example.com", "https://192.168.1.1", "https://[::1]", "https://nas.local", "https://router"])
def test_a_sign_in_that_points_home_or_is_not_encrypted_is_stopped(login, fake):
    fake.login = login
    result = run("connect")
    assert result.exit_code == 1 and "not a public https site" in result.said and len(fake.asked) == 1


def test_a_computer_without_a_co_key_is_told_what_to_run(fake, monkeypatch):
    def no_key(*args):
        raise secret_store.MissingAgentKey("no agent key. Next: co init")
    monkeypatch.setattr(secret_store, "put", no_key)
    result = run("connect")
    assert result.exit_code == 1 and type(result.exception).__name__ == "ExperimentError" and "co init" in result.said


def test_an_address_from_another_sign_in_is_refused(fake):
    start()
    result = run("connect", "http://127.0.0.1:3001/callback?code=abc&state=other")
    assert result.exit_code == 1 and "Next: co otter connect" in result.said and fake.given == 0


def test_a_second_connect_leaves_the_working_sign_in_alone(signed_in):
    start()
    assert run("search", "launch").exit_code == 0


def test_a_token_that_ended_is_renewed_once(signed_in):
    signed_in.access.clear()
    assert run("search", "launch").exit_code == 0
    assert signed_in.given == 2 and "refresh-2" in signed_in.saved["OTTER_SIGN_IN"]


def test_a_sign_in_that_otter_ended_says_connect(signed_in):
    signed_in.access.clear()
    signed_in.refuses = True
    result = run("search", "launch")
    assert result.exit_code == 1 and "Next: co otter connect" in result.said


def test_not_connected_says_so(fake):
    assert "Next: co otter connect" in run("search", "launch").said


def test_a_search_sends_only_what_was_asked_and_keeps_the_way_to_the_next_page(signed_in):
    result = run("search", "launch date", "--after", "2026-12-01", "--attendee", "Lee", "-n", "5")
    assert json.loads(result.stdout.splitlines()[0])["next_cursor"] == "2"
    assert signed_in.called == [("otter_search", {"query": "launch date", "created_after": "2026/12/01", "attended_by": "Lee", "page_size": "5"})]


@pytest.mark.parametrize("args", [(), ("launch", "--after", "yesterday"), ("--before", "2026-13-01")])
def test_a_search_without_a_question_or_with_a_wrong_day_is_not_sent(args, fake):
    assert run("search", *args).exit_code == 1 and fake.asked == []


def test_a_renamed_tool_gives_one_clear_line(signed_in):
    signed_in.tools[0]["name"] = "find_meetings"
    result = run("search", "launch")
    assert result.exit_code == 1 and "it is gone" in result.said and signed_in.called == []


@pytest.mark.parametrize("meeting", ["abc123", "https://otter.ai/u/abc123", "https://otter.ai/u/abc123?view=transcript"])
def test_a_meeting_is_read_by_its_id_or_its_link(meeting, signed_in):
    assert json.loads(run("show", meeting).stdout.splitlines()[0]) == MEETING
    assert signed_in.called == [("otter_fetch", {"id": "abc123"})]


@pytest.mark.parametrize("link", ["https://otter.ai.example.com/u/abc123", "https://otter.ai/folder/abc123/x", "https://otter.ai/u/"])
def test_another_link_is_refused_before_otter_is_asked(link, fake):
    assert run("show", link).exit_code == 1 and fake.asked == []


def test_a_meeting_the_user_cannot_open_says_so(signed_in):
    signed_in.answers["otter_fetch"] = {"isError": True, "content": [{"type": "text", "text": "You do not have access."}]}
    result = run("show", "secret")
    assert result.exit_code == 1 and "You do not have access. You can read your own meetings" in result.said


def test_a_transcript_is_saved_as_text(signed_in, tmp_path):
    assert run("show", "abc123", "--out", "meeting.md").exit_code == 0
    assert (tmp_path / "meeting.md").read_text(encoding="utf-8") == MEETING["text"]


def test_an_answer_of_another_shape_is_saved_whole(signed_in, tmp_path):
    signed_in.answers["otter_fetch"] = {"structuredContent": {"transcript": [{"speaker": "Ada", "said": "Hello"}]}}
    assert run("show", "abc123", "--out", "meeting.md").exit_code == 0
    assert "Hello" in (tmp_path / "meeting.md").read_text(encoding="utf-8")


def test_a_file_that_exists_is_never_replaced(signed_in, tmp_path):
    (tmp_path / "meeting.md").write_text("mine", encoding="utf-8")
    result = run("show", "abc123", "--out", "meeting.md")
    assert result.exit_code == 1 and signed_in.called == [] and (tmp_path / "meeting.md").read_text(encoding="utf-8") == "mine"

"""Offline Reddit contracts, including the preview boundary and HTTP 200 refusals."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app


def run(*args, stdin=None):
    return CliRunner().invoke(app, ["reddit", *args], input=stdin)


@pytest.fixture
def reddit(monkeypatch, tmp_path):
    state = SimpleNamespace(calls=[], tokens=[], status=200, answer={"data": {"after": "t3_next"}})

    def respond(method, url, **kwargs):
        assert "connectonion" in kwargs["headers"]["User-Agent"]
        if url == "https://www.reddit.com/api/v1/access_token":
            state.tokens.append(kwargs)
            return httpx.Response(200, json={"access_token": "mock-token"})
        assert kwargs["headers"]["Authorization"] == "Bearer mock-token"
        state.calls.append((method, url, kwargs))
        return httpx.Response(state.status, json=state.answer)

    monkeypatch.setattr(environment, "global_config_dir", lambda: tmp_path)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "fake-secret")
    monkeypatch.setattr(httpx, "request", respond)
    return state


@pytest.mark.parametrize("args,path,params", [
    (["search", "猫"], "search", {"q": "猫", "sort": "relevance", "t": "all"}),
    (["search", "猫", "--subreddit", "r/cats", "--sort", "top", "--time", "day"],
     "r/cats/search", {"q": "猫", "sort": "top", "t": "day", "restrict_sr": "on"}),
    (["sub", "r/日本", "--sort", "rising"], "r/%E6%97%A5%E6%9C%AC/rising", {}),
    (["user", "alice", "--posts"], "user/alice/submitted", {}),
    (["user", "alice", "--comments"], "user/alice/comments", {}),
    (["inbox"], "message/inbox", {"mark": "false"}),
    (["subscriptions"], "subreddits/mine/subscriber", {}),
])
def test_listing(reddit, args, path, params):
    result = run(*args, "--limit", "4", "--after", "t3_start")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == reddit.answer
    method, url, options = reddit.calls[0]
    assert (method, url) == ("GET", "https://oauth.reddit.com/" + path)
    assert options["params"] == {**params, "limit": 4, "after": "t3_start", "raw_json": 1}


def test_profile(reddit):
    assert run("user", "u/alice").exit_code == 0
    assert reddit.calls[0][1] == "https://oauth.reddit.com/user/alice/about"


@pytest.mark.parametrize("post", ["abc", "t3_abc", "https://redd.it/abc",
                                  "https://www.reddit.com/r/cats/comments/abc/title/def/?x=y"])
def test_thread(reddit, post):
    reddit.answer = [{"data": {"children": [{"data": {"title": "猫"}}]}},
                     {"data": {"children": [{"data": {"replies": {"data": {"children": []}}}}]}}]
    result = run("read", post, "--comments", "5", "--depth", "2")
    assert "猫" in result.stdout and json.loads(result.stdout) == reddit.answer
    assert reddit.calls[0][1] == "https://oauth.reddit.com/comments/abc"
    assert reddit.calls[0][2]["params"] == {"limit": 5, "depth": 2, "raw_json": 1}


@pytest.mark.parametrize("args,path,form", [
    (["comment", "abc", "--text", "猫"], "comment", {"thing_id": "t3_abc", "text": "猫", "api_type": "json"}),
    (["reply", "t1_abc", "--input-file", "-"], "comment", {"thing_id": "t1_abc", "text": "猫", "api_type": "json"}),
    (["subscribe", "r/cats"], "subscribe", {"action": "sub", "sr_name": "cats"}),
    (["unsubscribe", "cats"], "subscribe", {"action": "unsub", "sr_name": "cats"}),
])
def test_preview_then_apply(reddit, args, path, form):
    assert json.loads(run(*args, stdin="猫").stdout)["body"] == form
    assert not reddit.calls and not reddit.tokens
    assert json.loads(run(*args, "--yes", stdin="猫").stdout) == reddit.answer
    (method, url, options), = reddit.calls
    assert (method, url, options["data"]) == ("POST", "https://oauth.reddit.com/api/" + path, form)


@pytest.mark.parametrize("args", [
    ["read", "https://fake-reddit.com/comments/abc"], ["read", "t1_abc"],
    ["user", "alice", "--posts", "--comments"], ["sub", "cats", "--sort", "bad"],
    ["comment", "t1_abc", "--text", "oops", "--yes"], ["reply", "abc", "--text", " ", "--yes"],
    ["subscribe", "one,two", "--yes"],
])
def test_invalid_input_is_offline(reddit, args):
    result = run(*args)
    assert isinstance(result.exception, ExperimentError) and "Next:" in str(result.exception)
    assert not reddit.calls and not reddit.tokens


@pytest.mark.parametrize("command,target", [("comment", "t3_abc"), ("reply", "abc")])
def test_refusal(reddit, command, target):
    reddit.answer = {"json": {"errors": [["RATELIMIT", "Wait\na minute", "text"]]}}
    result = run(command, target, "--text", "hi", "--yes")
    assert not result.stdout and isinstance(result.exception, ExperimentError)
    assert "RATELIMIT Wait a minute" in str(result.exception)
    assert str(result.exception).endswith("Next: co reddit --help")


@pytest.mark.parametrize("status,hint", [(401, "credential"), (403, "permission"), (429, "wait")])
def test_http_errors(reddit, status, hint):
    reddit.status = status
    result = run("inbox")
    assert isinstance(result.exception, ExperimentError)
    message = str(result.exception)
    assert str(status) in message and hint in message and "\n" not in message and "Next:" in message
    assert len(reddit.tokens) == len(reddit.calls) == (2 if status == 401 else 1)
    run("subscribe", "cats", "--yes")
    assert len(reddit.calls) == (3 if status == 401 else 2)


def test_file_body_and_unreadable_input(reddit, tmp_path):
    path = tmp_path / "reply.txt"
    path.write_text("안녕하세요\n", encoding="utf-8")
    preview = run("reply", "abc", "--input-file", str(path))
    assert json.loads(preview.stdout)["body"]["text"] == "안녕하세요\n"
    for invalid in (tmp_path, tmp_path / "missing.txt"):
        result = run("reply", "abc", "--input-file", str(invalid), "--yes")
        assert isinstance(result.exception, ExperimentError)
        assert "Next:" in str(result.exception)
    assert not reddit.calls and not reddit.tokens


def test_long_error_stays_on_one_stderr_line(reddit, monkeypatch, capsys):
    from connectonion.cli.main import cli

    reddit.status = 403
    reddit.answer = {"message": "Access denied\nfor this community"}
    monkeypatch.setenv("COLUMNS", "48")
    monkeypatch.setattr("sys.argv", ["co", "reddit", "inbox"])
    with pytest.raises(SystemExit) as error:
        cli()
    assert error.value.code == 1
    output = capsys.readouterr()
    assert not output.out
    line, = output.err.splitlines()
    assert "HTTP 403" in line and line.endswith("Next: co reddit --help")

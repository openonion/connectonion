"""`co v2ex` (#4280), offline. The members and topics are invented; the wrapper is the one V2EX documents."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
TOKEN = "11111111-2222-3333-4444-555555555555"
TOPIC = {"id": 42, "title": "终端里的 agent", "content": "正文" * 200, "content_rendered": "<p>正文</p>", "replies": 45,
         "url": "https://www.v2ex.com/t/42", "created": 1798274302,
         "member": {"id": 7, "username": "linmu", "avatar_large": "https://cdn.example/a.png"},
         "node": {"id": 300, "name": "programmer", "title": "程序员"}}
REPLIES = [{"id": 900 + n, "content": f"reply {n}", "content_rendered": "<p>x</p>", "created": 1798274400,
            "member": {"username": "kite"}} for n in range(20)]
NOTICE = {"id": 5, "created": 1798274400, "member": {"username": "kite"}, "payload": "@you look",
          "text": '<a href="/member/kite"><strong>kite</strong></a> 在回复 <a href="/t/42#reply4">A &amp; B</a> 时提到了你'}


@pytest.fixture
def site(monkeypatch):
    """V2EX. site.answers holds the result for each path; site.calls what was asked."""
    site = SimpleNamespace(calls=[], status=200, body=None, settings={"V2EX_TOKEN": TOKEN}, answers={
        "topics/latest": [TOPIC], "nodes/programmer/topics": [TOPIC], "topics/42": TOPIC, "topics/42/replies": REPLIES,
        "notifications": [NOTICE]})

    def respond(method, url, **kwargs):
        site.calls.append((method, url.split("/api/v2/")[1], kwargs))
        if site.body is not None:
            return httpx.Response(site.status, content=site.body)
        wrapped = {"success": True, "message": "", "result": site.answers[site.calls[-1][1]]}
        return httpx.Response(200, json=wrapped, headers={"X-Rate-Limit-Remaining": "597"})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", site.settings.get)
    return site


def v2ex(*args):
    result = runner.invoke(app, ["v2ex", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["v2ex", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_a_list_holds_the_start_of_each_text_and_names_in_place_of_profiles(site):
    answer = v2ex("latest")
    [topic] = answer["topics"]
    assert (topic["member"], topic["node"], topic["created"]) == ("linmu", "programmer", "2026-12-26T08:38:22+00:00")
    assert len(topic["content"]) < len(TOPIC["content"]) and "co v2ex topic" in topic["content"]
    assert "content_rendered" not in topic
    assert answer["requests_left_this_hour"] == 597


def test_the_token_is_sent_as_a_header_and_only_reads_are_made(site):
    v2ex("latest", "--page", "3")
    [(method, path, sent)] = site.calls
    assert (method, path, sent["params"]) == ("GET", "topics/latest", {"p": 3})
    assert sent["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_a_node_is_asked_for_by_name(site):
    assert v2ex("node", "programmer")["topics"][0]["id"] == 42
    assert site.calls[0][1] == "nodes/programmer/topics"


@pytest.mark.parametrize("given", ["42", "https://www.v2ex.com/t/42", "https://v2ex.com/t/42?p=2", "https://edge.v2ex.com/t/42#reply4"])
def test_a_topic_is_read_whole_with_its_replies(site, given):
    answer = v2ex("topic", given)
    assert answer["topic"]["content"] == TOPIC["content"]
    assert len(answer["replies"]) == 20 and answer["replies"][0]["member"] == "kite"
    assert answer["next"] == "co v2ex topic 42 --page 2"


def test_the_last_page_names_no_next_one(site):
    site.answers["topics/42"] = {**TOPIC, "replies": 20}
    assert "next" not in v2ex("topic", "42")
    site.answers["topics/42/replies"] = []
    assert "next" not in v2ex("topic", "42", "--page", "9")


def test_a_notification_is_plain_text_with_a_link(site):
    [notice] = v2ex("notifications")["notifications"]
    assert notice["text"] == "kite 在回复 A & B 时提到了你"
    assert notice["url"] == "https://www.v2ex.com/t/42#reply4" and notice["payload"] == "@you look"


def test_a_field_that_v2ex_adds_later_is_passed_on(site):
    site.answers["topics/latest"] = [{"id": 1, "reply_to": 3}]
    assert v2ex("latest")["topics"] == [{"id": 1, "reply_to": 3}]


def test_an_expired_token_names_the_page_that_makes_a_new_one(site):
    site.status, site.body = 401, b'{"success": false, "message": "Token expired"}'
    said = failure("latest")
    assert "settings/tokens" in said and "co env set V2EX_TOKEN" in said and TOKEN not in said


def test_without_a_token_nothing_is_asked(site):
    site.settings.clear()
    assert "V2EX_TOKEN is missing" in failure("latest") and not site.calls


@pytest.mark.parametrize("body", [b"<html>checking your browser</html>", b"[]", b'{"success": false, "message": "busy"}',
                                  b'{"success": true, "result": null}', b'{"success": true, "result": {"id": 1}}'])
def test_an_answer_of_another_shape_is_one_line_and_no_traceback(site, body):
    site.body = body
    assert "V2EX did not answer the question" in failure("latest")


@pytest.mark.parametrize("args", [("topic", "abc"), ("topic", "https://evil.example/t/42"), ("topic", "42/replies"),
                                  ("node", "a/../member"), ("node", "程序员"), ("latest", "--page", "0")])
def test_what_is_not_a_topic_or_a_node_is_refused_before_any_request(site, args):
    assert runner.invoke(app, ["v2ex", *args]).exit_code == 2
    assert not site.calls


def test_there_is_no_command_that_posts_and_the_help_says_why():
    shown = runner.invoke(app, ["v2ex", "--help"]).output
    assert "does not post" in " ".join(shown.split())
    assert runner.invoke(app, ["v2ex", "reply", "42", "hi"]).exit_code == 2

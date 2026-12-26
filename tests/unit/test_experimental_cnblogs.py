"""`co cnblogs` (#4266), offline. The posts are invented; the answers are the ones cnblogs prints in its API page."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
TOKEN = "cnb-0123456789abcdef"
MADE = {"value": {"postId": 101, "postUrl": "https://www.cnblogs.com/demo/p/101"}, "success": True, "message": ""}


@pytest.fixture
def blog(monkeypatch):
    """cnblogs. blog.answer is what it says, or an exception; blog.sent holds each (path, body, headers)."""
    blog = SimpleNamespace(sent=[], answer=httpx.Response(200, json=MADE), settings={"CNBLOGS_TOKEN": TOKEN})

    def respond(method, url, json=None, headers=None, **kwargs):
        assert method == "POST" and url.startswith("https://i.cnblogs.com/openapi/v1/")
        blog.sent.append((url.split("/v1/")[1], json, headers))
        if isinstance(blog.answer, Exception):
            raise blog.answer
        return blog.answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", blog.settings.get)
    return blog


@pytest.fixture
def write(tmp_path):
    def write(text, name="post.md", encoding="utf-8"):
        (tmp_path / name).write_bytes(text.encode(encoding))
        return str(tmp_path / name)
    return write


def cnblogs(*args):
    result = runner.invoke(app, ["cnblogs", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["cnblogs", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert TOKEN not in str(error)
    return str(error)


def test_without_yes_nothing_is_sent_and_the_preview_says_it_is_public_and_unlabelled(blog, write):
    shown = cnblogs("post", write("# 标题\n\n正文\n"))
    assert not blog.sent
    assert shown["body"] == {"title": "标题", "body": "正文", "postFormat": "Markdown", "isPublished": True, "isAigc": False}
    assert "public" in shown["note"] and "--ai" in shown["note"]


def test_publishing_says_so_to_the_site_and_warns_not_to_post_twice(blog, write):
    done = cnblogs("post", write("# T\n\nbody"), "--ai", "--yes")
    [(path, body, headers)] = blog.sent
    assert path == "posts" and body["isPublished"] is True and body["isAigc"] is True
    assert headers["Authorization"] == f"Bearer {TOKEN}" and headers["Authorization-Type"] == "pat"
    assert done["id"] == 101 and "co cnblogs status 101" in done["next"] and "do not post it again" in done["next"]


def test_a_draft_is_sent_as_not_published(blog, write):
    assert "only you see" in cnblogs("post", write("# T\n\nbody"), "--draft")["note"]
    assert cnblogs("post", write("# T\n\nbody"), "--draft", "--yes")["done"] == "draft saved"
    assert blog.sent[0][1]["isPublished"] is False and blog.sent[0][1]["isAigc"] is False


def test_front_matter_gives_title_and_tags_and_is_not_published(blog, write):
    body = cnblogs("post", write("---\ntitle: 题目\ntags: [a, 2]\ndate: 2026-12-26\n---\n\n# 题目\n\n正文"))["body"]
    assert (body["title"], body["tags"], body["body"]) == ("题目", ["a", "2"], "正文")
    assert cnblogs("post", write("---\ntitle: T\ntags: a, b\n---\nx"), "--tag", "c")["body"]["tags"] == ["c"]


def test_a_file_marked_as_draft_is_not_published(blog, write):
    cnblogs("post", write("---\ntitle: T\ndraft: true\n---\nx"), "--yes")
    assert blog.sent[0][1]["isPublished"] is False


def test_a_heading_that_differs_from_the_title_stays_in_the_text(blog, write):
    body = cnblogs("post", write("# First part\n\nx"), "--title", "Whole")["body"]
    assert body["title"] == "Whole" and body["body"].startswith("# First part")


def test_a_file_from_windows_reads_the_same(blog, write):
    body = cnblogs("post", write("\ufeff---\r\ntitle: T\r\n---\r\nline\r\n"))["body"]
    assert (body["title"], body["body"]) == ("T", "line")


def test_pictures_on_this_computer_are_named(blog, write):
    text = '# T\n\n![a](./a.png "x") ![b](https://cdn.example/b.png) <img width="9" src="c.jpg">'
    assert "./a.png, c.jpg" in cnblogs("post", write(text))["note"]
    assert cnblogs("post", write(text), "--yes")["pictures_missing"] == ["./a.png", "c.jpg"]


def test_a_long_text_is_shown_in_part_and_sent_whole(blog, write):
    path = write("# T\n\n" + "字" * 1000)
    assert "1000 characters in all" in cnblogs("post", path)["body"]["body"]
    cnblogs("post", path, "--yes")
    assert len(blog.sent[0][1]["body"]) == 1000


@pytest.mark.parametrize("text, name, encoding, said", [
    ("no heading", "post.md", "utf-8", "has no title"), ("# T\n", "post.md", "utf-8", "has no text"),
    ("---\ntitle: [a\n---\nx", "post.md", "utf-8", "not valid YAML"), ("# 标题\n\n内容", "post.md", "gb18030", "UTF-8"),
    ("<p>x</p>", "post.html", "utf-8", "not a Markdown file")])
def test_a_file_that_cannot_be_a_post_is_refused_before_anything_is_sent(blog, write, text, name, encoding, said):
    assert said in failure("post", write(text, name, encoding), "--yes") and not blog.sent


def test_a_missing_file_is_named(blog):
    assert "nothere.md: no such file" in failure("post", "nothere.md")


@pytest.mark.parametrize("answer", [httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("gone")])
def test_a_broken_connection_says_that_the_post_may_be_there(blog, write, answer):
    blog.answer = answer
    assert "may be there already" in failure("post", write("# T\n\nx"), "--yes")


def test_when_the_site_was_never_reached_nothing_was_sent(blog, write):
    blog.answer = httpx.ConnectError("no route")
    assert "nothing was sent" in failure("post", write("# T\n\nx"), "--yes")


@pytest.mark.parametrize("code", [401, 302])
def test_a_refused_token_names_the_page_that_makes_a_new_one(blog, write, code):
    blog.answer = httpx.Response(code)
    assert "account.cnblogs.com/settings/tokens" in failure("post", write("# T\n\nx"), "--yes")


def test_the_reason_of_a_refusal_is_passed_on_and_a_strange_page_is_no_success(blog):
    blog.answer = httpx.Response(200, json={"value": None, "success": False, "message": "博文不存在"})
    assert "博文不存在" in failure("status", "9")
    blog.answer = httpx.Response(200, text="<html>")
    assert "not from its API" in failure("status", "9")


@pytest.mark.parametrize("given, asked", [("7", {"PostId": 7}), ("https://www.cnblogs.com/demo/p/7", {"Url": "https://www.cnblogs.com/demo/p/7"})])
@pytest.mark.parametrize("code, review", [(0, "waiting"), (1, "approved"), (2, "refused"), (8, 8)])
def test_status_names_the_review(blog, given, asked, code, review):
    blog.answer = httpx.Response(200, json={"value": {"postId": 7, "url": "u", "reviewStatus": code}, "success": True})
    assert cnblogs("status", given)["review"] == review
    assert blog.sent[0][:2] == ("posts/reviewStatus:check", asked)


@pytest.mark.parametrize("given", ["https://evil.example/p/1", "abc", "²"])
def test_status_of_something_else_is_refused_before_any_request(blog, given):
    assert runner.invoke(app, ["cnblogs", "status", given]).exit_code == 2 and not blog.sent

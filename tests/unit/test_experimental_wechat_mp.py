"""`co wechat-mp` (#4271), offline: an invented account that answers in the shapes of WeChat's API reference."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import wechat_mp
from connectonion.cli.main import app

runner = CliRunner()
JPG, PNG, GIF = b"\xff\xd8\xff" + b"0" * 50, b"\x89PNG\r\n\x1a\n" + b"0" * 50, b"GIF89a" + b"0" * 50
ONE = {"media_id": "D1", "update_time": 1790000000,
       "content": {"news_item": [{"title": "旧文", "author": "", "digest": "短", "url": "http://mp.weixin.qq.com/s/tmp"}]}}


@pytest.fixture
def account(monkeypatch, tmp_path):
    """WeChat, with answers a test can replace, and a folder with an article. account.calls holds the requests."""
    account = SimpleNamespace(calls=[], folder=tmp_path, answers={
        "stable_token": {"access_token": "invented-token", "expires_in": 7200},
        "draft/batchget": {"total_count": 1, "item_count": 1, "item": [ONE]},
        "media/uploadimg": {"url": "http://mmbiz.qpic.cn/a/0", "errcode": 0, "errmsg": "ok"},
        "material/add_material": {"media_id": "COVER"}, "draft/add": {"media_id": "D2"}})

    def post(url, params=None, content=None, files=None, timeout=None):
        path = url.removeprefix(wechat_mp.API + "/")
        account.calls.append(SimpleNamespace(path=path, params=params, content=content, files=files))
        answer = account.answers[path]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    monkeypatch.setenv("WECHAT_MP_APP_ID", "wx-invented")
    monkeypatch.setenv("WECHAT_MP_APP_SECRET", "invented-secret")
    monkeypatch.setattr(wechat_mp.httpx, "post", post)
    for name, data in (("cover.png", PNG), ("a.jpg", JPG), ("图 1.png", PNG), ("moving.gif", GIF)):
        (tmp_path / name).write_bytes(data)
    return account


def co(*args):
    result = runner.invoke(app, ["wechat-mp", *map(str, args)])
    return result.exit_code, json.loads(result.stdout) if result.exit_code == 0 else str(result.exception)


def draft(account, text, *more):
    article = account.folder / "post.md"
    article.write_text(text, encoding="utf-8")
    return co("draft", article, "--cover", account.folder / "cover.png", *more)


def saved(account):
    return json.loads(account.calls[-1].content)["articles"][0]


def test_without_yes_nothing_is_sent_and_the_preview_names_the_account(account):
    code, shown = draft(account, "# 标题\n\n正文 ![图](图%201.png)")
    assert code == 0 and account.calls == []
    assert shown["target"] == {"account": "wx-invented"}
    assert shown["body"]["title"] == "标题" and shown["body"]["pictures"] == ["图 1.png"]


def test_a_draft_is_saved_with_uploaded_pictures_and_never_published(account):
    code, made = draft(account, "# 标题\n\n正文 ![图](a.jpg)", "--author", "小葱", "--yes")
    assert code == 0 and made["draft"] == "D2" and made["published"] is False
    assert [call.path for call in account.calls] == [
        "stable_token", "draft/batchget", "media/uploadimg", "material/add_material", "draft/add"]
    article = saved(account)
    assert article["title"] == "标题" and article["author"] == "小葱" and article["thumb_media_id"] == "COVER"
    assert 'src="http://mmbiz.qpic.cn/a/0"' in article["content"] and "<h1>" not in article["content"]


def test_chinese_travels_as_itself_because_wechat_asks_for_no_escapes(account):
    draft(account, "# 标题\n\n正文", "--yes")
    assert "标题".encode() in account.calls[-1].content and b"\\u" not in account.calls[-1].content


def test_a_picture_used_twice_is_uploaded_once_under_a_name_that_fits_its_bytes(account):
    (account.folder / "wrong.png").write_bytes(JPG)
    draft(account, "# T\n\n![](wrong.png) ![](wrong.png)", "--yes")
    uploads = [call.files["media"] for call in account.calls if call.path == "media/uploadimg"]
    assert uploads == [("picture.jpg", JPG)]
    assert saved(account)["content"].count("mmbiz.qpic.cn") == 2


def test_an_outside_link_is_written_out_and_a_wechat_link_stays(account):
    _, shown = draft(account, "# T\n\n[站](https://example.com/x) [文](https://mp.weixin.qq.com/s/1) [上](#top)", "--yes")
    text = saved(account)["content"]
    assert "站 (https://example.com/x)" in text and '<a href="https://mp.weixin.qq.com/s/1">文</a>' in text
    assert len(shown["changed"]) == 2


def test_what_wechat_strips_is_taken_out_and_named(account):
    _, shown = draft(account, "# T\n\n<style>p{color:red}</style>\n\nx\n\n<iframe src='https://example.com'></iframe>")
    assert shown["body"]["changed"] == ["removed <style>", "removed <iframe>"]


def test_front_matter_is_left_out(account):
    draft(account, "---\ntags: [a]\n---\n# T\n\nx", "--yes")
    assert "tags" not in saved(account)["content"]


def test_a_title_of_your_own_keeps_the_heading_in_the_text(account):
    draft(account, "# Long heading\n\nx", "--title", "Short", "--yes")
    assert saved(account)["title"] == "Short" and "<h1>Long heading</h1>" in saved(account)["content"]


@pytest.mark.parametrize("text, more, said", [
    ("# " + "字" * 33 + "\nx", (), "title has 33 characters; WeChat takes 32"),
    ("# T\nx", ("--author", "a" * 17), "author has 17"),
    ("# T\nx", ("--summary", "a" * 121), "summary has 121"),
    ("# T\n" + "字" * 20_000, (), "WeChat takes 19999"),
    ("no heading", (), "add --title"),
    ("# T\n", (), "nothing under its title"),
    ("# T\nx", ("--original", "example.com"), "is no web address"),
    ("# T\n![](https://example.com/a.png)", (), "drops pictures from other sites"),
    ("# T\n![](moving.gif)", (), "moving.gif is gif"),
    ("# T\n![](gone.png)", (), "There is no picture"),
])
def test_what_wechat_would_refuse_is_refused_before_anything_is_sent(account, text, more, said):
    code, error = draft(account, text, *more, "--yes")
    assert code == 1 and said in error and account.calls == []


def test_a_picture_over_the_limit_is_named(account):
    (account.folder / "big.png").write_bytes(PNG + b"0" * wechat_mp.MB)
    code, error = draft(account, "# T\n![](big.png)", "--yes")
    assert code == 1 and "big.png has 1.0 MB" in error and account.calls == []


def test_a_file_in_another_encoding_is_named(account):
    (account.folder / "old.md").write_bytes("# 标题\n正文".encode("gbk"))
    code, error = co("draft", account.folder / "old.md", "--cover", account.folder / "cover.png")
    assert code == 1 and "old.md is not UTF-8" in error


def test_check_names_the_address_to_allow(account):
    account.answers["stable_token"] = {"errcode": 40164, "errmsg": "invalid ip 203.0.113.7, not in whitelist"}
    code, error = co("check")
    assert code == 1 and "203.0.113.7" in error and "IP allowlist" in error


def test_an_account_without_drafts_is_told_so_before_anything_is_uploaded(account):
    account.answers["draft/batchget"] = {"errcode": 48001, "errmsg": "api unauthorized"}
    code, error = draft(account, "# T\n![](a.jpg)", "--yes")
    assert code == 1 and "does not let this account use the draft API" in error
    assert [call.path for call in account.calls] == ["stable_token", "draft/batchget"]


def test_an_answer_lost_on_the_way_sends_the_agent_to_look_first(account):
    account.answers["draft/add"] = httpx.ReadTimeout("slow")
    code, error = draft(account, "# T\nx", "--yes")
    assert code == 1 and "may exist already. Next: co wechat-mp drafts" in error


@pytest.mark.parametrize("answer", [httpx.Response(502, text="<html>"), {}, httpx.Response(200, json=[])])
def test_an_answer_of_a_strange_shape_is_one_line(account, answer):
    account.answers["stable_token"] = answer
    code, error = co("check")
    assert code == 1 and "no usable answer" in error


def test_drafts_lists_title_time_and_link(account):
    code, found = co("drafts", "-n", "5")
    assert code == 0 and found["total"] == 1
    assert found["drafts"][0]["articles"][0]["title"] == "旧文" and found["drafts"][0]["updated"].startswith("2026-09")
    assert json.loads(account.calls[-1].content) == {"offset": 0, "count": 5, "no_content": 1}


def test_an_account_with_no_drafts_works(account):
    account.answers["draft/batchget"] = {"total_count": 0, "item_count": 0}
    assert co("check")[1]["drafts"] == 0 and co("drafts")[1]["drafts"] == []

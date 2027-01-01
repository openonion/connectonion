"""`co zhihu` (#4264), offline. The answers are the examples printed in Zhihu's reference."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api
from connectonion.cli.main import app

runner = CliRunner()
SECRET = "zh-0123456789abcdef"
FOUND = {"Title": "RAG 评测方法综述", "ContentType": "Article", "ContentText": "本文介绍了 ...", "VoteUpCount": 128, "CommentCount": 0,
         "Url": "https://zhuanlan.zhihu.com/p/123456789?utm_medium=openapi_platform", "AuthorName": "张三",
         "AuthorAvatar": "https://picx.example/a.jpg", "AuthorBadge": "", "EditTime": 1710000000, "CommentInfoList": []}
QUESTION = {"Title": "如何理解 AI Agent？", "Url": "https://www.zhihu.com/question/123"}
ANSWER = {"ContentType": "answer", "Url": "https://www.zhihu.com/question/123/answer/456", "Summary": "摘要"}
MINE = {"ContentType": "answer", "CreatedAt": 1745486539, "LikeCount": 128, "Title": "如何理解某个问题？"}


@pytest.fixture
def site(monkeypatch):
    """Zhihu's platform. site.data holds the Data for each path; site.answer replaces a whole answer."""
    site = SimpleNamespace(calls=[], answer=None, settings={"ZHIHU_ACCESS_SECRET": SECRET}, data={
        "content/zhihu_search": {"HasMore": False, "Items": [FOUND]}, "content/hot_list": {"Total": 1, "Items": [QUESTION]},
        "user/question_recommendations": {"Items": [QUESTION]},
        "content/question_answers": {"Items": [ANSWER], "Paging": {"IsEnd": True, "Totals": 1}},
        "user/contents": {"Items": [MINE], "Paging": {"IsEnd": False, "NextOffset": "20", "Totals": 100}},
        "user/creator_content_stats": {"Items": [{"Title": "示例文章", "Metrics": {"ViewCount": 100, "UpvoteCount": 0}}]},
        "quota": [{"APIID": "zhihu_search", "RemainingQuota": 7}]})

    def respond(method, url, params=None, headers=None, **kwargs):
        assert method == "GET" and url.startswith("https://developer.zhihu.com/api/v1/")
        site.calls.append((url.split("/api/v1/")[1], params, headers))
        return site.answer or httpx.Response(200, json={"Code": 0, "Message": "success", "Data": site.data[site.calls[-1][0]]})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", site.settings.get)
    return site


def zhihu(*args):
    result = runner.invoke(app, ["zhihu", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["zhihu", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert SECRET not in str(error)
    return str(error)


def test_search_keeps_the_link_and_the_zeros_and_drops_pictures(site):
    [found] = zhihu("search", "RAG 评测", "-n", "3")["found"]
    assert found["Url"] == FOUND["Url"] and found["CommentCount"] == 0 and found["EditTime"] == "2024-03-09T16:00:00+00:00"
    assert not {"AuthorAvatar", "AuthorBadge", "CommentInfoList"} & set(found)
    assert site.calls[0][:2] == ("content/zhihu_search", {"Query": "RAG 评测", "Count": 3})


def test_every_request_carries_the_secret_and_the_time_it_was_made(site):
    zhihu("hot")
    headers = site.calls[0][2]
    assert headers["Authorization"] == f"Bearer {SECRET}"
    assert abs(int(headers["X-Request-Timestamp"]) - time.time()) < 60


def test_nothing_found_gives_the_reason(site):
    site.data["content/zhihu_search"] = {"Items": [], "EmptyReason": "too short"}
    assert zhihu("search", "x") == {"found": [], "reason": "too short"}


def test_questions_without_a_topic_leave_it_out_so_that_zhihu_uses_the_profile(site):
    assert zhihu("questions")["questions"] == [QUESTION]
    zhihu("questions", "AI Agent", "-n", "20")
    assert [call[1] for call in site.calls] == [{"Count": 5}, {"Query": "AI Agent", "Count": 20}]


@pytest.mark.parametrize("given", ["123", "https://www.zhihu.com/question/123", "https://www.zhihu.com/question/123/answer/9?utm=1"])
def test_answers_takes_a_number_or_a_link(site, given):
    assert zhihu("answers", given) == {"answers": [ANSWER], "in_total": 1}
    assert site.calls[0][1]["QuestionUrl"] == "https://www.zhihu.com/question/123"


def test_an_empty_page_is_not_the_end(site):
    site.data["content/question_answers"] = {"Items": [], "Paging": {"IsEnd": False, "NextOffset": 20}}
    assert zhihu("answers", "123")["next"] == "co zhihu answers 123 -n 20 --offset 20"
    site.data["content/question_answers"]["Paging"].pop("NextOffset")
    assert "did not say where" in zhihu("answers", "123")["next"]


def test_mine_continues_with_the_same_choices(site):
    answer = zhihu("mine", "--type", "answer", "--top", "-n", "20")
    assert answer["next"] == "co zhihu mine --type answer --top -n 20 --offset 20" and answer["in_total"] == 100
    assert site.calls[0][1] == {"ContentType": "answer", "SortField": "like_count", "Limit": 20, "Offset": 0}


def test_one_post_of_mine_has_its_reads(site):
    assert zhihu("mine", "https://zhuanlan.zhihu.com/p/123")["post"]["Metrics"] == {"ViewCount": 100, "UpvoteCount": 0}
    site.data["user/creator_content_stats"] = {"Items": []}
    assert "no numbers" in zhihu("mine", "https://zhuanlan.zhihu.com/p/123")["note"]


def test_quota_is_passed_on(site):
    assert zhihu("quota") == {"today": [{"APIID": "zhihu_search", "RemainingQuota": 7}]}


@pytest.mark.parametrize("code, said", [(20001, "clock"), (30001, "co zhihu quota"), (30002, "co zhihu quota"),
                                        (30003, "do not repeat it"), (90001, "wait a minute"), (10001, "check it")])
def test_each_refusal_names_the_next_step(site, code, said):
    site.answer = httpx.Response(200, json={"Code": code, "Message": "no"})
    assert said in failure("hot")


@pytest.mark.parametrize("status, said", [(401, "co env set ZHIHU_ACCESS_SECRET"), (429, "co zhihu quota"), (500, "HTTP 500")])
def test_a_refusal_as_an_http_status_reads_the_same(site, status, said):
    site.answer = httpx.Response(status, text="no")
    assert said in failure("hot")


@pytest.mark.parametrize("body", ["<html>", "[]", '{"Code": 0, "Data": [1]}'])
def test_an_answer_of_another_shape_is_one_line_and_no_traceback(site, body):
    site.answer = httpx.Response(200, text=body)
    assert "not from its API" in failure("hot")


@pytest.mark.parametrize("args", [("search", " "), ("search", "x", "-n", "11"), ("questions", ""), ("answers", "https://evil.example/question/1"),
                                  ("mine", "http://www.zhihu.com/p/1"), ("mine", "https://evil.example/p/1"), ("mine", "--type", "blog")])
def test_what_zhihu_would_refuse_never_uses_up_a_call(site, args):
    assert runner.invoke(app, ["zhihu", *args]).exit_code == 2
    assert not site.calls

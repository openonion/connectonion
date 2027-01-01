"""`co smzdm` (#4278), offline: Haina's answers as its documentation shows them, cut to the fields read here."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
TAGS = "[{'title': '常卖价', 'price': '¥5999'}, {'title': '历史最低', 'price': '¥5799'}]"
PHONE = {"title": "iPhone 16 Plus", "url": "https://jingfen.jd.com/detail/x.html", "page_price": "5999.0", "price": "¥5999.0",
         "sales_cnt": "null", "comment_cnt": "200000", "mall_name": "京东", "price_tags": TAGS, "shop_name": "自营旗舰店"}
DEAL = {"title": "iPhone 16", "price": "5499元（需用券）", "digital_price": "5499.00", "coupon": "满5000减500", "activity": "",
        "product_buy_step": "领券下单", "pubdate": "2026-12-26 09:00:00", "url": "https://www.smzdm.com/p/1/"}


@pytest.fixture
def haina(monkeypatch):
    """haina.answer is what comes back, haina.status its HTTP status; haina.calls holds path and body of each request."""
    haina = SimpleNamespace(answer={}, status=200, calls=[], settings={"HAINA_API_KEY": "fake-secret"})

    def respond(method, url, *, json, headers, **_):
        haina.calls.append((httpx.URL(url).path, json))
        assert headers["x-api-key"] == "fake-secret"
        if isinstance(haina.answer, bytes):
            return httpx.Response(haina.status, content=haina.answer)
        return httpx.Response(haina.status, json=haina.answer)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: haina.settings.get(name))
    return haina


def rows(*found):
    return {"error_code": 0, "error_msg": "Success", "data": {"rows": list(found)}}


def co(*args):
    result = runner.invoke(app, ["smzdm", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    error = runner.invoke(app, ["smzdm", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def test_search_puts_the_usual_and_lowest_price_beside_todays(haina):
    haina.answer = rows(PHONE)
    [found] = co("search", "iphone16")["results"]
    assert found["price_yuan"] == 5999.0 and found["compare_yuan"] == {"常卖价": 5999.0, "历史最低": 5799.0}
    path, body = haina.calls[0]
    assert path == "/product/v1" and body["product_query"] == "iphone16" and body["request_from"] == "haina"


def test_the_word_null_is_not_a_number_of_sales(haina):
    haina.answer = rows(PHONE)
    assert co("search", "iphone16")["results"][0]["sold"] is None


@pytest.mark.parametrize("tags", ["", "null", "[{'title': 'cut off", "[1, 2]", None])
def test_price_tags_that_cannot_be_read_leave_the_price_standing(haina, tags):
    haina.answer = rows({**PHONE, "price_tags": tags})
    [found] = co("search", "iphone16")["results"]
    assert found["compare_yuan"] is None and found["price_yuan"] == 5999.0


def test_max_counts_what_it_dropped(haina):
    haina.answer = rows(PHONE, {**PHONE, "price": "¥999.0"}, {**PHONE, "price": "到店询价", "page_price": ""})
    answer = co("search", "iphone16", "--max", "1000")
    assert [one["price_yuan"] for one in answer["results"]] == [999.0]
    assert answer["above_the_price_or_without_one"] == 2


def test_a_limit_says_how_many_it_left_out(haina):
    haina.answer = rows(PHONE, PHONE, PHONE)
    assert co("search", "iphone16", "-n", "2")["not_shown"] == 1


def test_a_deal_keeps_its_steps_and_the_price_as_written(haina):
    haina.answer = rows(DEAL)
    answer = co("deals", "iphone16")
    [found] = answer["results"]
    assert (found["price_yuan"], found["price"], found["steps"], found["offer"]) == (5499.0, "5499元（需用券）", "领券下单", None)
    assert "Deals end" in answer["note"] and haina.calls[0][0] == "/hj-search/discount/v2"


def test_likes_never_push_the_dislikes_out(haina):
    def point(kind, number):
        return {"attribute_name": kind, "attribute_value": f"{kind}{number}", "attribute_description": ["a", "b", "c", "d"],
                "dimension": "音质", "count": 2, "list_link": [{"link": "https://example.com/a", "title": "t"}]}
    comments = [point("优点", number) for number in range(9)] + [point("缺点", 1)]
    haina.answer = {"success": True, "error": None, "search_result": [{"entity_name": "耳机", "entity_comments": comments}]}
    [found] = co("reviews", "索尼 WH-1000XM5", "-n", "3")["results"]
    assert len(found["points"]["优点"]) == 3 and found["points"]["缺点"][0]["point"] == "缺点1"
    assert found["points_not_shown"] == {"优点": 6} and found["points"]["缺点"][0]["said"] == ["a", "b", "c"]


def test_top_says_when_no_ranking_matched(haina):
    item = {"title": "防晒霜", "price": 295, "url": "https://go.smzdm.com/x", "platform": "", "best_rank": 83, "boards": ["热门榜"]}
    haina.answer = {"items": [item], "degraded": True, "degradations": ["no_board_matched"]}
    answer = co("top", "防晒霜")
    assert "No ranking" in answer["note"] and answer["results"][0]["best_rank"] == 83 and answer["results"][0]["mall"] is None


def test_nothing_found_says_what_to_try(haina):
    haina.answer = rows()
    assert "exact product name" in co("search", "zzz")["note"]


@pytest.mark.parametrize("status, said", [(401, "co env set HAINA_API_KEY"), (403, "switch this ability on"), (429, "balance")])
def test_a_refused_call_says_what_to_do_and_never_the_key(haina, status, said):
    haina.status, haina.answer = status, {"message": "fake-secret"}
    message = refused("top", "x")
    assert said in message and "Next:" in message and "fake-secret" not in message


@pytest.mark.parametrize("answer, said", [
    (b"<html>", "not its usual answer"),
    ([], "not its usual answer"),
    ({"error_code": 0, "data": ["x"]}, "not its usual answer"),
    ({"error_code": 1001, "error_msg": "参数错误", "data": None}, "参数错误"),
    ({"success": False, "error": "timeout", "search_result": []}, "timeout"),
])
def test_a_strange_or_failed_answer_is_one_line(haina, answer, said):
    haina.answer = answer
    message = refused("search", "x")
    assert said in message and "Next:" in message


@pytest.mark.parametrize("words", ["", "  ", "x" * 201])
def test_words_that_cannot_work_cost_no_call(haina, words):
    assert "1 to 200 characters" in refused("search", words)
    assert not haina.calls


def test_a_missing_key_is_named(haina):
    haina.settings.clear()
    assert "co env set HAINA_API_KEY" in refused("deals", "x")

"""`co mcdonalds` (#4240), offline: a stand-in for McDonald's MCP server with the example answers of its documentation."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()
STORE = "1450123/145012301"
PLACE = ["storeCode", "beCode?", "orderType", "beType"]
TOOLS = {"query-nearby-stores": ["searchType", "beType", "city?", "keyword?"], "query-meals": PLACE, "query-store-coupons": PLACE,
         "query-my-coupons": [], "calculate-price": [*PLACE, "items"], "order-list": [], "list-nutrition-foods": [],
         "create-order": ["storeCode", "beCode?", "beType", "takeWayCode", "items"], "cancel-order": ["orderId", "cancelReasonCode"]}
ANSWERS = {
    "query-nearby-stores": [{"storeCode": "1450123", "beCode": "145012301", "storeName": "望京餐厅", "businessStatus": True}],
    "query-meals": {"categories": [{"name": "人气热卖", "meals": [{"code": "920215", "tags": []}, {"code": "77", "tags": []}]}],
                    "meals": {"920215": {"name": "厚牛堡大套餐", "currentPrice": "55.5", "originalPrice": "65.5"}}},
    "query-store-coupons": [{"title": "小食券", "couponId": "C1", "couponCode": "MCD1", "products": [{"productCode": "920215"}]}],
    "query-my-coupons": '# 您的优惠券列表\n## 9.9元薯你最甜\n<img src="https://x.example/y.jpg?sign=abc">',
    "calculate-price": {"price": 2200, "discount": 150, "takeWayList": [{"code": "eat-in", "name": "堂食"}],
                        "productList": [{"productCode": "920215", "productName": "厚牛堡大套餐", "quantity": 1, "subtotal": 2350}]},
    "create-order": {"orderId": "1030938730000733964700499858", "payH5Url": "https://m.mcd.cn/pay?orderId=1",
                     "orderDetail": {"orderStatus": "待支付", "realTotalAmount": "22"}},
    "order-list": {"list": [{"orderId": "123456789010010", "orderStatus": "订单已取消", "realTotalAmount": "40"}]},
    "cancel-order": {"cancelResult": True},
    "list-nutrition-foods": "[2]{productName,note,energyKcal}:\n 猪柳麦满分,null,308\n 巨无霸,null,526\n ",
}


@pytest.fixture
def server(monkeypatch):
    """server.answers can be replaced by tool: data, or a whole answer in Whole, or an exception. server.calls is what ran."""
    server = SimpleNamespace(answers=dict(ANSWERS), calls=[], types={}, status=200, settings={"MCDONALDS_TOKEN": "fake-secret"},
                             tools=dict(TOOLS))

    def schema(names):
        return {"type": "object", "required": [name for name in names if not name.endswith("?")],
                "properties": {name.rstrip("?"): server.types.get(name.rstrip("?"), {}) for name in names}}

    def respond(method, url, *, json, headers, **_):
        assert headers["Authorization"] == "Bearer fake-secret"
        if server.status != 200 or "id" not in json:
            return httpx.Response(server.status if "id" in json else 202)
        result = {"protocolVersion": "2025-06-18"}
        if json["method"] == "tools/list":
            result = {"tools": [{"name": name, "inputSchema": schema(names)} for name, names in server.tools.items()]}
        if json["method"] == "tools/call":
            name = json["params"]["name"]
            server.calls.append((name, json["params"]["arguments"]))
            answer = server.answers[name]
            if isinstance(answer, Exception):
                raise answer
            whole = answer.body if isinstance(answer, SimpleNamespace) else {"success": True, "code": 200, "data": answer}
            result = {"content": [{"type": "text", "text": whole if isinstance(whole, str) else dumps(whole)}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": json["id"], "result": result})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: server.settings.get(name))
    return server


dumps = json.dumps


def text(*args):
    result = runner.invoke(app, ["mcdonalds", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.stdout


def co(*args):
    return json.loads(text(*args))


def refused(*args):
    error = runner.invoke(app, ["mcdonalds", *args]).exception
    assert isinstance(error, ExperimentError), error
    return str(error)


def names(server):
    return [name for name, _ in server.calls]


def test_the_store_id_from_stores_works_in_menu(server):
    [store] = co("stores", "--city", "北京市", "--near", "望京")
    assert store["store_id"] == STORE
    assert server.calls[0][1] == {"searchType": 2, "beType": 1, "city": "北京市", "keyword": "望京"}
    co("menu", store["store_id"])
    assert server.calls[1][1] == {"storeCode": "1450123", "beCode": "145012301", "orderType": 1, "beType": 1}


def test_the_menu_has_codes_and_prices_and_skips_what_has_no_details(server):
    assert co("menu", STORE) == [{"category": "人气热卖", "meals": [
        {"code": "920215", "name": "厚牛堡大套餐", "yuan": 55.5, "usually_yuan": 65.5, "tags": []}]}]
    assert co("menu", STORE, "--find", "巨无霸") == []


def test_a_cart_counted_in_fen_is_printed_in_yuan(server):
    answer = co("price", STORE, "920215:2")
    assert (answer["to_pay_yuan"], answer["discount_yuan"], answer["items"][0]["yuan"]) == (22.0, 1.5, 23.5)
    assert server.calls[0][1]["items"] == [{"productCode": "920215", "quantity": 2}]


def test_an_order_is_only_shown_until_yes(server):
    preview = co("order", STORE, "920215", "--collect", "eat-in")
    assert preview["target"]["to_pay_yuan"] == 22.0 and "real order" in preview["note"]
    assert names(server) == ["calculate-price"]


def test_an_order_with_yes_is_placed_once_and_leaves_paying_to_a_person(server):
    answer = co("order", STORE, "920215", "--collect", "eat-in", "--coupon", "C1", "--yes")
    assert names(server) == ["query-store-coupons", "calculate-price", "create-order"]
    assert server.calls[-1][1] == {"storeCode": "1450123", "beCode": "145012301", "beType": 1, "takeWayCode": "eat-in", "items": [
        {"productCode": "920215", "quantity": 1, "couponId": "C1", "couponCode": "MCD1"}]}
    assert answer["pay_at"].startswith("https://") and answer["to_pay_yuan"] == 22.0
    assert "Nothing is paid yet" in answer["next"] and "worked out" not in answer["next"]


def test_an_amount_that_changed_is_said(server):
    server.answers["create-order"] = {"orderId": "1", "orderDetail": {"realTotalAmount": "30"}}
    assert "not the 22.0 worked out" in co("order", STORE, "920215", "--collect", "eat-in", "--yes")["next"]


@pytest.mark.parametrize("args, said", [
    (["920215", "--collect", "moon"], "not offered now"),
    (["77", "--collect", "eat-in", "--coupon", "C1"], "not for these meals"),
    (["920215", "--collect", "eat-in", "--coupon", "C9"], "no such coupon"),
])
def test_what_cannot_be_ordered_is_never_sent(server, args, said):
    message = refused("order", STORE, *args, "--yes")
    assert said in message and "Next:" in message and "create-order" not in names(server)


@pytest.mark.parametrize("answer", [httpx.ReadError("gone"), httpx.ReadTimeout("slow"), {}])
def test_an_order_with_an_unclear_end_points_to_the_list_of_orders(server, answer):
    server.answers["create-order"] = answer
    assert "co mcdonalds orders" in refused("order", STORE, "920215", "--collect", "eat-in", "--yes")
    assert names(server).count("create-order") == 1


def test_cancel_waits_for_yes_and_sends_the_reason(server):
    assert "preview" in co("cancel", "1030938730000733964700499858")
    assert not server.calls
    assert co("cancel", "1030938730000733964700499858", "--reason", "duplicate", "--yes") == {"cancelled": "1030938730000733964700499858"}
    assert server.calls[0][1]["cancelReasonCode"] == 2


def test_a_cancel_that_did_not_happen_is_an_error(server):
    server.answers["cancel-order"] = {"cancelResult": False}
    assert "did not cancel" in refused("cancel", "123456789010010", "--yes")


def test_inputs_take_the_type_the_server_asks_for(server):
    server.types = {"beType": {"type": "string"}, "storeCode": {"type": "integer"}}
    co("menu", STORE)
    assert server.calls[0][1]["beType"] == "1" and server.calls[0][1]["storeCode"] == 1450123


@pytest.mark.parametrize("wrapped", [False, True])
def test_your_coupons_are_text_without_the_pictures(server, wrapped):
    body = ANSWERS["query-my-coupons"]
    server.answers["query-my-coupons"] = SimpleNamespace(body={"result": body} if wrapped else body)
    printed = text("coupons")
    assert "9.9元薯你最甜" in printed and "sign=abc" not in printed


def test_nutrition_reads_the_compact_table(server):
    assert co("nutrition", "巨无霸") == [{"productName": "巨无霸", "note": None, "energyKcal": "526"}]
    assert "巨无霸 for a Big Mac" in refused("nutrition", "Big Mac")


def test_orders_are_listed_with_status(server):
    [one] = co("orders")
    assert (one["order_id"], one["status"], one["yuan"]) == ("123456789010010", "订单已取消", 40.0)


def test_mcdonalds_own_reason_is_passed_on(server):
    server.answers["query-meals"] = SimpleNamespace(body={"success": False, "code": 5001, "message": "门店不存在"})
    assert "门店不存在" in refused("menu", STORE)


@pytest.mark.parametrize("data", ["text", ["text"], 7])
def test_an_answer_of_a_strange_shape_is_one_line(server, data):
    server.answers["query-meals"] = data
    assert "does not know" in refused("menu", STORE)


def test_a_tool_that_changed_its_inputs_is_not_called(server):
    server.tools["create-order"] = ["storeCode", "beType", "takeWayCode", "items", "confirmToken"]
    assert "changed its tool create-order" in refused("order", STORE, "920215", "--collect", "eat-in", "--yes")
    assert "create-order" not in names(server)


@pytest.mark.parametrize("args", [["menu", "望京 餐厅"], ["price", STORE, "920215:0"], ["price", STORE, "a b"], ["cancel", "x"]])
def test_input_that_cannot_work_is_refused_before_anything_is_asked(server, args):
    assert "Next:" in refused(*args)
    assert not server.calls


def test_a_refused_token_says_where_to_get_one_and_is_not_printed(server):
    server.status = 401
    message = refused("orders")
    assert "co env set MCDONALDS_TOKEN" in message and "fake-secret" not in message

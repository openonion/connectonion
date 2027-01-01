"""`co luckin` (#4239) against a stand-in for Luckin's MCP server on this computer. No order leaves the test.

The answers copy the examples in Luckin's tool docs (https://open.lkcoffee.com/docs, read 2026-12-25).
"""

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, luckin
from connectonion.cli.main import app

runner = CliRunner()
ORDER = "7639308439653908490"
SHOP = {"deptId": 245062453, "deptName": "AI点单专用", "address": "北京安贞环宇荟", "deptTags": [], "longitude": 116.392435,
        "latitude": 39.982376, "workTimeStart": "00:00", "workTimeEnd": "24:00", "distance": 8.2038, "number": "(No.100070)"}


def value(number, name, selected):
    return {"attributeId": number, "attributeName": name, "selected": selected, "price": 0, "canSelected": 1}


DRINK = {"productId": 17443, "productName": "冬至五养拿铁", "skuCode": "SP11795-00006", "productAttrs": [
    {"attributeId": 122, "attributeName": "温度", "productSubAttrs": [value(429, "热", False), value(428, "冰", True)]},
    {"attributeId": 416, "attributeName": "杯型", "productSubAttrs": [value(719, "大杯", True), value(4050, "超大杯", False)]},
], "initialPrice": 17, "estimatePrice": 13}
PREVIEW = {"aboutTime": 1778751420000, "discountPrice": 13, "shopInfo": SHOP, "productInfoList": [
    {"productId": 17443, "skuCode": "SP11795-00006", "name": "冬至五养拿铁", "amount": 1, "additionDesc": "冰,大杯"}],
    "couponCodeList": ["C1"], "privilegeMoney": 4, "totalInitialPrice": 17}
PLACED = {"orderId": int(ORDER), "orderIdStr": ORDER, "payOrderUrl": "weixin://wxpay/bizpayurl?pr=xxxx",
          "payOrderQrCodeUrl": "https://open.lkcoffee.com/transfer/qrcode?token=xxxx", "discountPrice": 13, "needPay": True}


@pytest.fixture
def shop(monkeypatch):
    """A Luckin server with one store and one drink. answers[tool] replaces what a tool returns."""
    shop = SimpleNamespace(calls=[], methods=[], answers={
        "queryShopList": [SHOP], "searchProductForMcp": [DRINK], "queryProductDetailInfo": DRINK, "previewOrder": PREVIEW,
        "createOrder": PLACED, "queryOrderDetailInfo": {"orderStatusName": "等待取餐", "takeMealCodeInfo": {"code": "123"}},
        "cancelOrder": True}, status=200, drink=copy.deepcopy(DRINK), stream=True)

    def switch(sent):
        shop.drink["skuCode"] += "+"
        for one in shop.drink["productAttrs"]:
            if one["attributeId"] == sent["attrOperationParam"]["attributeId"]:
                for each in one["productSubAttrs"]:
                    each["selected"] = each["attributeId"] == sent["attrOperationParam"]["subAttr"]["attributeId"]
        return copy.deepcopy(shop.drink)

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body=b"", kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Mcp-Session-Id", "session-1")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            shop.methods.append((message["method"], self.headers.get("Mcp-Session-Id")))
            shop.headers = dict(self.headers)
            if shop.status != 200:
                return self.reply(shop.status, b"fake-secret")
            if "id" not in message:
                return self.reply(202)
            if message["method"] == "initialize":
                assert message["params"]["capabilities"] == {}
                return self.answer(message["id"], {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}}})
            name, sent = message["params"]["name"], message["params"]["arguments"]
            shop.calls.append((name, sent))
            data = switch(sent) if name == "switchProduct" and name not in shop.answers else shop.answers[name]
            if data == "dropped":
                return self.reply(502)
            if isinstance(data, dict) and "raw" in data:
                return self.answer(message["id"], data["raw"])
            text = json.dumps({"code": 0, "msg": "success", "data": data, "success": True}, ensure_ascii=False)
            self.answer(message["id"], {"content": [{"type": "text", "text": text}], "isError": False})

        def answer(self, number, result):
            body = json.dumps({"jsonrpc": "2.0", "id": number, "result": result}, ensure_ascii=False)
            if shop.stream:
                ping = json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}})
                return self.reply(200, f"event: message\ndata: {ping}\n\nevent: message\ndata:{body}\n\n".encode(),
                                  "text/event-stream;charset=UTF-8")
            self.reply(200, body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(luckin, "SERVER", f"http://127.0.0.1:{server.server_port}/mcp")
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "fake-secret" if name == "LUCKIN_TOKEN" else None)
    yield shop
    server.shutdown()
    server.server_close()


def run(*args):
    result = runner.invoke(app, ["luckin", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result


def failure(*args):
    error = runner.invoke(app, ["luckin", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-secret" not in str(error) and "Next: co " in str(error)
    return str(error)


def tools(shop):
    return [name for name, _ in shop.calls]


@pytest.mark.parametrize("stream", [True, False])
def test_stores_opens_a_session_and_reads_either_reply_format(shop, stream):
    shop.stream = stream
    assert json.loads(run("stores", "116.392435,39.982376", "--name", "环宇荟").stdout) == [SHOP]
    assert shop.methods == [("initialize", None), ("notifications/initialized", "session-1"), ("tools/call", "session-1")]
    assert shop.headers["Authorization"] == "Bearer fake-secret"
    assert shop.calls == [("queryShopList", {"longitude": 116.392435, "latitude": 39.982376, "deptName": "环宇荟"})]


def test_a_place_is_understood_in_either_order_and_must_be_in_china(shop):
    run("stores", "39.982376,116.392435")
    assert shop.calls[-1][1] == {"longitude": 116.392435, "latitude": 39.982376}
    shop.calls.clear()
    for place in ("151.2,33.8", "39.98", "Beijing", "1,2,3"):
        assert "is not a place in China" in failure("stores", place)
    assert not shop.calls


def test_search_product_and_status_print_luckins_data(shop):
    assert json.loads(run("search", "245062453", "拿铁").stdout) == [DRINK]
    assert json.loads(run("product", "245062453", "17443").stdout) == DRINK
    assert json.loads(run("status", ORDER).stdout)["takeMealCodeInfo"]["code"] == "123"
    assert shop.calls == [("searchProductForMcp", {"deptId": 245062453, "query": "拿铁"}),
                          ("queryProductDetailInfo", {"deptId": 245062453, "productId": 17443}),
                          ("queryOrderDetailInfo", {"orderId": ORDER})]


def test_an_order_previews_the_final_price_and_places_nothing(shop):
    shown = json.loads(run("order", "245062453", "17443", "--remark", "少冰").stdout)
    assert tools(shop) == ["queryProductDetailInfo", "previewOrder"]
    assert shown["body"] == {
        "store": {"id": 245062453, "name": "AI点单专用", "address": "北京安贞环宇荟", "hours": "00:00-24:00"},
        "drinks": [{"name": "冬至五养拿铁", "options": "冰,大杯", "amount": 1}], "list_price": 17, "discount": 4,
        "coupons_used": 1, "price": 13, "ready_at": "2026-05-14T17:37:00+08:00", "remark": "少冰"}
    assert "pays by scanning a code in WeChat" in shown["note"] and "--yes" in shown["next"]


def test_a_confirmed_order_sends_what_was_previewed_and_shows_the_code(shop, tmp_path):
    picture = tmp_path / "pay.png"
    result = run("order", "245062453", "17443", "-n", "2", "--yes", "--qr", str(picture))
    assert tools(shop) == ["queryProductDetailInfo", "previewOrder", "createOrder"]
    item = {"amount": 2, "productId": 17443, "skuCode": "SP11795-00006"}
    assert shop.calls[1][1] == {"deptId": 245062453, "productList": [item]}
    assert shop.calls[2][1] == {"deptId": 245062453, "productList": [item], "longitude": 116.392435,
                                "latitude": 39.982376, "couponCodeList": ["C1"]}
    assert json.loads(result.stdout) == {
        "order_id": ORDER, "price": 13, "needs_payment": True, "wechat_pay_code": PLACED["payOrderUrl"],
        "pay_page": PLACED["payOrderQrCodeUrl"]}
    assert "Scan this with WeChat" in result.stderr and f"Next: co luckin status {ORDER}" in result.stderr
    assert picture.read_bytes().startswith(b"\x89PNG")


def test_an_order_that_needs_no_payment_shows_no_code(shop):
    shop.answers["createOrder"] = {**PLACED, "needPay": False, "payOrderUrl": None}
    result = run("order", "245062453", "17443", "--yes")
    assert json.loads(result.stdout)["needs_payment"] is False
    assert "Scan this" not in result.stderr


def test_options_are_switched_one_by_one_from_the_newest_sku(shop):
    run("order", "245062453", "17443", "--option", "热", "--option", "杯型=超大杯", "--option", "热")
    first, second = [sent for name, sent in shop.calls if name == "switchProduct"]
    assert first["skuCode"] == "SP11795-00006" and second["skuCode"] == "SP11795-00006+"
    assert first["attrOperationParam"] == {"attributeId": 122, "subAttr": {"attributeId": 429, "operation": 3}}
    assert second["attrOperationParam"] == {"attributeId": 416, "subAttr": {"attributeId": 4050, "operation": 3}}
    assert shop.calls[-1][1]["productList"][0]["skuCode"] == "SP11795-00006++"


def test_an_option_already_chosen_is_not_switched(shop):
    run("order", "245062453", "17443", "--option", "冰")
    assert "switchProduct" not in tools(shop)


def test_an_unknown_or_undone_option_stops_before_the_order(shop):
    said = failure("order", "245062453", "17443", "--option", "少糖", "--yes")
    assert "温度: 热, 冰; 杯型: 大杯, 超大杯" in said
    shop.answers["switchProduct"] = DRINK  # Luckin answers, but keeps the old choice
    assert "热 was not kept" in failure("order", "245062453", "17443", "--option", "热", "--yes")
    assert "createOrder" not in tools(shop) and "previewOrder" not in tools(shop)


def test_the_same_option_in_two_groups_asks_which(shop):
    twice = copy.deepcopy(DRINK)
    twice["productAttrs"][1]["productSubAttrs"].append(value(9, "热", False))
    shop.answers["queryProductDetailInfo"] = twice
    assert "group=热" in failure("order", "245062453", "17443", "--option", "热")


def test_an_order_without_an_answer_is_not_sent_twice(shop):
    shop.answers["createOrder"] = "dropped"
    assert "may exist" in failure("order", "245062453", "17443", "--yes")
    assert tools(shop).count("createOrder") == 1


def test_a_missing_qr_folder_stops_before_the_order(shop, tmp_path):
    assert "no folder" in failure("order", "245062453", "17443", "--yes", "--qr", str(tmp_path / "gone" / "pay.png"))
    assert not shop.calls


def test_cancel_previews_then_needs_luckin_to_agree(shop):
    assert json.loads(run("cancel", ORDER).stdout)["target"] == {"order": ORDER}
    assert not shop.calls
    assert json.loads(run("cancel", ORDER, "--yes").stdout) == {"cancelled": ORDER}
    shop.answers["cancelOrder"] = False
    assert f"co luckin status {ORDER}" in failure("cancel", ORDER, "--yes")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_says_where_to_get_a_new_one(shop, status):
    shop.status = status
    said = failure("stores", "116.39,39.98")
    assert "open.lkcoffee.com/mcp" in said and "co env set LUCKIN_TOKEN" in said


@pytest.mark.parametrize("raw,words", [
    ({"content": [{"type": "text", "text": '{"code": 500, "msg": "非法参数 fake-secret", "success": false}'}]}, "非法参数 [redacted]"),
    ({"content": [{"type": "text", "text": "Overflow"}], "isError": True}, "Luckin said: Overflow"),
    ({"content": [{"type": "text", "text": '{"code": 401, "msg": "请登录", "success": false}'}]}, "co env set LUCKIN_TOKEN"),
    ({"content": []}, "no reason given"),
])
def test_a_refusal_inside_a_successful_reply_is_a_failure(shop, raw, words):
    shop.answers["queryShopList"] = {"raw": raw}
    assert words in failure("stores", "116.39,39.98")


def test_a_missing_token_names_the_command_that_saves_it(monkeypatch):
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: None)
    assert "co env set LUCKIN_TOKEN" in failure("stores", "116.39,39.98")

"""`co didi` (#4238) against a stand-in for Didi's MCP server on this computer. No car is called by a test.

The field names and codes are from Didi's tool docs (https://mcp.didichuxing.com/api, read 2026-12-26).
"""

import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, didi
from connectonion.cli.main import app

runner = CliRunner()
SECRET = "fake+secret/1"


def poi(name, lat, lng):
    return {"display_name": name, "address": "路1号", "address_all": f"北京市{name}", "city": "北京市",
            "location": {"lat": lat, "lng": lng}}


PLACES = {"北京南站": [poi("北京南站", 39.865, 116.379), poi("北京南站-南进站口", 39.863, 116.38)],
          "首都机场T3": [poi("首都机场T3航站楼", 40.055, 116.615)]}
CARS = [{"productName": "快车", "productCategory": "1", "priceText": "98"},
        {"productName": "特惠快车", "productCategory": "201", "priceText": "80"}]
PLACED = {"orderId": "ORDER1", "status": "created", "from": {"name": "北京南站"}, "to": {"name": "首都机场T3航站楼"}}
DRIVER = {"statusCode": 1, "statusText": "司机已接单", "driver": {"name": "王师傅", "carPlate": "京A12345"},
          "map": {"distanceKm": "1.2", "eta": "4"}}


@pytest.fixture
def road(monkeypatch, tmp_path):
    """A Didi server. answers[tool] is its structuredContent; "raw", "error" and "plain" replace the reply itself."""
    road = SimpleNamespace(calls=[], methods=[], keys=set(), status=200, stream=True, answers={
        "taxi_estimate": {"traceId": "TRACE1", "items": CARS}, "taxi_create_order": PLACED, "taxi_query_order": DRIVER,
        "taxi_get_driver_location": {"longitude": 116.37, "latitude": 39.86}, "taxi_cancel_order": {"success": True},
        "taxi_generate_ride_app_link": {"raw": {"content": [{"type": "text", "text": "https://v.didi.cn/x"}]}}})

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
            road.keys.add(parse_qs(urlparse(self.path).query)["key"][0])
            road.methods.append((message["method"], self.headers.get("Mcp-Session-Id")))
            if road.status != 200:
                return self.reply(road.status, SECRET.encode())
            if "id" not in message:
                return self.reply(202)
            if message["method"] == "initialize":
                return self.answer(message["id"], result={"protocolVersion": "2025-06-18", "capabilities": {}})
            name, sent = message["params"]["name"], message["params"]["arguments"]
            road.calls.append((name, sent))
            if name == "maps_textsearch" and name not in road.answers:
                text = json.dumps(PLACES.get(sent["keywords"], []), ensure_ascii=False)
                return self.answer(message["id"], result={"content": [{"type": "text", "text": text}]})
            data = road.answers[name]
            if data == "dropped":
                return self.reply(502)
            if "plain" in data:
                return self.reply(200, data["plain"].encode(), "text/plain; charset=utf-8")
            if "error" in data:
                return self.answer(message["id"], error=data["error"])
            self.answer(message["id"], result=data.get("raw") or {
                "content": [{"type": "text", "text": "好的"}], "structuredContent": data})

        def answer(self, number, **answer):
            body = json.dumps({"jsonrpc": "2.0", "id": number, **answer}, ensure_ascii=False)
            if road.stream:
                ping = json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {}})
                return self.reply(200, f"event: message\ndata: {ping}\n\nevent: message\ndata:{body}\n\n".encode(),
                                  "text/event-stream;charset=UTF-8")
            self.reply(200, body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(tmp_path / "co"))
    monkeypatch.setattr(didi, "SERVER", f"http://127.0.0.1:{server.server_port}/mcp-servers")
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: SECRET if name == "DIDI_MCP_KEY" else None)
    yield road
    server.shutdown()
    server.server_close()


def run(*args):
    result = runner.invoke(app, ["didi", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    assert SECRET not in result.output
    return result


def failure(*args):
    result = runner.invoke(app, ["didi", *args])
    error = result.exception
    assert isinstance(error, api.ExperimentError), error
    assert SECRET not in str(error) + result.output and "Next: " in str(error)
    return str(error)


def tools(road):
    return [name for name, _ in road.calls]


@pytest.fixture
def priced(road):
    run("price", "北京南站", "首都机场T3", "--city", "北京")
    road.calls.clear()
    return road


@pytest.mark.parametrize("stream", [True, False])
def test_a_price_opens_a_session_finds_both_places_and_reads_either_reply_format(road, stream):
    road.stream = stream
    shown = json.loads(run("price", "北京南站", "首都机场T3", "--city", "北京").stdout)
    assert road.methods[:3] == [("initialize", None), ("notifications/initialized", "session-1"), ("tools/call", "session-1")]
    assert road.keys == {SECRET}
    assert road.calls == [
        ("maps_textsearch", {"keywords": "北京南站", "city": "北京市"}),
        ("maps_textsearch", {"keywords": "首都机场T3", "city": "北京市"}),
        ("taxi_estimate", {"from_lat": "39.865", "from_lng": "116.379", "from_name": "北京南站",
                           "to_lat": "40.055", "to_lng": "116.615", "to_name": "首都机场T3航站楼"})]
    assert shown["estimate_id"] == "TRACE1" and shown["cars"] == CARS
    assert shown["from"]["address"] == "北京市北京南站"
    assert [one["name"] for one in shown["other_places"]["from"]] == ["北京南站-南进站口"] and not shown["other_places"]["to"]


def test_a_chosen_point_is_used_as_it_stands(road):
    run("price", "北京南站-南进站口@39.863,116.38", "116.48,39.99")
    assert road.calls == [("taxi_estimate", {
        "from_lat": "39.863", "from_lng": "116.38", "from_name": "北京南站-南进站口",
        "to_lat": "39.99", "to_lng": "116.48", "to_name": "116.48,39.99"})]


@pytest.mark.parametrize("given,sent", [("北京市", "北京市"), ("广州", "广州市"), ("延边朝鲜族自治州", "延边朝鲜族自治州")])
def test_a_city_is_sent_by_its_full_name(road, given, sent):
    run("price", "北京南站", "首都机场T3", "--city", given)
    assert road.calls[0][1]["city"] == sent


def test_the_destination_can_be_in_another_city(road):
    run("price", "北京南站", "首都机场T3", "--city", "苏州", "--to-city", "上海")
    assert [sent["city"] for name, sent in road.calls if name == "maps_textsearch"] == ["苏州市", "上海市"]


def test_a_name_needs_a_city_in_chinese_and_a_place_that_exists(road):
    assert "--city 北京" in failure("price", "北京南站", "首都机场T3")
    assert "--city 北京" in failure("price", "北京南站", "首都机场T3", "--city", "Beijing")
    assert not road.calls
    assert "no place called 没有这里" in failure("price", "没有这里", "首都机场T3", "--city", "北京")
    assert "taxi_estimate" not in tools(road)


def test_a_place_search_that_is_not_a_list_shows_what_didi_said(road):
    road.answers["maps_textsearch"] = {"raw": {"content": [{"type": "text", "text": "服务繁忙"}]}}
    assert "服务繁忙" in failure("price", "北京南站", "首都机场T3", "--city", "北京")


def test_estimates_are_private_and_only_the_last_ones_are_kept(road, tmp_path, monkeypatch):
    monkeypatch.setattr(didi, "KEPT", 2)
    for number in range(3):
        road.answers["taxi_estimate"] = {"traceId": f"T{number}", "items": CARS}
        run("price", "39.86,116.37", "39.99,116.48")
    path = tmp_path / "co" / "didi-estimates.json"
    assert list(json.loads(path.read_text(encoding="utf-8"))) == ["T1", "T2"]
    assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0 or os.name == "nt"


def test_an_order_previews_the_trip_the_car_and_the_price_and_calls_nobody(priced):
    shown = json.loads(run("order", "TRACE1", "--car", "快车").stdout)
    assert not priced.calls
    assert shown["body"]["from"]["name"] == "北京南站" and shown["body"]["to"]["name"] == "首都机场T3航站楼"
    assert shown["body"]["cars"] == [CARS[0]] and shown["body"]["priced_at"].endswith("+08:00")
    assert "said yes to this ride" in shown["note"]
    assert "real driver right away" in shown["note"] and "--yes" in shown["next"]


def test_a_confirmed_order_sends_the_estimate_and_names_the_next_command(priced):
    result = run("order", "TRACE1", "--car", "201", "--car", "快车", "--phone", "13800000000", "--yes")
    assert priced.calls == [("taxi_create_order", {
        "estimate_trace_id": "TRACE1", "product_category": "1,201", "caller_car_phone": "13800000000"})]
    assert json.loads(result.stdout) == PLACED
    assert "Next: co didi status ORDER1" in result.stderr


def test_an_order_needs_a_car_from_this_estimate(priced):
    assert "快车 (1) 98, 特惠快车 (201) 80" in failure("order", "TRACE1", "--yes")
    assert "专车 is not in this estimate" in failure("order", "TRACE1", "--car", "快车", "--car", "专车", "--yes")
    assert "No estimate OTHER" in failure("order", "OTHER", "--car", "快车", "--yes")
    assert not priced.calls


def test_an_order_without_an_answer_is_not_sent_twice(priced):
    priced.answers["taxi_create_order"] = "dropped"
    assert "a car may be coming" in failure("order", "TRACE1", "--car", "快车", "--yes")
    assert tools(priced) == ["taxi_create_order"]
    priced.answers["taxi_create_order"] = PLACED
    assert "already sent as an order" in failure("order", "TRACE1", "--car", "快车", "--yes")
    assert tools(priced) == ["taxi_create_order"]
    run("price", "北京南站", "首都机场T3", "--city", "北京")  # a new price of the trip may be ordered
    run("order", "TRACE1", "--car", "快车", "--yes")


def test_an_account_without_password_free_payment_is_told_so_and_offered_the_app(priced):
    priced.answers["taxi_create_order"] = {"plain": f"no permission {SECRET}"}
    said = failure("order", "TRACE1", "--car", "快车", "--yes")
    assert "No car was called" in said and "免密支付" in said and "co didi link TRACE1" in said


def test_an_order_with_no_number_is_a_failure(priced):
    priced.answers["taxi_create_order"] = {"raw": {"content": [{"type": "text", "text": "附近没有车"}]}}
    assert "附近没有车" in failure("order", "TRACE1", "--car", "快车", "--yes")


def test_a_link_opens_the_same_trip(priced):
    assert json.loads(run("link", "TRACE1", "--car", "快车").stdout) == {"text": "https://v.didi.cn/x"}
    assert priced.calls == [("taxi_generate_ride_app_link", {
        "from_lat": "39.865", "from_lng": "116.379", "to_lat": "40.055", "to_lng": "116.615", "product_category": "1"})]


def test_status_adds_where_the_car_is_while_there_is_one(road):
    assert json.loads(run("status", "ORDER1").stdout) == {
        **DRIVER, "driver_location": {"longitude": 116.37, "latitude": 39.86}}
    road.answers["taxi_get_driver_location"] = {"error": {"code": -32011, "message": "x"}}
    assert "no such order" in json.loads(run("status", "ORDER1").stdout)["driver_location"]["error"]
    road.calls.clear()
    road.answers["taxi_query_order"] = {"statusCode": 0, "statusText": "匹配中"}
    assert json.loads(run("status").stdout)["statusCode"] == 0
    assert road.calls == [("taxi_query_order", {})]


def test_a_free_cancel_happens_only_with_yes(road):
    assert json.loads(run("cancel", "ORDER1").stdout)["target"] == {"order": "ORDER1"}
    assert not road.calls
    assert json.loads(run("cancel", "ORDER1", "--reason", "行程有变", "--yes").stdout)["cancelled"] == "ORDER1"
    assert road.calls == [("taxi_cancel_order", {"order_id": "ORDER1", "check_cancel_fee": True, "reason": "行程有变"})]


def test_a_cancel_that_costs_money_stops_until_the_fee_is_accepted(road):
    road.answers["taxi_cancel_order"] = {"success": False, "requiresConfirmation": True, "preCancelFee": "5"}
    said = failure("cancel", "ORDER1", "--yes")
    assert "Not cancelled" in said and "preCancelFee 5" in said and "--accept-fee" in said
    road.answers["taxi_cancel_order"] = {"success": True}
    run("cancel", "ORDER1", "--yes", "--accept-fee")
    assert road.calls[-1][1] == {"order_id": "ORDER1", "check_cancel_fee": True, "confirm_cancel": True}


def test_a_cancel_didi_did_not_confirm_is_a_failure(road):
    for answer, words in (({"success": False}, "did not cancel"), ("dropped", "may be cancelled or not")):
        road.answers["taxi_cancel_order"] = answer
        said = failure("cancel", "ORDER1", "--yes")
        assert words in said and "co didi status ORDER1" in said


@pytest.mark.parametrize("answer,words", [
    ({"error": {"code": -32002, "message": "auth failed"}}, "co env set DIDI_MCP_KEY"),
    ({"error": {"code": -32021, "message": "expired"}}, "co didi price"),
    ({"raw": {"content": [{"type": "text", "text": "code: -32001 limit"}], "isError": True}}, "Wait a minute"),
    ({"error": {"code": -1, "message": f"坏了 {SECRET}"}}, "坏了 [redacted]"),
])
def test_a_refusal_says_what_to_do_next(road, answer, words):
    road.answers["taxi_query_order"] = answer
    assert words in failure("status", "ORDER1")


@pytest.mark.parametrize("status,words", [(401, "co env set DIDI_MCP_KEY"), (404, "HTTP 404"), (500, "HTTP 500")])
def test_a_refused_request_never_shows_the_key(road, status, words):
    road.status = status
    assert words in failure("status")


def test_a_missing_key_names_the_command_that_saves_it(monkeypatch):
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: None)
    assert "co env set DIDI_MCP_KEY" in failure("status")

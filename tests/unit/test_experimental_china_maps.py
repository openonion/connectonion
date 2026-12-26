"""co amap and co baidumap: one set of commands and one output over two providers (#4243).

Offline only. The answers below follow the shapes in each vendor's own pages.
"""

import json

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import china_maps
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()

SOHO = {"name": "望京SOHO", "address": "望京街10号", "location": "116.481030,39.996794", "cityname": "北京市", "citycode": "010"}
COURT = {"id": "B0", "name": "某羽毛球馆", "address": "阜通东大街6号", "location": "116.482000,39.990000", "distance": "760",
         "type": "体育休闲服务;运动场馆;羽毛球场", "cityname": "北京市", "adname": "朝阳区",
         "business": {"opentime_today": "09:00-22:00", "opentime_week": "周一至周日 09:00-22:00", "tel": "010-1", "rating": "4.6", "cost": ""}}
AMAP = {
    "v5/place/text": {"pois": [SOHO]},
    "v5/place/around": {"pois": [COURT, COURT, COURT]},
    "v3/geocode/regeo": {"regeocode": {"addressComponent": {"citycode": "021"}}},
    "v3/geocode/geo": {"geocodes": [{"adcode": "110105"}]},
    "v5/direction/driving": {"route": {"taxi_cost": "46", "paths": [
        {"distance": "13213", "cost": {"duration": "1500", "tolls": "5"}, "steps": [{"instruction": "向东行驶100米右转"}]}]}},
    "v5/direction/transit/integrated": {"route": {"cost": {"taxi_fee": "46"}, "transits": [
        {"distance": "16911", "cost": {"duration": "4377", "transit_fee": "2.5"}, "segments": [
            {"walking": {"distance": "849", "cost": {"duration": "727"}}, "bus": {"buslines": [
                {"name": "地铁14号线", "distance": "15526", "via_num": "8", "cost": {"duration": "3190"},
                 "departure_stop": {"name": "望京"}, "arrival_stop": {"name": "北京南站"}},
                {"name": "another line for the same ride"}]}},
            {"walking": {"distance": "0"}}]}]}},
}
LIVE = {"province": "北京", "city": "朝阳区", "weather": "晴", "temperature": "-2", "winddirection": "北", "windpower": "≤3",
        "humidity": "20", "reporttime": "2026-12-25 17:00:00"}
CAST = {"date": "2026-12-26", "dayweather": "晴", "nightweather": "多云", "daytemp": "4", "nighttemp": "-6", "daywind": "北", "daypower": "1-3"}

SPOT = {"lat": 39.99, "lng": 116.482}
BAIDU = {
    "geocoding/v3/": {"result": {"location": SPOT, "poi_infos": [
        {"name": "望京SOHO", "formatted_address": "望京街10号", "city": "北京市", "location": {"lat": 39.996794, "lng": 116.48103}}]}},
    "place/v3/around": {"results": [
        {"uid": "u1", "name": "某羽毛球馆", "address": "阜通东大街6号", "area": "朝阳区", "city": "北京市", "status": "", "telephone": "010-1",
         "location": SPOT, "detail_info": {"distance": 760, "classified_poi_tag": "运动健身;体育场馆", "shop_hours": "09:00-22:00",
                                           "overall_rating": "4.6", "price": ""}}]},
    "place/v3/region": {"results": [{"name": "北京市"}]},
    "directionlite/v1/driving": {"result": {"routes": [
        {"distance": 13213, "duration": 1500, "toll": 5, "steps": [{"instruction": "向<b>东</b>行驶100米"}]}]}},
    "directionlite/v1/transit": {"result": {"taxi": {"detail": [{"total_price": "46"}]}, "routes": [
        {"distance": 16911, "duration": 4377, "price": 2.5, "steps": [
            [{"distance": 849, "duration": 727, "vehicle": {"name": ""}}],
            [{"distance": 15526, "duration": 3190, "vehicle": {"name": "地铁14号线", "start_name": "望京", "end_name": "北京南站", "stop_num": 9}}]]}]}},
    "weather/v1/": {"result": {"location": {"province": "北京市", "city": "北京市", "name": "朝阳", "id": "110105"},
                               "now": {"text": "晴", "temp": -2, "rh": 999999, "wind_dir": "北风", "wind_class": "2级", "uptime": "20261225170000"},
                               "forecasts": [{"date": "2026-12-26", "text_day": "晴", "text_night": "多云", "high": 4, "low": -6,
                                              "wd_day": "北风", "wc_day": "<3级"}]}},
}


@pytest.fixture
def calls(monkeypatch):
    captured = []

    def respond(method, url, params=None, **kwargs):
        path = url.split(".com/", 1)[1]
        captured.append((path, params))
        if "amap" in url:
            if path == "v3/weather/weatherInfo":
                part = {"lives": [LIVE]} if params["extensions"] == "base" else {"forecasts": [{"casts": [CAST]}]}
                return httpx.Response(200, json={"status": "1", **part})
            return httpx.Response(200, json={"status": "1", "infocode": "10000", **AMAP[path]})
        return httpx.Response(200, json={"status": 0, **BAIDU[path]})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: "secret-key")
    return captured


def run(*args):
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def shape(value):
    if isinstance(value, dict):
        return {name: shape(part) for name, part in value.items()}
    return [shape(value[0])] if isinstance(value, list) and value else None


@pytest.mark.parametrize("args", [
    ("place", "羽毛球馆", "--near", "望京SOHO", "-n", "1"),
    ("route", "望京SOHO", "北京南站", "--steps"),
    ("route", "望京SOHO", "北京南站", "--by", "transit"),
    ("weather", "北京朝阳区"),
])
def test_both_vendors_answer_in_the_same_shape(args, calls):
    assert shape(run("amap", *args)) == shape(run("baidumap", *args))


def test_a_place_says_where_it_is_and_when_it_is_open(calls):
    answer = run("amap", "place", "羽毛球馆", "--near", "望京SOHO", "--city", "北京", "-n", "2")
    assert answer["near"] == {"name": "望京SOHO", "address": "望京街10号", "city": "北京市", "location": {"lat": 39.996794, "lng": 116.48103}}
    assert len(answer["places"]) == 2
    first = answer["places"][0]
    assert (first["distance_m"], first["hours_today"], first["phone"], first["rating"]) == (760, "09:00-22:00", "010-1", 4.6)
    assert first["price_yuan"] is None  # an empty string is not a price of nothing
    assert calls[0][1]["city_limit"] == "true"
    assert calls[1][1]["location"] == "116.48103,39.996794"


def test_coordinates_work_in_either_order_and_cost_no_lookup(calls):
    run("amap", "place", "景点", "--near", "39.996794,116.48103")
    run("amap", "place", "景点", "--near", "116.48103,39.996794")
    assert [path for path, _ in calls] == ["v5/place/around"] * 2
    assert calls[0][1]["location"] == calls[1][1]["location"] == "116.48103,39.996794"


def test_baidu_is_asked_for_the_same_coordinates_amap_uses(calls):
    run("baidumap", "place", "景点", "--near", "39.996794,116.48103", "--page", "2")
    params = calls[-1][1]
    assert (params["location"], params["coord_type"], params["ret_coordtype"]) == ("39.996794,116.48103", 2, "gcj02ll")
    assert params["page_num"] == 1  # Baidu counts pages from 0


def test_an_area_in_baidus_answer_is_not_a_place(calls):
    assert run("baidumap", "place", "北京")["places"] == []


@pytest.mark.parametrize("gps,gcj02", [  # reference pairs from the eviltransform project's tests
    ((31.1774276, 121.5272106), (31.17530398364597, 121.531541859215)),
    ((22.543847, 113.912316), (22.540796131694766, 113.9171764808363)),
    ((39.911954, 116.377817), (39.91334545536069, 116.38404722455657)),
])
def test_gps_moves_a_point_by_what_china_shifts_it(gps, gcj02):
    assert china_maps.gps_to_gcj02(*gps) == pytest.approx(gcj02, abs=1e-6)


def test_a_name_is_not_read_as_coordinates():
    assert china_maps.coordinates("39.99,116.48", gps=False) == {"lat": 39.99, "lng": 116.48}
    assert china_maps.coordinates("望京SOHO") is None


def test_a_point_outside_china_names_the_google_command():
    with pytest.raises(ExperimentError, match="co maps"):
        china_maps.coordinates("1.28,103.85")


def test_a_transit_route_lists_each_ride_and_what_it_costs(calls):
    way = run("amap", "route", "望京SOHO", "31.2304,121.4737", "--mode", "transit")["routes"][0]
    assert (way["duration_min"], way["fare_yuan"], way["taxi_yuan"]) == (73, 2.5, 46)
    assert way["legs"] == [
        {"by": "walk", "distance_m": 849, "duration_min": 12},
        {"by": "地铁14号线", "distance_m": 15526, "duration_min": 53, "from": "望京", "to": "北京南站", "stops": 9}]
    assert (calls[-1][1]["city1"], calls[-1][1]["city2"]) == ("010", "021")


def test_turn_by_turn_only_when_asked_and_without_markup(calls):
    assert "steps" not in run("baidumap", "route", "a", "b")["routes"][0]
    assert run("baidumap", "route", "a", "b", "--steps")["routes"][0]["steps"] == ["向东行驶100米"]


def test_weather_takes_an_adcode_and_drops_baidus_no_reading_mark(calls):
    answer = run("baidumap", "weather", "110105")
    assert calls[-1][1]["district_id"] == "110105" and len(calls) == 1
    assert answer["now"]["humidity_pct"] is None and answer["now"]["temperature_c"] == -2
    assert run("amap", "weather", "110105")["now"]["wind"] == "北 ≤3级"


@pytest.mark.parametrize("name,answer,said", [
    ("amap", {"status": "0", "infocode": "10044", "info": "USER_DAILY_QUERY_OVER_LIMIT"}, "allowance is used up"),
    ("amap", {"status": "0", "infocode": "10009", "info": "USERKEY_PLAT_NOMATCH"}, "Web服务"),
    ("amap", {"status": "0", "infocode": "10021", "info": "CUQPS_HAS_EXCEEDED_THE_LIMIT"}, "wait a few seconds"),
    ("amap", {"status": "0", "infocode": "20803", "info": "OVER_DIRECTION_RANGE"}, "OVER_DIRECTION_RANGE"),
    ("baidumap", {"status": 302, "message": "天配额超限"}, "allowance is used up"),
    ("baidumap", {"status": 210, "message": "APP IP校验失败"}, "whitelist"),
])
def test_a_refusal_says_what_to_do_and_never_the_key(name, answer, said, calls, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *args, **kwargs: httpx.Response(200, json=answer))
    result = runner.invoke(app, [name, "place", "景点", "--near", "39.99,116.48"])
    assert result.exit_code == 1 and isinstance(result.exception, ExperimentError)
    assert said in str(result.exception) and "secret-key" not in str(result.exception)


def test_a_name_nobody_knows_says_what_to_try(calls, monkeypatch):
    for name, answer in (("amap", {"status": "1", "pois": []}), ("baidumap", {"status": 1, "msg": "Internal Service Error:无相关结果"})):
        monkeypatch.setattr(httpx, "request", lambda *args, _answer=answer, **kwargs: httpx.Response(200, json=_answer))
        result = runner.invoke(app, [name, "place", "景点", "--near", "nowhere"])
        assert "--city" in str(result.exception), name

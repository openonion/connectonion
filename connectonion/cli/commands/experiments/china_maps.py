"""Amap (高德地图) and Baidu Maps (百度地图): places, routes and weather in mainland China (#4243).

Google Maps is thin there, so `co maps` cannot answer "badminton near me" in
Beijing. Both groups take the same options and print the same JSON, built here
from each vendor's web service API and the user's own key. Coordinates go in
and come out as GCJ-02, the system maps in China use; Baidu's own BD-09 never
leaves this file, because each request asks Baidu for GCJ-02.
"""

import math
import re

import typer

from .api import ISSUES, ExperimentError, emit, group, key, request

MODES = ("drive", "transit", "walk", "bicycle")
PAGE = 20  # both vendors accept 20 results a page; Baidu refuses fewer than 10
_PAIR = re.compile(r"\s*(\d+(?:\.\d+)?)\s*[,，]\s*(\d+(?:\.\d+)?)\s*")


def _number(value):
    """Vendors send numbers as strings, and '' or [] when there is none."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def _minutes(seconds):
    seconds = _number(seconds)
    return None if seconds is None else round(seconds / 60)


def _spot(lat, lng) -> dict:
    return {"lat": round(float(lat), 6), "lng": round(float(lng), 6)}


def gps_to_gcj02(lat: float, lng: float) -> tuple:
    """WGS-84 to GCJ-02 by the published approximation, good to a few metres."""
    x, y = lng - 105.0, lat - 35.0
    waves = (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
    north = (-100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x)) + waves
             + (20 * math.sin(y * math.pi) + 40 * math.sin(y / 3 * math.pi)) * 2 / 3
             + (160 * math.sin(y / 12 * math.pi) + 320 * math.sin(y * math.pi / 30)) * 2 / 3)
    east = (300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x)) + waves
            + (20 * math.sin(x * math.pi) + 40 * math.sin(x / 3 * math.pi)) * 2 / 3
            + (150 * math.sin(x / 12 * math.pi) + 300 * math.sin(x / 30 * math.pi)) * 2 / 3)
    axis, eccentricity = 6378245.0, 0.00669342162296594323
    radians = lat / 180 * math.pi
    magic = 1 - eccentricity * math.sin(radians) ** 2
    north = north * 180 / ((axis * (1 - eccentricity)) / (magic * math.sqrt(magic)) * math.pi)
    east = east * 180 / (axis / math.sqrt(magic) * math.cos(radians) * math.pi)
    return lat + north, lng + east


def coordinates(text: str, gps: bool = False):
    """'39.99,116.48' or '116.48,39.99' as a GCJ-02 spot, or None when text is a name.

    The order needs no option: in China longitude is 73 to 136 and latitude 3 to 54.
    """
    pair = _PAIR.fullmatch(text)
    if not pair:
        return None
    lat, lng = sorted(float(value) for value in pair.groups())
    if not (3 <= lat <= 54 and 73 <= lng <= 136):
        raise ExperimentError(f"{text} is not in China. Next: co maps place --help (Google Maps, for elsewhere)")
    return _spot(*(gps_to_gcj02(lat, lng) if gps else (lat, lng)))


class Amap:
    command, source, setting = "amap", "高德地图 (Amap)", "AMAP_MAPS_API_KEY"
    console = "https://console.amap.com"
    allowance = ("a verified individual gets 5,000 place searches, 5,000 weather calls and 150,000 basic calls a month, "
                 "for personal study and research only; companies and commercial use need a licence from Amap")
    # https://lbs.amap.com/api/webservice/guide/tools/info
    refused = {
        "10001": "the key is wrong or expired",
        "10002": "the key has no access to this service",
        "10005": "this machine's IP address is not on the key's whitelist",
        "10007": "the key requires a digital signature, which co does not send; turn that off for the key",
        "10009": "the key was made for another platform; make one whose service platform is Web服务",
        "10012": "the account has no access to this service; check its identity verification",
        "10013": "the key was deleted",
        "10026": "the account is blocked",
    }
    spent = {"10003", "10044", "40000", "40002"}
    too_fast = {"10004", "10014", "10015", "10016", "10019", "10020", "10021"}

    def call(self, path: str, **params) -> dict:
        data = request("https://restapi.amap.com/" + path, params={"key": key(self.setting), **params})
        if str(data.get("status")) != "1":
            _refuse(self, str(data.get("infocode") or ""), data.get("info"))
        return data

    def find(self, query: str, near, city, radius: int, page: int) -> list:
        listing = {"keywords": query, "show_fields": "business", "page_size": PAGE, "page_num": page}
        if near:
            data = self.call("v5/place/around", location=_lng_lat(near), radius=radius, **listing)
        else:
            data = self.call("v5/place/text", region=city, city_limit="true" if city else None, **listing)
        return [self._place(found) for found in data.get("pois") or [] if found.get("location")]

    def _place(self, found: dict) -> dict:
        extra = found.get("business") or {}
        lng, lat = found["location"].split(",")
        return _place(
            name=found.get("name"), address=found.get("address"), district=found.get("adname"),
            city=found.get("cityname"), distance_m=_number(found.get("distance")), type=found.get("type"),
            hours_today=extra.get("opentime_today"), hours=extra.get("opentime_week"), phone=extra.get("tel"),
            rating=_number(extra.get("rating")), price_yuan=_number(extra.get("cost")),
            location=_spot(lat, lng), id=found.get("id"),
        )

    def locate(self, name: str, city) -> dict:
        found = (self.call("v5/place/text", keywords=name, region=city, city_limit="true" if city else None,
                           page_size=1).get("pois") or [None])[0]
        if not found or not found.get("location"):
            _unknown(self, name)
        lng, lat = found["location"].split(",")
        return {"name": found["name"], "address": found.get("address") or None, "city": found.get("cityname") or None,
                "location": _spot(lat, lng), "citycode": found.get("citycode")}

    def _citycode(self, stop: dict) -> str:
        if stop.get("citycode"):
            return stop["citycode"]
        there = self.call("v3/geocode/regeo", location=_lng_lat(stop["location"]))
        return there["regeocode"]["addressComponent"].get("citycode") or None

    def route(self, start: dict, end: dict, mode: str, steps: bool) -> list:
        ends = {"origin": _lng_lat(start["location"]), "destination": _lng_lat(end["location"]), "show_fields": "cost"}
        if mode == "transit":
            route = self.call("v5/direction/transit/integrated", city1=self._citycode(start),
                              city2=self._citycode(end), **ends)["route"]
            taxi = _number((route.get("cost") or {}).get("taxi_fee") or route.get("taxi_cost"))
            return [self._transit(way, taxi) for way in route.get("transits") or []]
        service = {"drive": "driving", "walk": "walking", "bicycle": "bicycling"}[mode]
        route = self.call("v5/direction/" + service, **ends)["route"]
        return [_way(
            distance_m=_number(way.get("distance")),
            duration_min=_minutes((way.get("cost") or {}).get("duration") or way.get("duration")),
            toll_yuan=_number((way.get("cost") or {}).get("tolls")), taxi_yuan=_number(route.get("taxi_cost")),
            steps=[step.get("instruction") for step in way.get("steps") or []] if steps else None,
        ) for way in route.get("paths") or []]

    def _transit(self, way: dict, taxi) -> dict:
        legs = []
        for part in way.get("segments") or []:
            walk = part.get("walking") or {}
            if _number(walk.get("distance")):
                legs.append(_leg("walk", walk.get("distance"), (walk.get("cost") or {}).get("duration") or walk.get("duration")))
            # The lines of one segment are alternatives for the same ride; the first is the vendor's pick.
            line = ((part.get("bus") or {}).get("buslines") or [None])[0]
            if line:
                passed = _number(line.get("via_num"))
                legs.append(_leg(line.get("name"), line.get("distance"), (line.get("cost") or {}).get("duration"),
                                 line.get("departure_stop"), line.get("arrival_stop"),
                                 None if passed is None else passed + 1))
            train = part.get("railway") or {}
            if train.get("name"):
                legs.append(_leg(f"{train['name']} {train.get('trip') or ''}".strip(), train.get("distance"), train.get("time"),
                                 train.get("departure_stop"), train.get("arrival_stop")))
            cab = part.get("taxi") or {}
            if _number(cab.get("distance")):
                legs.append(_leg("taxi", cab.get("distance"), cab.get("drivetime"),
                                 {"name": cab.get("startname")}, {"name": cab.get("endname")}))
        cost = way.get("cost") or {}
        return _way(distance_m=_number(way.get("distance")), duration_min=_minutes(cost.get("duration")),
                    fare_yuan=_number(cost.get("transit_fee")), taxi_yuan=taxi, legs=legs)

    def weather(self, place: str) -> dict:
        area = {"adcode": place, "name": None}
        if not re.fullmatch(r"\d{6}", place):
            found = (self.call("v3/geocode/geo", address=place).get("geocodes") or [None])[0]
            if not found:
                _unknown(self, place)
            area["adcode"] = found["adcode"]
        now = (self.call("v3/weather/weatherInfo", city=area["adcode"], extensions="base").get("lives") or [{}])[0]
        ahead = (self.call("v3/weather/weatherInfo", city=area["adcode"], extensions="all").get("forecasts") or [{}])[0]
        area["name"] = " ".join(part for part in (now.get("province"), now.get("city")) if part) or None
        return {
            "area": area,
            "now": {"text": now.get("weather"), "temperature_c": _number(now.get("temperature")),
                    "humidity_pct": _number(now.get("humidity")),
                    "wind": _join(now.get("winddirection"), now.get("windpower"), "级"), "reported": now.get("reporttime")},
            "forecast": [{"date": day.get("date"), "day": day.get("dayweather"), "night": day.get("nightweather"),
                          "high_c": _number(day.get("daytemp")), "low_c": _number(day.get("nighttemp")),
                          "wind": _join(day.get("daywind"), day.get("daypower"), "级")} for day in ahead.get("casts") or []],
        }


class Baidu:
    command, source, setting = "baidumap", "百度地图 (Baidu Maps)", "BAIDU_MAPS_API_KEY"
    console = "https://lbsyun.baidu.com/apiconsole/key"
    allowance = ("an individual gets 100 place searches and 5,000 address lookups a day, for non-commercial use; "
                 "commercial use needs a licence from Baidu")
    # https://lbs.baidu.com/docs/webapi?title=placev3%2Fguide%2Fwebservice-placeapiV3%2Fuse
    refused = {
        "3": "the key has no access to this service",
        "5": "the key is wrong or missing",
        "9": "this service needs an extra permission from Baidu",
        "200": "the key is wrong",
        "201": "the key was switched off in the console",
        "202": "the key was removed by Baidu",
        "203": "the key was made for another platform; make one of type 服务端",
        "210": "this machine's IP address is not on the key's whitelist",
        "211": "the key requires an SN signature, which co does not send; use an IP whitelist for the key",
        "240": "this service is not switched on for the key",
    }
    spent = {"4", "301", "302"}
    too_fast = {"401", "402"}

    def call(self, path: str, **params) -> dict:
        data = request("https://api.map.baidu.com/" + path, params={"ak": key(self.setting), "output": "json", **params})
        if str(data.get("status")) != "0":
            _refuse(self, str(data.get("status")), data.get("message") or data.get("msg"))
        return data

    def find(self, query: str, near, city, radius: int, page: int) -> list:
        listing = {"query": query, "scope": 2, "page_size": PAGE, "page_num": page - 1, "ret_coordtype": "gcj02ll"}
        if near:  # coord_type 2 is GCJ-02
            data = self.call("place/v3/around", location=_lat_lng(near), radius=radius, radius_limit="true",
                             coord_type=2, **listing)
        else:
            data = self.call("place/v3/region", region=city or "全国", region_limit="true" if city else None, **listing)
        # A query that names an area answers with areas, which have no location of their own.
        return [self._place(found) for found in data.get("results") or [] if found.get("location")]

    def _place(self, found: dict) -> dict:
        extra = found.get("detail_info") or {}
        return _place(
            name=found.get("name"), address=found.get("address"), district=found.get("area"), city=found.get("city"),
            distance_m=_number(extra.get("distance")), type=extra.get("classified_poi_tag") or extra.get("label"),
            hours=extra.get("shop_hours"), phone=found.get("telephone"), rating=_number(extra.get("overall_rating")),
            price_yuan=_number(extra.get("price")), status=found.get("status"),
            location=_spot(found["location"]["lat"], found["location"]["lng"]), id=found.get("uid"),
        )

    def locate(self, name: str, city) -> dict:
        try:
            result = self.call("geocoding/v3/", address=name, city=city, ret_coordtype="gcj02ll", extension_poi_infos="true")
        except ExperimentError as error:
            if error.status != "1":  # 1 is how the geocoder says it found nothing
                raise
            _unknown(self, name)
        found = ((result.get("result") or {}).get("poi_infos") or result.get("poi_infos") or [result.get("result") or {}])[0]
        if not found.get("location"):
            _unknown(self, name)
        return {"name": found.get("name") or name, "address": found.get("formatted_address") or None,
                "city": found.get("city") or None, "location": _spot(found["location"]["lat"], found["location"]["lng"])}

    def route(self, start: dict, end: dict, mode: str, steps: bool) -> list:
        service = {"drive": "driving", "transit": "transit", "walk": "walking", "bicycle": "riding"}[mode]
        result = self.call("directionlite/v1/" + service, origin=_lat_lng(start["location"]),
                           destination=_lat_lng(end["location"]), coord_type="gcj02", ret_coordtype="gcj02",
                           steps_info=1)["result"]
        fares = _flat([(result.get("taxi") or {}).get("detail") or {}])  # day fare first, then night
        taxi = _number(fares[0].get("total_price")) if fares else None
        return [_way(
            distance_m=_number(way.get("distance")), duration_min=_minutes(way.get("duration")),
            toll_yuan=_number(way.get("toll")), fare_yuan=_number(way.get("price")), taxi_yuan=taxi,
            legs=[self._leg(step) for step in _flat(way.get("steps"))] if mode == "transit" else None,
            steps=[re.sub(r"<[^>]+>", "", step.get("instruction") or "") for step in way.get("steps") or []]
            if steps and mode != "transit" else None,
        ) for way in result.get("routes") or []]

    def _leg(self, step: dict) -> dict:
        ride = step.get("vehicle") or {}
        if not ride.get("name"):
            return _leg("walk", step.get("distance"), step.get("duration"))
        return _leg(ride["name"], step.get("distance"), step.get("duration"), {"name": ride.get("start_name")},
                    {"name": ride.get("end_name")}, _number(ride.get("stop_num")))

    def weather(self, place: str) -> dict:
        if re.fullmatch(r"\d{6}", place):
            where = {"district_id": place}
        else:
            where = {"location": _lng_lat(self.locate(place, None)["location"]), "coordtype": "gcj02"}
        result = self.call("weather/v1/", data_type="all", **where)["result"]
        area, now = result.get("location") or {}, result.get("now") or {}
        return {
            "area": {"adcode": str(area.get("id") or "") or None,
                     "name": " ".join(dict.fromkeys(part for part in (area.get("province"), area.get("city"), area.get("name")) if part)) or None},
            "now": {"text": now.get("text"), "temperature_c": _reading(now.get("temp")), "humidity_pct": _reading(now.get("rh")),
                    "wind": _join(now.get("wind_dir"), now.get("wind_class")), "reported": now.get("uptime")},
            "forecast": [{"date": day.get("date"), "day": day.get("text_day"), "night": day.get("text_night"),
                          "high_c": _reading(day.get("high")), "low_c": _reading(day.get("low")),
                          "wind": _join(day.get("wd_day"), day.get("wc_day"))} for day in result.get("forecasts") or []],
        }


def _lng_lat(spot: dict) -> str:
    return f"{spot['lng']},{spot['lat']}"


def _lat_lng(spot: dict) -> str:
    return f"{spot['lat']},{spot['lng']}"


def _flat(steps) -> list:
    """Baidu wraps each transit step in a list of its own; its page describes a flat list."""
    return [step for item in steps or [] for step in (item[:1] if isinstance(item, list) else [item])]


def _reading(value):
    return None if value in (999999, "999999") else _number(value)  # Baidu's mark for "no reading"


def _join(direction, force, unit: str = "") -> str:
    return " ".join(str(part) for part in (direction, f"{force}{unit}" if force else None) if part) or None


def _place(**known) -> dict:
    """One place in the shape both vendors share; a null is something the map does not say."""
    order = ("name", "address", "district", "city", "distance_m", "type", "status", "hours_today", "hours", "phone",
             "rating", "price_yuan", "location", "id")
    return {name: known.get(name) if known.get(name) not in ("", []) else None for name in order}


def _way(*, distance_m, duration_min, toll_yuan=None, fare_yuan=None, taxi_yuan=None, legs=None, steps=None) -> dict:
    way = {"distance_m": distance_m, "duration_min": duration_min, "toll_yuan": toll_yuan, "fare_yuan": fare_yuan,
           "taxi_yuan": taxi_yuan}
    if legs is not None:
        way["legs"] = legs
    if steps is not None:
        way["steps"] = steps
    return way


def _leg(by: str, distance, seconds, start=None, end=None, stops=None) -> dict:
    leg = {"by": by, "distance_m": _number(distance), "duration_min": _minutes(seconds)}
    if start or end:
        leg.update({"from": (start or {}).get("name"), "to": (end or {}).get("name")})
    if stops is not None:
        leg["stops"] = stops
    return leg


def _unknown(vendor, name: str):
    raise ExperimentError(f"{vendor.source} found no place called {name}. Next: use its Chinese name, add --city, "
                          "or give coordinates")


def _refuse(vendor, code: str, reason):
    """Both vendors answer HTTP 200 with their own code; say what it means for the key's owner."""
    if code in vendor.spent:
        said = f"the key's allowance is used up ({vendor.allowance}). Next: wait for it to reset, or see {vendor.console}"
    elif code in vendor.too_fast:
        said = "too many requests at once. Next: wait a few seconds and run it again"
    elif code in vendor.refused:
        said = f"{vendor.refused[code]}. Check it at {vendor.console}. Next: co env set {vendor.setting} <value> --secret"
    else:
        said = f"{reason or 'no reason given'}. Next: co {vendor.command} --help"
    raise ExperimentError(f"{vendor.source} refused the request (code {code or 'unknown'}): {said}", status=code)


def _connect(vendor, key_type: str) -> typer.Typer:
    """The three commands, the same for either vendor, so an agent can switch between them."""
    name = vendor.command
    app = group(name, f"{vendor.source}: places, routes and weather in mainland China.", "", 'place 羽毛球馆 --near 望京SOHO')
    app.info.help = (
        f"Experimental: {vendor.source}: find places nearby with opening hours and phone, routes and weather in mainland "
        f"China. Read-only. Problems? Write to aaron@openonion.ai or open {ISSUES}. "
        f"Setup: make a {key_type} key at {vendor.console}, then co env set {vendor.setting} <value> --secret. "
        f"Requests count against that key's account: {vendor.allowance}. "
        "Coordinates are GCJ-02, not GPS. Chinese names find the most."
    )
    gps = typer.Option(False, "--gps", help="The coordinates given are from GPS (WGS-84); convert them first")

    def spot(text: str, city, from_gps: bool) -> dict:
        there = coordinates(text, from_gps)
        return {"name": None, "address": None, "city": None, "location": there} if there else vendor.locate(text, city)

    def shown(stop: dict) -> dict:
        return {part: stop[part] for part in ("name", "address", "city", "location")}

    @app.command("place", epilog=f"Example: co {name} place 羽毛球馆 --near 望京SOHO --city 北京  |  "
                                 f"co {name} place 电竞馆 --near 31.2304,121.4737 --radius 2000 -n 5")
    def place(
        query: str = typer.Argument(..., help="What to look for, such as 羽毛球馆, 景点 or 电竞馆"),
        near: str = typer.Option(None, help="Search around this place: a name, or coordinates in either order"),
        city: str = typer.Option(None, help="City to keep to, in Chinese; with --near, the city of that place"),
        radius: int = typer.Option(3000, min=100, max=50000, help="Metres around --near"),
        limit: int = typer.Option(10, "--limit", "-n", min=1, max=PAGE, help="How many of the page's places to print"),
        page: int = typer.Option(1, min=1, max=10, help=f"Page of {PAGE} places"),
        from_gps: bool = gps,
    ):
        """Find places, with address, distance, opening hours, phone and rating. Read-only.

        Not always nearest first: see distance_m. A null is something the map does not say.
        "near" shows the place searched around.
        """
        center = spot(near, city, from_gps) if near else None
        found = vendor.find(query, center and center["location"], city, radius, page)
        emit({"source": vendor.source, "coordinates": "GCJ-02", "near": center and shown(center), "places": found[:limit]})

    @app.command("route", epilog=f"Example: co {name} route 北京南站 首都机场T3航站楼 --mode transit  |  "
                                 f"co {name} route 39.9959,116.4811 三里屯太古里 --mode walk --steps")
    def route(
        origin: str = typer.Argument(..., help="Start: a place name, or coordinates in either order"),
        destination: str = typer.Argument(..., help="End: a place name, or coordinates in either order"),
        mode: str = typer.Option("drive", "--mode", "--by", help=", ".join(MODES)),
        city: str = typer.Option(None, help="The city both names are in, in Chinese"),
        steps: bool = typer.Option(False, "--steps", help="Add turn-by-turn directions; transit always lists its legs"),
        from_gps: bool = gps,
    ):
        """Distance, time and cost between two places, now. Read-only.

        "from" and "to" show which places the names were taken to mean.
        """
        if mode not in MODES:
            raise typer.BadParameter(f"mode must be one of: {', '.join(MODES)}")
        start, end = spot(origin, city, from_gps), spot(destination, city, from_gps)
        emit({"source": vendor.source, "coordinates": "GCJ-02", "mode": mode, "from": shown(start), "to": shown(end),
              "routes": vendor.route(start, end, mode, steps)})

    @app.command("weather", epilog=f"Example: co {name} weather 北京朝阳区  |  co {name} weather 310000")
    def weather(place: str = typer.Argument(..., help="A city or district, or its 6-digit adcode")):
        """Weather now and for the next days in a city or district. Read-only."""
        emit({"source": vendor.source, **vendor.weather(place)})

    return app


amap_app = _connect(Amap(), "Web服务")
baidumap_app = _connect(Baidu(), "服务端")

"""Buses and trains for co maps (#4322): stops, departures and journeys, with every time marked live or scheduled.

One section per provider. kmb: Hong Kong's KMB and Long Win buses. nsw: Transport for NSW. google: journeys only.
"""

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from .api import ExperimentError, key, request, segment

KMB = "https://data.etabus.gov.hk/v1/transport/kmb"
NSW = "https://api.transport.nsw.gov.au/v1/tp"
SYDNEY = ZoneInfo("Australia/Sydney")
CREDIT = {
    "kmb": "KMB and Long Win Bus, through the Transport Department and DATA.GOV.HK",
    "nsw": "Transport for NSW, CC BY",
    "google": "Google Maps",
}
MODES = {1: "train", 2: "metro", 4: "light rail", 5: "bus", 7: "coach", 9: "ferry", 11: "school bus"}
NEARBY_METRES = 500


def now() -> datetime:
    return datetime.now(timezone.utc)


def moment(text: Optional[str], zone=None) -> Optional[datetime]:
    if not text:
        return None
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return when.astimezone(zone) if zone else when


def stamp(when: Optional[datetime]) -> Optional[str]:
    return when.isoformat(timespec="seconds") if when else None


def minutes(length: timedelta) -> int:
    return math.floor(length.total_seconds() / 60)


def arrival(text: str, zone) -> datetime:
    """--arrive as a moment: 15:00 is the next 15:00 in the zone; a date and time without an offset is in it too."""
    try:
        if re.fullmatch(r"\d{1,2}:\d{2}", text):
            today = now().astimezone(zone)
            hour, minute = map(int, text.split(":"))
            when = today.replace(hour=hour, minute=minute, second=0, microsecond=0)
            return when if when > today else when + timedelta(days=1)
        when = moment(text)
    except ValueError:
        raise ExperimentError(f"--arrive {text} is not a time. Use 15:00 or 2027-01-05T15:00. "
                              "Next: co maps route --help") from None
    return when if when.tzinfo else when.replace(tzinfo=zone)


def metres(lat: float, lon: float, other_lat: float, other_lon: float) -> int:
    """Between two points in one city, where the earth is flat enough."""
    east = (other_lon - lon) * math.cos(math.radians(lat))
    return round(math.hypot(other_lat - lat, east) * 111_195)


# -- Hong Kong: KMB ----------------------------------------------------------------

def kmb_stops(query: Optional[str], lat: Optional[float], lon: Optional[float]) -> list:
    """KMB has no search, so this reads its two daily lists: every stop, and which lines call where."""
    words = re.findall(r"\w+", (query or "").lower())
    found = {}
    for stop in request(f"{KMB}/stop")["data"]:
        names = f"{stop['name_en']} {stop['name_tc']} {stop['name_sc']}".lower()
        at_lat, at_lon = float(stop["lat"]), float(stop["long"])
        away = None if lat is None else metres(lat, lon, at_lat, at_lon)
        if all(word in names for word in words) and (away is None or away <= NEARBY_METRES):
            found[stop["stop"]] = {"id": stop["stop"], "name": stop["name_en"], "name_zh": stop["name_tc"], "lat": at_lat,
                                   "lon": at_lon, "metres_away": away, "lines": []}
    if found:
        for row in request(f"{KMB}/route-stop")["data"]:
            stop = found.get(row["stop"])
            if stop and row["route"] not in stop["lines"]:
                stop["lines"].append(row["route"])
    return sorted(found.values(), key=lambda stop: (stop["metres_away"] or 0, stop["name"]))


def kmb_departures(stop: str) -> dict:
    answer = request(f"{KMB}/stop-eta/{segment(stop.upper())}")
    departures, silent, seen = [], [], set()
    for row in answer["data"]:
        bus = {"line": row["route"], "to": row["dest_en"]}
        same = (row["route"], row["dir"], row["eta"] or row["rmk_en"])   # one bus can stand under several service types
        if same in seen:
            continue
        seen.add(same)
        if not row["eta"]:
            silent.append({**bus, "remark": row["rmk_en"]})
            continue
        # KMB names a timetable time in the remark and leaves the remark of a tracked bus empty.
        departures.append({**bus, "leaves": moment(row["eta"]), "time_is": "scheduled" if "schedul" in row["rmk_en"].lower()
                           else "live", "remark": row["rmk_en"] or None})
    read = max((moment(row["data_timestamp"]) for row in answer["data"]), default=None)
    return {"departures": departures, "no_time_given": silent,
            "data_age_seconds": round((now() - read).total_seconds()) if read else None}


# -- New South Wales: Transport for NSW ----------------------------------------------

def nsw(path: str, **params) -> dict:
    try:
        answer = request(f"{NSW}/{path}", headers={"Authorization": f"apikey {key('TFNSW_API_KEY')}"},
                         params={"outputFormat": "rapidJSON", "coordOutputFormat": "EPSG:4326", **params})
    except ExperimentError as error:
        if error.status in (401, 403):
            raise ExperimentError(
                f"Transport for NSW refused the request (HTTP {error.status}). Either TFNSW_API_KEY is wrong, or the key's "
                "application does not include Trip Planner APIs, or it passed 5 requests a second or 60,000 a day. Next: "
                "check the application at opendata.transport.nsw.gov.au", status=error.status) from None
        raise
    return answer


def _nsw_problem(answer: dict) -> str:
    """What Transport for NSW said went wrong, when it answers 200 with a message instead of a result."""
    said = [message.get("text") or str(message.get("code")) for message in answer.get("systemMessages") or []
            if isinstance(message, dict)]
    return f" It said: {'; '.join(said)}." if said else ""


def nsw_stops(query: Optional[str], lat: Optional[float], lon: Optional[float]) -> list:
    if query:
        answer = nsw("stop_finder", type_sf="any", name_sf=query, TfNSWSF="true")
    else:
        answer = nsw("coord", coord=f"{lon}:{lat}:EPSG:4326", type_1="BUS_POINT", radius_1=NEARBY_METRES, inclFilter=1)
    stops = []
    for found in answer.get("locations") or []:
        if query and found.get("type") not in ("stop", "platform"):
            continue
        spot = found.get("coord") or [None, None]
        away = (found.get("properties") or {}).get("distance")
        stops.append({"id": found["id"], "name": found["name"], "lat": spot[0], "lon": spot[1],
                      "metres_away": None if away is None else round(float(away)),
                      "modes": [MODES.get(mode, mode) for mode in found.get("modes") or []]})
    return stops


def _nsw_time(at: dict, what: str, realtime) -> tuple:
    """(when, live or scheduled, minutes late). Without live data the estimate is missing or repeats the timetable."""
    planned, estimated = moment(at.get(f"{what}TimePlanned"), SYDNEY), moment(at.get(f"{what}TimeEstimated"), SYDNEY)
    live = bool(estimated) and (realtime is True or estimated != planned)
    late = minutes(estimated - planned) if live and planned else None
    return (estimated if live else planned or estimated), ("live" if live else "scheduled"), late


def _alerts(holders: list) -> list:
    said = [info.get("subtitle") for holder in holders for info in holder.get("infos") or []]
    return list(dict.fromkeys(text for text in said if text))


def nsw_departures(stop: str) -> dict:
    answer = nsw("departure_mon", type_dm="stop", name_dm=stop, mode="direct", depArrMacro="dep", TfNSWDM="true",
                 departureMonitorMacro="true")
    events = answer.get("stopEvents") or []
    if not events and _nsw_problem(answer):
        raise ExperimentError(f"Transport for NSW gave no departures for {stop}.{_nsw_problem(answer)} "
                              "Next: co maps stops <name> --provider nsw")
    departures = []
    for event in events:
        ride, place = event["transportation"], event.get("location") or {}
        when, time_is, late = _nsw_time(event, "departure", event.get("isRealtimeControlled"))
        if not when:
            continue
        departures.append({
            "line": ride.get("disassembledName") or ride.get("number"),
            "to": (ride.get("destination") or {}).get("name"), "leaves": when, "time_is": time_is, "minutes_late": late,
            "from": place.get("disassembledName") or place.get("name"),
            "how_full": (place.get("properties") or {}).get("occupancy"),
            "status": event.get("realtimeStatus"),
        })
    return {"departures": departures, "alerts": _alerts(events)}


def _nsw_place(text: str) -> dict:
    kind = "stop" if re.fullmatch(r"G?\d+", text) else "any"
    found = nsw("stop_finder", type_sf=kind, name_sf=text, TfNSWSF="true").get("locations") or []
    if not found:
        raise ExperimentError(f"Transport for NSW found no place called {text}. Next: add the suburb, or use a stop ID "
                              "from co maps stops")
    return next((place for place in found if place.get("isBest")), found[0])


def _nsw_leg(leg: dict) -> dict:
    ride = leg.get("transportation") or {}
    mode = MODES.get((ride.get("product") or {}).get("class"))
    leaves, leaves_is, late = _nsw_time(leg["origin"], "departure", leg.get("isRealtimeControlled"))
    arrives, arrives_is, _ = _nsw_time(leg["destination"], "arrival", leg.get("isRealtimeControlled"))
    ends = {"from": leg["origin"].get("name"), "to": leg["destination"].get("name")}
    if not mode:
        return {"by": "walk", **ends, "minutes": round((leg.get("duration") or 0) / 60),
                "metres": leg.get("distance"), "leaves": leaves, "arrives": arrives}
    return {"by": mode, "line": ride.get("disassembledName") or ride.get("number"),
            "towards": (ride.get("destination") or {}).get("name"), **ends, "leaves": leaves, "leaves_is": leaves_is,
            "minutes_late": late, "arrives": arrives, "arrives_is": arrives_is}


def nsw_search(origin: str, destination: str):
    """Look both places up once; what comes back searches journeys between them, arriving by a time or leaving now."""
    start, end = _nsw_place(origin), _nsw_place(destination)

    def search(arrive: Optional[datetime]) -> list:
        at = (arrive or now()).astimezone(SYDNEY)
        answer = nsw("trip", depArrMacro="arr" if arrive else "dep", itdDate=at.strftime("%Y%m%d"),
                     itdTime=at.strftime("%H%M"), type_origin="any", name_origin=start["id"], type_destination="any",
                     name_destination=end["id"], TfNSWTR="true", calcNumberOfTrips=6)
        if not answer.get("journeys"):
            raise ExperimentError(f"Transport for NSW found no journey.{_nsw_problem(answer)} Next: co maps route --help")
        journeys = []
        for journey in answer["journeys"]:
            legs = [_nsw_leg(leg) for leg in journey["legs"]]
            journeys.append({"leave_at": legs[0]["leaves"], "arrive_at": legs[-1]["arrives"], "legs": legs,
                             "alerts": _alerts(journey["legs"])})
        return journeys

    return search, {"from": start["name"], "to": end["name"]}


# -- Google: journeys, from timetables -------------------------------------------------

GOOGLE_FIELDS = ("routes.localizedValues,routes.legs.steps.travelMode,routes.legs.steps.staticDuration,"
                 "routes.legs.steps.distanceMeters,routes.legs.steps.transitDetails")


def _seconds(step: dict) -> timedelta:
    return timedelta(seconds=float((step.get("staticDuration") or "0s").rstrip("s")))


def google_journey(route: dict, arrive: Optional[datetime]) -> dict:
    """One Google route in the same shape. Google does not say a time is live, so none is marked live."""
    legs = []
    for step in (step for leg in route.get("legs") or [] for step in leg.get("steps") or []):
        ride = step.get("transitDetails")
        if not ride:                               # Google gives a step for every corner
            if not legs or legs[-1]["by"] != "walk":
                legs.append({"by": "walk", "length": timedelta(), "metres": 0})
            legs[-1]["length"] += _seconds(step)
            legs[-1]["metres"] += step.get("distanceMeters") or 0
            continue
        stops, line, shown = ride["stopDetails"], ride.get("transitLine") or {}, ride.get("localizedValues") or {}
        zones = [ZoneInfo(shown[end]["timeZone"]) if (shown.get(end) or {}).get("timeZone") else None
                 for end in ("departureTime", "arrivalTime")]
        legs.append({
            "by": ((line.get("vehicle") or {}).get("type") or "transit").lower().replace("_", " "),
            "line": line.get("nameShort") or line.get("name"), "towards": ride.get("headsign"),
            "from": stops["departureStop"]["name"], "to": stops["arrivalStop"]["name"],
            "leaves": moment(stops["departureTime"], zones[0]), "leaves_is": "scheduled",
            "arrives": moment(stops["arrivalTime"], zones[1]), "arrives_is": "scheduled",
        })
    rides = [number for number, leg in enumerate(legs) if "leaves" in leg]
    walked = lambda part: sum((leg["length"] for leg in part), timedelta())   # noqa: E731
    if rides:
        leave_at = legs[rides[0]]["leaves"] - walked(legs[:rides[0]])
        arrive_at = legs[rides[-1]]["arrives"] + walked(legs[rides[-1] + 1:])
    else:                                          # near enough to walk all the way
        leave_at = arrive - walked(legs) if arrive else now()
        arrive_at = leave_at + walked(legs)
    for leg in legs:
        if "length" in leg:
            leg["minutes"] = round(leg.pop("length").total_seconds() / 60)
    return {"leave_at": leave_at, "arrive_at": arrive_at, "legs": legs}


# -- What co maps prints ----------------------------------------------------------------

def plain(value):
    """Moments become text, wherever they are."""
    if isinstance(value, datetime):
        return stamp(value)
    if isinstance(value, dict):
        return {name: plain(one) for name, one in value.items() if one is not None}
    return [plain(one) for one in value] if isinstance(value, list) else value


def board(provider: str, stop: str, line: Optional[str], limit: int) -> dict:
    answer = {"kmb": kmb_departures, "nsw": nsw_departures}[provider](stop)
    if line:
        for part in ("departures", "no_time_given"):
            answer[part] = [bus for bus in answer.get(part, []) if (bus["line"] or "").upper() == line.upper()]
    wanted = [bus for bus in answer["departures"] if bus["leaves"] > now() - timedelta(minutes=1)]
    wanted.sort(key=lambda bus: bus["leaves"])
    for bus in wanted:
        bus["in_minutes"] = max(0, minutes(bus["leaves"] - now()))
    return {"provider": provider, "stop": stop, **answer, "departures": wanted[:limit], "credit": CREDIT[provider]}


def choose(provider: str, search, arrive: Optional[datetime], places: dict = None) -> dict:
    """The best journey first. With arrive that is the one that leaves last, can still be caught and is in time; when
    there is none, and without arrive, it is the one that gets there first when leaving now."""
    note = None
    journeys = [one for one in search(arrive) if not arrive or (one["arrive_at"] <= arrive and one["leave_at"] >= now())]
    if arrive and not journeys:
        journeys = search(None)
        note = f"Nothing that can still be caught arrives by {stamp(arrive)}. This is the first arrival when leaving now."
        arrive = None
    if arrive:
        journeys.sort(key=lambda one: one["leave_at"], reverse=True)
    else:
        journeys.sort(key=lambda one: one["arrive_at"])
    best = journeys[0]
    return {"provider": provider, **(places or {}), "arrive_by": arrive, "leave_at": best["leave_at"],
            "leave_in_minutes": minutes(best["leave_at"] - now()), "arrive_at": best["arrive_at"], "note": note,
            "journeys": journeys[:3], "credit": CREDIT[provider]}

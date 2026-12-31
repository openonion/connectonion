"""Live buses in `co maps` (#4322), offline.

The KMB answers are what its interface said on 2026-12-25 at 18:35 Hong Kong time, cut to a few stops. The Transport for
NSW and Google answers are written from the fields their documentation lists.
"""

import json
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, transit
from connectonion.cli.main import app

runner = CliRunner()


def eta(line, way, to, when, remark="", service=1):
    return {"co": "KMB", "route": line, "dir": way, "service_type": service, "seq": 1, "dest_en": to, "eta_seq": 1,
            "eta": when and f"2026-12-25T{when}+08:00", "rmk_en": remark, "data_timestamp": "2026-12-25T18:33:45+08:00"}


def kmb_stop(number, name, chinese, lat, lon):
    return {"stop": number, "name_en": name, "name_tc": chinese, "name_sc": chinese, "lat": lat, "long": lon}


STAR_FERRY = "C88E34E485B43EFB"
KMB = {
    "/kmb/stop": [kmb_stop(STAR_FERRY, "STAR FERRY, HARBOUR CITY", "尖沙咀碼頭", "22.294304", "114.169112"),
                  kmb_stop("18492910339410B1", "CHUK YUEN ESTATE BUS TERMINUS", "竹園邨總站", "22.345415", "114.192640")],
    "/kmb/route-stop": [{"route": "1", "bound": "O", "service_type": "1", "seq": "25", "stop": STAR_FERRY},
                        {"route": "1", "bound": "I", "service_type": "1", "seq": "1", "stop": STAR_FERRY},
                        {"route": "1", "bound": "O", "service_type": "1", "seq": "1", "stop": "18492910339410B1"}],
    f"/kmb/stop-eta/{STAR_FERRY}": [
        eta("1", "O", "STAR FERRY", "18:38:05"), eta("1", "O", "STAR FERRY", "18:41:39"),
        eta("1", "I", "CHUK YUEN ESTATE", "18:40:00", "Scheduled Bus"),
        eta("1", "I", "CHUK YUEN ESTATE", "18:40:00", "Scheduled Bus", service=2),
        eta("N21", "O", "AIRPORT", None, "The final bus has departed from this stop")],
}


def nsw_stop(name, **times):
    return {"id": name, "name": name, **{field: f"2026-12-25T{at}Z" for field, at in times.items()}}


def bus(number="370", mode=5):
    return {"number": number, "disassembledName": number, "destination": {"name": "Coogee"}, "product": {"class": mode}}


def journey(leaves, arrives, late=0):
    """A walk to the stop, then a bus. Times are UTC hours and minutes; Sydney is 11 hours ahead."""
    hour, minute = map(int, leaves.split(":"))
    stop, due = f"{hour}:{minute + 5:02}:00", f"{hour}:{minute + 5 + late:02}:00"
    return {"legs": [
        {"duration": 300, "distance": 350, "transportation": {"product": {"class": 100}},
         "origin": nsw_stop("UNSW", departureTimePlanned=f"{leaves}:00"),
         "destination": nsw_stop("Stop A", arrivalTimePlanned=stop)},
        {"duration": 900, "isRealtimeControlled": True, "transportation": bus(), "infos": [{"subtitle": "Track work"}],
         "origin": nsw_stop("Stop A", departureTimePlanned=stop, departureTimeEstimated=due),
         "destination": nsw_stop("Town Hall", arrivalTimePlanned=f"{arrives}:00", arrivalTimeEstimated=f"{arrives}:00")},
    ]}


@pytest.fixture
def city(monkeypatch):
    """Every provider, with answers a test can replace: the end of an address -> response, or a function of the call."""
    city = SimpleNamespace(settings={"TFNSW_API_KEY": "fake-secret", "GOOGLE_MAPS_API_KEY": "fake-google"}, calls=[],
                           answers={path: httpx.Response(200, json={"data": rows}) for path, rows in KMB.items()})

    def respond(method, url, **kwargs):
        city.calls.append((method, url, kwargs))
        answer = next(answer for path, answer in city.answers.items() if url.endswith(path))
        return answer(kwargs) if callable(answer) else answer

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: city.settings.get(name))
    monkeypatch.setattr(transit, "now", lambda: datetime.fromisoformat("2026-12-25T18:35:29+08:00"))
    return city


def maps(*args):
    result = runner.invoke(app, ["maps", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["maps", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    assert "fake-" not in str(error)
    return str(error)


# -- Hong Kong ----------------------------------------------------------------------

def test_a_timetable_time_never_looks_live(city):
    answer = maps("departures", STAR_FERRY, "--provider", "kmb")
    told = [(bus["line"], bus["to"], bus["leaves"][11:19], bus["in_minutes"], bus["time_is"]) for bus in answer["departures"]]
    assert told == [("1", "STAR FERRY", "18:38:05", 2, "live"),
                    ("1", "CHUK YUEN ESTATE", "18:40:00", 4, "scheduled"),   # listed twice by KMB, told once
                    ("1", "STAR FERRY", "18:41:39", 6, "live")]
    assert answer["no_time_given"] == [{"line": "N21", "to": "AIRPORT", "remark": "The final bus has departed from this stop"}]
    assert answer["data_age_seconds"] == 104 and "DATA.GOV.HK" in answer["credit"]


def test_a_bus_that_has_gone_and_other_lines_are_left_out(city, monkeypatch):
    monkeypatch.setattr(transit, "now", lambda: datetime.fromisoformat("2026-12-25T18:40:30+08:00"))
    assert [bus["leaves"][11:16] for bus in maps("departures", STAR_FERRY, "--provider", "kmb", "--line", "1")["departures"]] \
        == ["18:40", "18:41"]
    assert maps("departures", STAR_FERRY, "--provider", "kmb", "--line", "n21")["no_time_given"][0]["line"] == "N21"


@pytest.mark.parametrize("search", [["star ferry"], ["尖沙咀"], ["--lat", "22.2943", "--lon", "114.1690"]])
def test_a_hong_kong_stop_is_found_by_name_or_place_with_its_lines(city, search):
    [stop] = maps("stops", *search, "--provider", "kmb")["stops"]
    assert (stop["id"], stop["lines"]) == (STAR_FERRY, ["1"])


# -- New South Wales -----------------------------------------------------------------

def test_sydney_departures_say_live_only_when_they_are(city):
    planned = {"departureTimePlanned": "2026-12-25T10:40:00Z", "transportation": bus()}
    city.answers["/departure_mon"] = httpx.Response(200, json={"stopEvents": [
        {**planned, "departureTimeEstimated": "2026-12-25T10:43:00Z", "isRealtimeControlled": True,
         "location": {"disassembledName": "Stand C", "properties": {"occupancy": "MANY_SEATS"}}},
        {**planned, "departureTimeEstimated": "2026-12-25T10:40:00Z"},     # the estimate repeats the timetable
        planned]})
    buses = maps("departures", "200060", "--provider", "nsw")["departures"]
    assert [one["time_is"] for one in buses] == ["scheduled", "scheduled", "live"]
    assert buses[2] == {"line": "370", "to": "Coogee", "leaves": "2026-12-25T21:43:00+11:00", "time_is": "live",
                        "minutes_late": 3, "from": "Stand C", "how_full": "MANY_SEATS", "in_minutes": 7}
    _, _, sent = city.calls[-1]
    assert sent["headers"]["Authorization"] == "apikey fake-secret" and sent["params"]["name_dm"] == "200060"


def test_sydney_stops_leave_out_streets(city):
    city.answers["/stop_finder"] = httpx.Response(200, json={"locations": [
        {"id": "street:1", "name": "Railway Square", "type": "street", "coord": [-33.88, 151.2]},
        {"id": "200060", "name": "Central Station, Sydney", "type": "stop", "coord": [-33.88, 151.2], "modes": [1, 5]}]})
    [stop] = maps("stops", "Railway Square", "--provider", "nsw")["stops"]
    assert (stop["id"], stop["modes"]) == ("200060", ["train", "bus"])


def places_and(city, trips):
    city.answers["/stop_finder"] = lambda sent: httpx.Response(200, json={"locations": [
        {"id": "other", "name": "Somewhere else"}, {"id": sent["params"]["name_sf"], "name": sent["params"]["name_sf"], "isBest": True}]})
    city.answers["/trip"] = trips


def test_arrive_gives_the_last_moment_to_leave_with_the_walk_in_it(city):
    places_and(city, httpx.Response(200, json={"journeys": [
        journey("10:40", "11:05"), journey("11:10", "11:40", late=2), journey("11:30", "12:05")]}))
    answer = maps("route", "UNSW", "Town Hall", "--mode", "transit", "--provider", "nsw", "--arrive", "23:00")
    assert (answer["leave_at"], answer["arrive_at"]) == ("2026-12-25T22:10:00+11:00", "2026-12-25T22:40:00+11:00")
    assert answer["leave_in_minutes"] == 34 and len(answer["journeys"]) == 2
    walk, ride = answer["journeys"][0]["legs"]
    assert (walk["by"], walk["minutes"]) == ("walk", 5)
    assert (ride["by"], ride["line"], ride["leaves_is"], ride["minutes_late"]) == ("bus", "370", "live", 2)
    assert answer["journeys"][0]["alerts"] == ["Track work"]
    sent = city.calls[-1][2]["params"]
    assert (sent["depArrMacro"], sent["itdDate"], sent["itdTime"]) == ("arr", "20261225", "2300")


def test_when_it_is_too_late_it_says_so_and_gives_the_first_arrival(city):
    def trips(sent):   # asked for arrivals in time it knows only one that has left; leaving now it knows another
        return httpx.Response(200, json={"journeys": [
            journey("10:20", "10:38") if sent["params"]["depArrMacro"] == "arr" else journey("10:40", "11:05")]})
    places_and(city, trips)
    answer = maps("route", "UNSW", "Town Hall", "--mode", "transit", "--provider", "nsw", "--arrive", "21:40")
    assert "Nothing that can still be caught arrives by 2026-12-25T21:40:00+11:00" in answer["note"]
    assert answer["arrive_at"] == "2026-12-25T22:05:00+11:00"


def test_transport_for_nsw_problems_name_the_next_step(city):
    city.answers["/departure_mon"] = httpx.Response(200, json={"systemMessages": [{"code": -2000, "text": "stop invalid"}]})
    said = failure("departures", "nowhere", "--provider", "nsw")
    assert "stop invalid" in said and "co maps stops" in said
    city.answers["/departure_mon"] = httpx.Response(403)
    assert "Trip Planner APIs" in failure("departures", "200060", "--provider", "nsw")
    city.settings.clear()
    assert "TFNSW_API_KEY is missing" in failure("departures", "200060", "--provider", "nsw")


# -- Google --------------------------------------------------------------------------

def test_google_journeys_have_the_same_shape_and_are_never_live(city):
    walk = {"travelMode": "WALK", "staticDuration": "120s", "distanceMeters": 150}
    shown = {"time": {"text": "8:10 PM"}, "timeZone": "Asia/Singapore"}
    ride = {"travelMode": "TRANSIT", "transitDetails": {
        "headsign": "Marina Bay", "transitLine": {"nameShort": "NS", "vehicle": {"type": "SUBWAY"}},
        "stopDetails": {"departureStop": {"name": "Orchard"}, "departureTime": "2026-12-25T12:10:00Z",
                        "arrivalStop": {"name": "Marina Bay"}, "arrivalTime": "2026-12-25T12:25:00Z"},
        "localizedValues": {"departureTime": shown, "arrivalTime": shown}}}
    city.answers["computeRoutes"] = httpx.Response(200, json={"routes": [{"legs": [{"steps": [walk, walk, ride, walk]}]}]})
    answer = maps("route", "Orchard", "Marina Bay Sands", "--mode", "transit", "--arrive", "2026-12-25T20:30+08:00")
    assert (answer["leave_at"], answer["arrive_at"]) == ("2026-12-25T20:06:00+08:00", "2026-12-25T20:27:00+08:00")
    legs = answer["journeys"][0]["legs"]
    assert [leg["by"] for leg in legs] == ["walk", "subway", "walk"] and legs[0]["minutes"] == 4
    assert legs[1]["leaves_is"] == "scheduled"
    assert city.calls[-1][2]["json"]["arrivalTime"] == "2026-12-25T12:30:00Z"


# -- What you type -------------------------------------------------------------------

def test_a_time_that_has_passed_today_means_tomorrow(city):
    assert transit.arrival("21:00", transit.SYDNEY).isoformat() == "2026-12-26T21:00:00+11:00"
    assert transit.arrival("22:00", transit.SYDNEY).isoformat() == "2026-12-25T22:00:00+11:00"
    assert transit.arrival("2027-01-05T15:00", transit.SYDNEY).isoformat() == "2027-01-05T15:00:00+11:00"


@pytest.mark.parametrize("args,said", [
    (["route", "A", "B", "--arrive", "15:00"], "--mode transit"),
    (["route", "A", "B", "--provider", "nsw"], "--mode transit"),
    (["route", "A", "B", "--mode", "transit", "--arrive", "teatime"], "is not a time"),
    (["route", "A", "B", "--mode", "transit", "--arrive", "25:00"], "is not a time"),
    (["stops", "--provider", "kmb"], "both --lat and --lon"),
    (["stops", "--provider", "kmb", "--lat", "1"], "both --lat and --lon"),
])
def test_a_command_that_cannot_work_is_refused_before_anything_is_asked(city, args, said):
    assert said in failure(*args)
    assert not city.calls


def test_a_provider_is_always_named(city):
    assert runner.invoke(app, ["maps", "departures", STAR_FERRY]).exit_code == 2
    assert runner.invoke(app, ["maps", "departures", STAR_FERRY, "--provider", "google"]).exit_code == 2
    assert not city.calls

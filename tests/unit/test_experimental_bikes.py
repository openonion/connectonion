"""`co maps bikes` and `bike-systems` (#4392), offline: invented systems in the shapes GBFS versions 1, 2 and 3 use."""

import json
from datetime import datetime, timezone

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, bikes
from connectonion.cli.main import app

runner = CliRunner()
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
CATALOG = """Country Code,Name,Location,System ID,URL,Auto-Discovery URL,Supported Versions,Authentication Info URL,Authentication Type,Authentication Parameter Name
NO,Fjord Bikes,Bergen,fjord,https://fjord.example/,https://fjord.example/gbfs.json,2.3,,,
NO,Fjord Vans,Bergen,vans,https://vans.example/,https://vans.example/gbfs.json,2.3,https://vans.example/key,2,
NZ,Kiwi Rides,Nelson,kiwi,https://kiwi.example/,https://kiwi.example/gbfs.json,3.1,,,
"""
TYPES = {"vehicle_types": [
    {"vehicle_type_id": "bike", "form_factor": "bicycle", "propulsion_type": "human"},
    {"vehicle_type_id": "ebike", "form_factor": "bicycle", "propulsion_type": "electric_assist"},
    {"vehicle_type_id": "scooter", "form_factor": "scooter_standing", "propulsion_type": "electric"}]}
HERE = ["--lat", "60.0", "--lon", "5.0"]


def station(identifier, north, name=None):
    """A station so many metres north of HERE."""
    return {"station_id": identifier, "name": name or f"Station {identifier}", "lat": 60 + north / 111_195, "lon": 5.0}


def status(identifier, bikes=0, ebikes=0, scooters=0, **more):
    total = bikes + ebikes + scooters
    return {"station_id": identifier, "is_installed": True, "is_renting": True, "num_docks_available": 7,
            "num_bikes_available": total, "last_reported": int(NOW.timestamp()) - 240, "vehicle_types_available": [
                {"vehicle_type_id": kind, "count": count}
                for kind, count in (("bike", bikes), ("ebike", ebikes), ("scooter", scooters))], **more}


def loose(identifier, north, kind, **more):
    return {"bike_id": identifier, "lat": 60 + north / 111_195, "lon": 5.0, "is_reserved": 0, "is_disabled": 0,
            "vehicle_type_id": kind, **more}


@pytest.fixture
def web(monkeypatch):
    """Files by address, for a test to change; web.asked lists what was fetched."""
    class Web:
        files, asked = {}, []

        def publish(self, host, language=None, **feeds):
            named = {"feeds": [{"name": name, "url": f"https://{host}/{name}"} for name in feeds]}
            self.files[f"https://{host}/gbfs.json"] = {"data": {language: named} if language else named}
            self.files |= {f"https://{host}/{name}": {"data": data} for name, data in feeds.items()}

    web = Web()
    web.files, web.asked = {bikes.CATALOG: CATALOG}, []

    def get(url, **_):
        web.asked.append(url)
        found = web.files.get(url)
        if found is None:
            return httpx.Response(503)
        return httpx.Response(200, text=found) if isinstance(found, str) else httpx.Response(200, json=found)

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(bikes, "now", lambda: NOW)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: None)
    return web


def maps(*args):
    result = runner.invoke(app, ["maps", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["maps", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_the_closest_station_comes_first_with_its_bikes_docks_and_age(web):
    web.publish("fjord.example", "nb", vehicle_types=TYPES,
                station_information={"stations": [station("b", 600), station("a", 100, "Harbour")]},
                station_status={"stations": [status("a", bikes=3, ebikes=2), status("b", bikes=1)]})
    answer = maps("bikes", "--system", "fjord", *HERE)
    first, second = answer["stations"]
    assert (first["name"], first["metres"], first["bikes"], first["electric"]) == ("Harbour", 100, 5, 2)
    assert (first["free_docks"], first["reported_minutes_ago"]) == (7, 4)
    assert second["metres"] == 600 and answer["rent_in"] == "https://fjord.example/" and "note" not in answer


def test_a_scooter_is_not_counted_as_a_bike(web):
    web.publish("fjord.example", "en", vehicle_types=TYPES, station_information={"stations": [station("a", 100)]},
                station_status={"stations": [status("a", bikes=1, scooters=6)]},
                free_bike_status={"bikes": [loose("s", 50, "scooter"), loose("e", 80, "ebike", current_range_meters=23818.3)]})
    answer = maps("bikes", "--system", "fjord", *HERE)
    assert answer["stations"][0]["bikes"] == 1
    assert [(one["metres"], one["electric"], one["range_km"]) for one in answer["single_bikes"]] == [(80, True, 24)]


def test_version_3_has_no_language_names_in_a_list_and_times_as_text(web):
    state = {**status("a", bikes=2, last_reported="2026-12-26T14:58:00+03:00"), "num_vehicles_available": 2}
    del state["num_bikes_available"]
    web.publish("kiwi.example", vehicle_types=TYPES,
                station_information={"stations": [station("a", 10, [{"text": "Quay", "language": "en"}])]},
                station_status={"stations": [state]}, vehicle_status={"vehicles": [loose("x", 30, "bike")]})
    answer = maps("bikes", "--system", "kiwi", *HERE)
    assert answer["stations"][0]["name"] == "Quay" and answer["stations"][0]["reported_minutes_ago"] == 2
    assert answer["stations"][0]["bikes"] == 2 and len(answer["single_bikes"]) == 1


def test_a_feed_without_vehicle_types_and_with_numbers_as_ids_still_counts(web):
    web.publish("fjord.example", "en", station_information={"stations": [station(213, 100)]}, station_status={"stations": [
        {"station_id": 213, "is_installed": 1, "is_renting": 1, "num_bikes_available": 6, "num_docks_available": 1}]})
    [only] = maps("bikes", "--system", "fjord", *HERE)["stations"]
    assert (only["bikes"], only["electric"], only["reported_minutes_ago"]) == (6, None, None)


def test_a_station_that_rents_nothing_now_has_no_free_bike(web):
    web.publish("fjord.example", "en", vehicle_types=TYPES, station_information={"stations": [station("a", 100)]},
                station_status={"stations": [status("a", bikes=9, is_renting=False)]})
    assert maps("bikes", "--system", "fjord", *HERE)["stations"][0]["bikes"] == 0
    answer = maps("bikes", "--system", "fjord", *HERE, "--min", "1")
    assert answer["stations"] == [] and answer["note"] == "No station within 1000 metres has 1 free now."


def test_reserved_broken_and_docked_bikes_are_left_out_and_no_id_is_shown(web):
    web.publish("fjord.example", "en", vehicle_types=TYPES, free_bike_status={"bikes": [
        loose("reserved", 10, "bike", is_reserved=1), loose("broken", 20, "bike", is_disabled=1),
        loose("docked", 30, "bike", station_id="a"), loose("free-one", 40, "bike")]})
    answer = maps("bikes", "--system", "fjord", *HERE)
    assert [one["metres"] for one in answer["single_bikes"]] == [40] and "free-one" not in json.dumps(answer)


@pytest.mark.parametrize("vehicles, said", [([], "holds no station and no bike now"),
                                            ([loose("s", 5, "scooter")], "lists no bike now, only other vehicles such as scooters (1)")])
def test_an_empty_answer_says_what_the_emptiness_means(web, vehicles, said):
    web.publish("kiwi.example", vehicle_types=TYPES, vehicle_status={"vehicles": vehicles})
    answer = maps("bikes", "--system", "kiwi", *HERE)
    assert answer["stations"] == answer["single_bikes"] == [] and said in answer["note"]


def test_the_wrong_city_is_named_by_its_distance(web):
    web.publish("fjord.example", "en", station_information={"stations": [station("a", 4200)]},
                station_status={"stations": [status("a", bikes=2)]})
    assert "The closest is 4.2 km away" in maps("bikes", "--system", "fjord", *HERE)["note"]


def test_systems_are_found_by_place_or_country(web):
    assert [one["id"] for one in maps("bike-systems", "bergen")["systems"]] == ["fjord", "vans"]
    listed = maps("bike-systems", "--country", "no", "-n", "1")
    assert len(listed["systems"]) == 1 and listed["more"] == 1


def test_a_country_with_no_open_data_says_so(web):
    assert "nobody publishes open data there" in failure("bike-systems", "--country", "CN")


@pytest.mark.parametrize("args, said", [
    (["--system", "nowhere", *HERE], "No system has the ID nowhere. Next: co maps bike-systems"),
    (["--system", "vans", *HERE], "only with a key"),
    (["--system", "fjord", *HERE], "fjord.example answered HTTP 503"),
    (["Harbour", "--system", "fjord"], "GOOGLE_MAPS_API_KEY is missing"),
])
def test_what_cannot_be_answered_says_what_to_do(web, args, said):
    assert said in failure("bikes", *args)


@pytest.mark.parametrize("args", [["bikes", "--system", "fjord", "--lat", "60"], ["bikes", "--system", "fjord"],
                                  ["bikes", "Harbour", "--system", "fjord", *HERE], ["bike-systems", "--country", "Norway"]])
def test_an_unclear_question_is_refused_before_anything_is_fetched(web, args):
    assert "Next: co maps bike" in failure(*args) and not web.asked



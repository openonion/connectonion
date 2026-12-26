"""`co hike` (#4380), offline: invented hills and routes in the shapes of Overpass and Open Topo Data."""

import json
from types import SimpleNamespace
from xml.etree import ElementTree

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, hike
from connectonion.cli.main import app

runner = CliRunner()
KM = 1000 / 111_195  # one kilometre north, in degrees
HERE = ["--lat", "50.0", "--lon", "11.0"]


def path(identifier, start, end, role=""):
    """A straight path between two distances north of HERE, in km."""
    shape = [] if start is None else [{"lat": 50 + at * KM, "lon": 11.0} for at in (start, (start + end) / 2, end)]
    return {"type": "way", "ref": identifier, "role": role, "geometry": shape}


def route(identifier, *members, **tags):
    return {"type": "relation", "id": identifier, "timestamp": "2026-03-01T10:00:00Z", "members": list(members),
            "tags": {"route": "hiking", "name": f"Walk {identifier}", **tags}}


@pytest.fixture
def world(monkeypatch):
    """world.map is what Overpass answers; world.height gives the ground's height for a distance north of HERE, in km."""
    world = SimpleNamespace(map=[], height=lambda km: 200.0, queries=[], batches=[], status=200, remark=None, naps=0)

    def respond(method, url, data=None, json=None, headers=None, **_):
        if url == hike.HEIGHTS:
            points = [tuple(map(float, one.split(","))) for one in json["locations"].split("|")]
            world.batches.append(len(points))
            return httpx.Response(200, json={"results": [{"elevation": world.height((lat - 50) / KM)} for lat, _ in points]})
        world.queries.append(data["data"])
        assert headers["User-Agent"].startswith("connectonion/")
        extra = {"remark": world.remark} if world.remark else {}
        return httpx.Response(world.status, json={"elements": world.map, **extra})

    def nap(seconds):
        world.naps += 1

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(hike.time, "sleep", nap)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: None)
    return world


def run(*args):
    result = runner.invoke(app, ["hike", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["hike", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_paths_in_any_order_and_direction_make_one_walk(world):
    world.map = [route(1, path(12, 2, 1), path(11, 0, 1), path(13, 2, 4))]
    walk = run("show", "1")
    assert (walk["km"], walk["gaps"], walk["loop"], walk["end_is_km_from_start"]) == (4.0, 0, False, 4.0)


def test_a_hole_in_the_route_is_counted_and_not_measured(world):
    world.map = [route(1, path(11, 0, 1), path(12, 3, 4))]
    walk = run("show", "1")
    assert (walk["km"], walk["gaps"]) == (2.0, 1)


def test_a_side_trip_is_not_part_of_the_walk(world):
    world.map = [route(1, path(11, 0, 3), path(12, 3, 9, role="excursion"))]
    assert run("show", "1")["km"] == 3.0


def test_a_route_with_paths_missing_is_never_measured_or_offered(world):
    world.map = [route(1, path(11, 0, 2), path(12, None, None)), route(2, path(21, 0, 3))]
    answer = run("near", *HERE)
    assert [walk["id"] for walk in answer["walks"]] == [2] and answer["incomplete_in_the_data"] == 1
    world.map = world.map[:1]
    assert "1 of the 2 paths of route 1 came without their shape" in failure("show", "1")


def test_a_hill_is_climbed_and_wobbling_heights_are_not(world):
    world.map = [route(1, path(11, 0, 4))]
    world.height = lambda km: 200 + (4 if int(km * 20) % 2 else 0)
    flat = run("show", "1")
    assert (flat["climb_m"], flat["descent_m"], flat["hours"]) == (0, 0, 1.0)
    world.height = lambda km: 200 + 300 * (1 - abs(km - 2) / 2)  # up 300 m to the middle, and down again
    hill = run("show", "1")
    assert hill["climb_m"] == pytest.approx(300, abs=10) and hill["descent_m"] == pytest.approx(300, abs=10)
    assert hill["hours"] == pytest.approx(2.1, abs=0.1)  # 1.6 h of steep, and half of 1 h of flat


def test_unknown_heights_give_no_hours_and_no_offer(world):
    world.map, world.height = [route(1, path(11, 0, 4))], lambda km: None if km > 3 else 200.0
    walk = run("show", "1")
    assert (walk["climb_m"], walk["hours"]) == (None, None)
    answer = run("near", *HERE)
    assert answer["walks"] == [] and answer["too_steep_or_height_unknown"] == 1 and "nothing_fits" in answer


def test_near_keeps_what_fits_longest_first(world):
    world.map = [route(1, path(11, 0, 2)), route(2, path(21, 0, 8)), route(3, path(31, 0, 40))]
    answer = run("near", *HERE, "--hours", "3", "--within", "2.5")
    assert [walk["id"] for walk in answer["walks"]] == [2, 1] and answer["too_long"] == 1
    assert "(around:2500,50.0,11.0)" in world.queries[0]
    assert "nobody here has checked" in answer["note"] and "OpenStreetMap contributors" in answer["source"]


def test_a_climb_limit_and_the_climbs_own_time_drop_a_steep_walk(world):
    world.map, world.height = [route(1, path(11, 0, 4))], lambda km: 200 + 150 * km
    assert run("near", *HERE, "--climb-max", "400")["walks"] == []
    assert run("near", *HERE, "--hours", "2")["walks"] == []  # an hour on the flat, two with the climb
    assert len(run("near", *HERE, "--hours", "3", "--climb-max", "700")["walks"]) == 1


def test_many_heights_are_asked_a_hundred_at_a_time_with_a_pause(world):
    world.map = [route(1, path(11, 0, 11))]
    run("show", "1")
    assert max(world.batches) == 100 and sum(world.batches) > 200 and world.naps == len(world.batches) - 1


def test_show_adds_up_surface_and_difficulty_and_names_closed_paths(world):
    world.map = [route(1, path(11, 0, 1), path(12, 1, 3), distance="3 km"),
                 {"type": "way", "id": 11, "tags": {"surface": "gravel", "sac_scale": "mountain_hiking"}},
                 {"type": "way", "id": 12, "tags": {"name": "Mill lane", "access": "private"}}]
    walk = run("show", "1")
    assert walk["surface_km"] == {"not recorded": 2.0, "gravel": 1.0} and walk["hardest_path"] == "mountain_hiking"
    assert walk["marked_closed_to_walkers"] == ["Mill lane"] and walk["recorded_length"] == "3 km"
    assert walk["last_edited"] == "2026-03-01"


def test_gpx_holds_every_piece_and_names_the_mappers(world, tmp_path):
    world.map = [route(1, path(11, 0, 1), path(12, 3, 4), name="Füchse & Eulen")]
    out = tmp_path / "walk.gpx"
    assert run("gpx", "1", "--out", str(out))["gaps"] == 1
    root, space = ElementTree.parse(out).getroot(), "{http://www.topografix.com/GPX/1/1}"
    assert [len(part) for part in root.iter(f"{space}trkseg")] == [3, 3]
    assert root.find(f".//{space}trk/{space}name").text == "Füchse & Eulen"
    assert root.find(f".//{space}copyright").get("author") == "OpenStreetMap contributors"


def test_gpx_never_replaces_a_file(world, tmp_path):
    (tmp_path / "walk.gpx").write_text("mine", encoding="utf-8")
    assert "already exists" in failure("gpx", "1", "--out", str(tmp_path / "walk.gpx"))
    assert "There is no folder" in failure("gpx", "1", "--out", str(tmp_path / "none" / "walk.gpx"))
    assert (tmp_path / "walk.gpx").read_text(encoding="utf-8") == "mine" and not world.queries


@pytest.mark.parametrize("found, said", [
    ([], "no walk with the ID 1"),
    ([route(1, path(11, 0, 1), route="bicycle")], "no walk with the ID 1"),
    ([route(1, {"type": "relation", "ref": 77, "role": ""})], "only parts: 77. Next: co hike show <part>")])
def test_what_is_not_one_walk_says_so(world, found, said):
    world.map = found
    assert said in failure("show", "1")


def test_a_busy_or_unfinished_search_is_no_empty_answer(world):
    world.remark = "runtime error: Query timed out"
    assert "gave up on this search" in failure("near", *HERE)
    world.status = 504
    assert "The OpenStreetMap server is busy" in failure("near", *HERE)


@pytest.mark.parametrize("args", [[], ["--lat", "50"], ["Bayreuth", *HERE]])
def test_an_unclear_place_is_refused_before_anything_is_asked(world, args):
    assert "Next: co hike near --help" in failure("near", *args) and not world.queries

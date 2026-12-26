"""`co satellite` (#4299), offline: a stand-in for the catalogue, and scenes that the test itself builds."""

import json
import struct
import zlib
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, satellite
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.commands.experiments.satellite_picture import utm
from connectonion.cli.main import app

runner = CliRunner()
HARBOUR = ("--lat", "-33.857", "--lon", "151.215")
SENTINEL, LANDSAT = "S2B_MSIL2A_20261219T000219_R030_T56HLH_x", "LT04_L2SP_089084_19881226_02_T2"


def scene(colour: tuple, corner: tuple, metres: float, packing: int = 8, side: int = 64) -> bytes:
    """A Cloud Optimized GeoTIFF of 64 by 64 pixels in four tiles; the right half is colour, the left half is empty."""
    bits, tile = 8 if len(colour) == 3 else 16, side // 2
    dot = bytes(colour) if bits == 8 else struct.pack("<H", colour[0])
    full, empty = (zlib.compress(pixel * tile * tile) for pixel in (dot, bytes(len(dot))))
    tiles = [empty, full, empty, full]
    many = {258: struct.pack(f"<{len(colour)}H", *[bits] * len(colour)), 33550: struct.pack("<3d", metres, metres, 0),
            33922: struct.pack("<6d", 0, 0, 0, *corner, 0), 325: struct.pack("<4I", *map(len, tiles))}
    plain = {256: side, 257: side, 259: packing, 277: len(colour), 322: tile, 323: tile}
    after = 8 + 2 + 12 * (len(many) + len(plain) + 1) + 4
    where, extra = {}, b""
    for tag, raw in many.items():
        where[tag], extra = after + len(extra), extra + raw
    starts = [after + len(extra) + 16 + sum(map(len, tiles[:n])) for n in range(4)]
    where[324], extra, many[324] = after + len(extra), extra + struct.pack("<4I", *starts), bytes(16)
    kinds = {258: (3, 2), 33550: (12, 8), 33922: (12, 8), 324: (4, 4), 325: (4, 4)}
    entries = [struct.pack("<HHII", tag, 4, 1, value) for tag, value in plain.items()]
    entries += [struct.pack("<HHI", tag, kinds[tag][0], len(raw) // kinds[tag][1])
                + (raw.ljust(4, b"\0") if len(raw) <= 4 else struct.pack("<I", where[tag])) for tag, raw in many.items()]
    return b"II*\0" + struct.pack("<IH", 8, len(entries)) + b"".join(entries) + bytes(4) + extra + b"".join(tiles)


def item(picture_id, collection, taken, code, *assets):
    return {"id": picture_id, "collection": collection, "properties": {"datetime": taken, "platform": "p", "eo:cloud_cover": 99.8, **code},
            "assets": {name: {"href": f"https://store.blob.core.windows.net/a/{name}.tif"} for name in assets}}


@pytest.fixture
def space(monkeypatch):
    """The catalogue and its storage. The harbour is in the middle of both scenes."""
    east, north = utm(-33.857, 151.215, 56, True)
    corner = (east - 320, north + 320)
    fake = SimpleNamespace(sent=[], partial=True, down=False, files={
        "visual.tif": scene((10, 200, 30), corner, 10), "red.tif": scene((18182,), (east - 960, north - 10_000_000 + 960), 30),
        "green.tif": scene((7273,), (east - 960, north - 10_000_000 + 960), 30),
        "blue.tif": scene((12727,), (east - 960, north - 10_000_000 + 960), 30)}, items=[
        item(SENTINEL, "sentinel-2-l2a", "2026-12-19T00:02:19Z", {"proj:code": "EPSG:32756"}, "visual"),
        item(LANDSAT, "landsat-c2-l2", "1988-12-26T23:16:08Z", {"proj:epsg": 32656}, "red", "green", "blue")])

    def answer(method, url, **more):
        fake.sent.append((url, more))
        if fake.down:
            raise httpx.ConnectError("no")
        request, name = httpx.Request(method, url), url.rsplit("/", 1)[1]
        if name in fake.files:
            first, last = map(int, more["headers"]["Range"].removeprefix("bytes=").split("-"))
            return httpx.Response(206 if fake.partial else 200, content=fake.files[name][first:last + 1], request=request)
        found = {"features": fake.items} if name == "search" else next((one for one in fake.items if one["id"] == name), None)
        return httpx.Response(200, json=found or {"token": "se=2026&sig=a%2Bb%3D"}, request=request)

    monkeypatch.setattr(api.httpx, "request", answer)
    return fake


def ask(*words):
    result = runner.invoke(app, ["satellite", *map(str, words)])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.splitlines()[0])


def refused(*words):
    result = runner.invoke(app, ["satellite", *map(str, words)])
    assert isinstance(result.exception, ExperimentError), result.output
    return str(result.exception)


def near(colour, wanted):
    return all(abs(one - other) <= 1 for one, other in zip(colour, wanted))


def test_search_prints_date_sharpness_and_clouds_and_warns_about_them(space):
    found = ask("search", *HARBOUR)
    assert found["pictures"][0] == {"id": SENTINEL, "taken": "2026-12-19T00:02:19Z", "satellite": "p", "metres_per_pixel": 10,
                                    "clouds_percent": 100}
    assert found["pictures"][1]["metres_per_pixel"] == 30 and "whole scene" in found["note"] and not found["there_are_more"]


def test_search_says_when_there_are_more(space):
    assert ask("search", *HARBOUR, "--limit", "1")["there_are_more"]


def test_a_month_runs_to_its_last_day(space):
    ask("search", *HARBOUR, "--since", "2024-02", "--until", "2024-02", "--clouds", "20")
    asked = space.sent[0][1]["json"]
    assert asked["datetime"] == "2024-02-01T00:00:00Z/2024-02-29T23:59:59Z" and asked["query"] == {"eo:cloud_cover": {"lte": 20}}


@pytest.mark.parametrize("text, first, after", [("2024", (2024, 1, 1), (2025, 1, 1)), ("2026-12", (2026, 12, 1), (2027, 1, 1)),
                                                ("2026-06-30", (2026, 6, 30), (2026, 7, 1))])
def test_a_year_a_month_and_a_day_are_whole(text, first, after):
    assert satellite._days(text) == (date(*first), date(*after))


@pytest.mark.parametrize("text", ["2026-13", "June", "2026-6", "26", "2026-02-30", "9999-12"])
def test_what_is_not_a_date_is_refused_before_anything_is_asked(space, text):
    assert "is not a date" in refused("search", *HARBOUR, "--since", text) and space.sent == []


def test_nothing_found_says_what_to_change(space):
    space.items = []
    assert "Next: an earlier --since" in ask("search", *HARBOUR)["note"]


def test_a_place_is_needed(space):
    assert "Say where" in refused("search", "--lat", "1") and space.sent == []


def test_get_puts_the_place_in_the_middle(space, tmp_path):
    made = ask("get", SENTINEL, *HARBOUR, "--km", "0.6", "--output", tmp_path / "a.png")
    picture = Image.open(tmp_path / "a.png")
    assert picture.size == (60, 60) and picture.getpixel((31, 30)) == (10, 200, 30) and picture.getpixel((28, 30)) == (0, 0, 0)
    assert made["credit"] == "Contains modified Copernicus Sentinel data 2026" and made["metres_per_pixel"] == 10


def test_landsat_light_becomes_colours_south_of_the_equator_too(space, tmp_path):
    made = ask("get", LANDSAT, *HARBOUR, "--km", "1.8", "--output", tmp_path / "a.png")
    colour = Image.open(tmp_path / "a.png").getpixel((31, 30))
    assert near(colour, (255, 0, round(255 * 0.5**0.7))) and "U.S. Geological Survey" in made["credit"]


def test_the_key_goes_with_each_part_and_never_into_the_answer(space, tmp_path):
    made = ask("get", SENTINEL, *HARBOUR, "--output", tmp_path / "a.png")
    parts = [more for url, more in space.sent if url.endswith(".tif")]
    assert all(more["params"] == {"se": "2026", "sig": "a+b="} for more in parts) and "sig" not in json.dumps(made)


def test_a_scene_that_does_not_reach_the_place_writes_nothing(space, tmp_path):
    assert "does not reach the place" in refused("get", SENTINEL, "--lat", "-33.9", "--lon", "151", "--output", tmp_path / "a.png")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("file", [b"", b"II*\0", b"<html>", scene((1, 2, 3), (0, 0), 10, packing=7), b"II*\0\x08\0\0\0\x05\0"])
def test_a_file_of_another_kind_is_one_line(space, tmp_path, file):
    space.files["visual.tif"] = file
    assert "not supported yet" in refused("get", SENTINEL, *HARBOUR, "--output", tmp_path / "a.png")


def test_an_answer_that_is_the_whole_file_is_refused(space, tmp_path):
    space.partial = False
    assert "other than the part" in refused("get", SENTINEL, *HARBOUR, "--output", tmp_path / "a.png")


def test_a_picture_somewhere_else_is_not_followed(space, tmp_path):
    space.items[0]["assets"]["visual"]["href"] = "http://192.168.1.1/visual.tif"
    assert "not on Microsoft's own storage" in refused("get", SENTINEL, *HARBOUR, "--output", tmp_path / "a.png")
    assert not any(url.endswith(".tif") for url, _ in space.sent)


def test_get_replaces_nothing_and_takes_only_ids(space, tmp_path):
    (tmp_path / "a.png").write_bytes(b"mine")
    assert "has to be a new" in refused("get", SENTINEL, *HARBOUR, "--output", tmp_path / "a.png")
    assert "has to be a new" in refused("get", SENTINEL, *HARBOUR, "--output", tmp_path / "a.gif")
    assert "is not a picture ID" in refused("get", "S2/../x", *HARBOUR) and space.sent == []


def test_a_catalogue_that_does_not_answer_is_one_line(space):
    space.down = True
    assert "did not answer (ConnectError). Next: try again" in refused("search", *HARBOUR)

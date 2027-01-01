"""co satellite (#4299): find and fetch a free satellite picture of a place, from Microsoft's Planetary Computer.

It is an open catalogue (STAC, an OGC standard) of Sentinel-2 since 2015 and Landsat since 1982.
"""

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl, urlparse

import httpx
import typer
from PIL import Image

from .api import ExperimentError, emit, group, request, segment
from .planes import LAT, LON, PLACE, _where
from .satellite_picture import cut, utm

API = "https://planetarycomputer.microsoft.com/api"
SETS = {  # collection: (start of its IDs, metres for each pixel, credit its owner asks for)
    "sentinel-2-l2a": ("S2", 10, "Contains modified Copernicus Sentinel data {year}"),
    "landsat-c2-l2": ("L", 30, "Landsat image courtesy of the U.S. Geological Survey"),
}
CLOUDS = "clouds_percent is for the whole scene, 110 km across or more. The place itself can be clear in a cloudy one"

satellite_app = group(
    "satellite", "find and fetch a free picture of a place from space.",
    "no sign-in. A place name is looked up with co maps; --lat and --lon need no key",
    "search --lat -33.857 --lon 151.215 --since 2026-06",
    writes="Read-only, except that get writes one picture on this computer. A pixel is 10 metres (Sentinel-2) or 30 (Landsat): "
           "enough for a harbour, a fire or a field, too coarse for a car. Pictures are days to weeks old, never live.")


def _ask(path: str, **more):
    try:
        return request(f"{API}/{path}", **more)
    except httpx.HTTPError as error:
        raise ExperimentError(f"The Planetary Computer did not answer ({type(error).__name__}). Next: try again in a minute")


def _days(text: str) -> tuple:
    """The first day of a year, month or day as written, and the first day after it."""
    try:
        parts = [int(part) for part in text.split("-")] if re.fullmatch(r"\d{4}(-\d\d){0,2}", text) else []
        first = date(*(parts + [1, 1])[:3])
        after = first + timedelta(days=(366, 31, 1)[len(parts) - 1])
        return first, after.replace(day=1) if len(parts) == 2 else date(first.year + 1, 1, 1) if len(parts) == 1 else after
    except (ValueError, TypeError, OverflowError):
        raise ExperimentError(f"{text} is not a date. Next: write 2026, 2026-06 or 2026-06-30")


def _spot(place, lat, lon) -> tuple:
    if not place and (lat is None or lon is None):
        raise ExperimentError("Say where: a place name, or both --lat and --lon. Next: co satellite search --help")
    return _where(place, lat, lon)


def _row(item: dict) -> dict:
    about = item["properties"]
    return {"id": item["id"], "taken": about["datetime"], "satellite": about.get("platform"),
            "metres_per_pixel": SETS[item["collection"]][1], "clouds_percent": round(about.get("eo:cloud_cover", 0))}


@satellite_app.command("search", epilog='Example: co satellite search "Sydney Opera House" --since 2026-06 --clouds 20  |  '
                                        "co satellite search --lat 40.42 --lon -3.70 --since 1986 --until 1986")
def search(
    place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
    since: str = typer.Option(None, help="First year, month or day, such as 2026-06; otherwise 90 days before the last one"),
    until: str = typer.Option(None, help="Last year, month or day; otherwise today"),
    clouds: int = typer.Option(100, min=1, max=100, help="Leave out scenes with more clouds than this percentage"),
    limit: int = typer.Option(10, min=1, max=100, help="Most pictures to print"),
):
    """List the free pictures of a place, the newest first, with date, sharpness and clouds. Read-only."""
    lat, lon, name = _spot(place, lat, lon)
    after = _days(until)[1] if until else date.today() + timedelta(days=1)
    first = _days(since)[0] if since else after - timedelta(days=90)
    if first >= after:
        raise ExperimentError("--since is after --until. Next: swap them")
    items = _ask("stac/v1/search", method="POST", body={
        "collections": list(SETS), "intersects": {"type": "Point", "coordinates": [lon, lat]}, "limit": limit + 1,
        "datetime": f"{first}T00:00:00Z/{after - timedelta(days=1)}T23:59:59Z", "query": {"eo:cloud_cover": {"lte": clouds}},
        "sortby": [{"field": "datetime", "direction": "desc"}]})["features"]
    emit({"place": {"name": name, "lat": lat, "lon": lon}, "pictures": [_row(one) for one in items[:limit]],
          "there_are_more": len(items) > limit, "price": "free", "note": CLOUDS if items else
          "Nothing in these days. Next: an earlier --since, or more --clouds. Landsat starts in 1982, Sentinel-2 in 2015"})


def _reader(collection: str, href: str):
    """read(start, size) for one file of the archive. It needs a key that anyone gets, valid for about an hour."""
    if urlparse(href).scheme != "https" or not (urlparse(href).hostname or "").endswith(".blob.core.windows.net"):
        raise ExperimentError("The picture is not on Microsoft's own storage. Next: another one from co satellite search")
    key = dict(parse_qsl(_ask(f"sas/v1/token/{collection}")["token"]))

    def read(start: int, size: int) -> bytes:
        try:
            answer = request(href, params=key, headers={"Range": f"bytes={start}-{start + size - 1}"}, whole=True, timeout=60)
        except httpx.HTTPError as error:
            raise ExperimentError(f"The download stopped ({type(error).__name__}), nothing was written. Next: run it again")
        if answer.status_code != 206:
            raise ExperimentError("The archive sent something other than the part that was asked for. Next: run it again")
        return answer.content

    return read


def _picture(item: dict, lat: float, lon: float, metres: float) -> tuple:
    """Sentinel-2 comes ready as one colour picture. Landsat has red, green and blue apart, as amounts of light."""
    about, parts = item["properties"], item["assets"]
    code = str(about.get("proj:epsg") or about.get("proj:code", "")).removeprefix("EPSG:")
    names = ["visual"] if "visual" in parts else ["red", "green", "blue"]
    if not re.fullmatch(r"32[67]\d\d", code) or not all(name in parts for name in names):
        raise ExperimentError("This picture has no colours or an unusual map. Next: another one from co satellite search")
    spot = utm(lat, lon, int(code[3:]), code[2] == "7")
    bands = [cut(_reader(item["collection"], parts[name]["href"]), *spot, metres) for name in names]
    if len(bands) == 1:
        return bands[0]
    # USGS: light = number * 0.0000275 - 0.2. Land is mostly under 0.3 of full light, so that is where white starts.
    shades = [round(255 * min(1, max(0, (number * 0.0000275 - 0.2) / 0.3)) ** 0.7) for number in range(65536)]
    return Image.merge("RGB", [band.convert("I").point(shades, "L") for band, _ in bands]), bands[0][1]


@satellite_app.command("get", epilog="Example: co satellite get S2B_MSIL2A_20261219T000219_R030_T56HLH_20261219T013721 "
                                     "--lat -33.857 --lon 151.215 --km 5 --output harbour.png")
def get(
    picture_id: str = typer.Argument(..., help="ID, as co satellite search prints it"),
    place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
    km: float = typer.Option(5, min=0.5, max=100, help="Width and height of the part around the place"),
    output: Path = typer.Option(None, help="PNG or JPEG to write; otherwise the ID with .png, in this folder"),
):
    """Cut the part around a place out of one picture. Writes one new file, north up, with the place in the middle."""
    collection = next((name for name, (start, _, _) in SETS.items() if picture_id.startswith(start)), None)
    target = (output or Path(f"{picture_id}.png")).expanduser()
    if not collection or not re.fullmatch(r"\w+", picture_id):
        raise ExperimentError(f"{picture_id} is not a picture ID. Next: co satellite search")
    if target.suffix.lower() not in (".png", ".jpg", ".jpeg") or target.exists() or not target.parent.is_dir():
        raise ExperimentError(f"{target} has to be a new .png or .jpg in a folder that is there. Next: another --output")
    lat, lon, name = _spot(place, lat, lon)
    item = _ask(f"stac/v1/collections/{collection}/items/{segment(picture_id)}")
    picture, metres = _picture(item, lat, lon, km * 1000)
    if not picture.getbbox():
        raise ExperimentError("This picture does not reach the place. Next: co satellite search with the same place, "
                              "and take another one of that day")
    picture.save(target)
    row = _row(item)
    emit({"file": str(target), "place": {"name": name, "lat": lat, "lon": lon}, "taken": row["taken"], "satellite": row["satellite"],
          "pixels": list(picture.size), "metres_per_pixel": round(metres, 1), "clouds_percent": row["clouds_percent"], "note": CLOUDS,
          "credit": SETS[collection][2].format(year=row["taken"][:4])})

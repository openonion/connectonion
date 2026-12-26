"""Walks (#4380): marked routes from OpenStreetMap, with length, climb and time worked out here.

Routes come through the Overpass API as pieces of path in any order and direction. Heights come from Open Topo Data.
"""

import time
from collections import Counter
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree

import httpx
import typer

from .api import ExperimentError, emit, group, request
from .planes import _where
from .transit import metres

hike_app = group(
    "hike",
    "Walks near a place that fit your time and your legs, from OpenStreetMap, and a GPX file for your watch.",
    "none. Routes are asked from overpass-api.de and heights from opentopodata.org, both free and run for everybody, "
    "so ask for what you need and not in bulk. A place name instead of coordinates is looked up with co maps",
    "near --lat 49.99 --lon 11.53 --hours 3",
    writes="gpx creates one file; everything else is Read-only.",
)

OVERPASS = "https://overpass-api.de/api/interpreter"
HEIGHTS = "https://api.opentopodata.org/v1/srtm30m,mapzen"
SIDE_ROLES = ("alternative", "excursion", "approach", "connection")
# How hard a path is, as OpenStreetMap records it (wiki.openstreetmap.org/wiki/Key:sac_scale), easiest first.
SCALE = ("strolling", "hiking", "mountain_hiking", "demanding_mountain_hiking", "alpine_hiking",
         "demanding_alpine_hiking", "difficult_alpine_hiking")
STEP, BATCH, MOST_POINTS = 50, 100, 300  # metres between heights, heights in one request, heights for one route
NOISE = 10  # metres: the height data wobbles by this much, and adding up every wobble makes a flat walk a climb
SOURCE = "OpenStreetMap contributors (ODbL), heights from NASA SRTM through opentopodata.org"
NOTE = ("Volunteers draw these routes, and nobody here has checked them. This does not know about closures, fire, flood, "
        "snow or river levels, and does not say that a route is safe. Look at the park's own page and the official "
        "warnings first, and tell someone where you go and when you will be back. Hours are an estimate without breaks.")
ROUTE = typer.Argument(..., min=1, help="Route ID from co hike near, or a relation's number on openstreetmap.org")


def _overpass(query: str) -> list:
    from ....forecast.fetch import USER_AGENT
    from ...._version import __version__

    try:
        answer = request(OVERPASS, method="POST", form={"data": f"[out:json][timeout:60];{query}"}, timeout=90,
                         headers={"User-Agent": USER_AGENT.format(version=__version__)})
    except ExperimentError as error:
        if error.status in (429, 504):
            raise ExperimentError("The OpenStreetMap server is busy. Next: wait a minute, then repeat the command, "
                                  "with a smaller --within if it has one", status=error.status) from None
        raise
    if "remark" in answer:  # it answers 200 and an unfinished list when it runs out of time or memory
        raise ExperimentError("The OpenStreetMap server gave up on this search. Next: repeat it with a smaller --within")
    return answer["elements"]


def _join(ways: list) -> list:
    """The pieces of a route put end to end, turned round where needed. More than one line means the route has gaps."""
    left, lines = list(ways), []
    while left:
        line, turned = left.pop(0), False
        while True:
            after = next((way for way in left if line[-1] in (way[0], way[-1])), None)
            if after is not None:
                left.remove(after)
                line = line + (after if after[0] == line[-1] else after[::-1])[1:]
            elif not turned:  # nothing more at this end, so go on from the other one
                line, turned = line[::-1], True
            else:
                break
        lines.append(line[::-1])
    return lines


def _length(line: list) -> int:
    return sum(metres(*start, *end) for start, end in zip(line, line[1:]))


def _spread(line: list, step: float) -> list:
    """Points along a line, a step apart, with both ends."""
    points, since = [line[0]], 0.0
    for start, end in zip(line, line[1:]):
        size = metres(*start, *end)
        while size and since + size >= step:
            part = (step - since) / size
            start = (start[0] + (end[0] - start[0]) * part, start[1] + (end[1] - start[1]) * part)
            points.append(start)
            size, since = size * (1 - part), 0.0
        since += size
    return points + [line[-1]]


def _heights(points: list) -> list:
    found = []
    for first in range(0, len(points), BATCH):
        if first:
            time.sleep(1.1)  # opentopodata.org allows one request a second
        where = "|".join(f"{lat:.5f},{lon:.5f}" for lat, lon in points[first:first + BATCH])
        found += [one["elevation"] for one in request(HEIGHTS, method="POST", body={"locations": where})["results"]]
    return found


def _climb(heights: list) -> tuple:
    """(metres up, metres down), counting a change only once it is bigger than the noise."""
    up = down = 0
    counted = heights[0]
    for height in heights[1:]:
        if abs(height - counted) >= NOISE:
            up, down, counted = up + max(0, height - counted), down + max(0, counted - height), height
    return round(up), round(down)


def _hours(km: float, up: int, down: int) -> float:
    """Walking time by the German rule for signposts, DIN 33466: 4 km, 300 m up or 500 m down an hour, the smaller of
    the flat and the steep time counted half."""
    flat, steep = km / 4, up / 300 + down / 500
    return round(max(flat, steep) + min(flat, steep) / 2, 1)


def _routes(selection: str) -> list:
    """Routes with their geometry, and the tags of their paths."""
    found = _overpass(f"{selection}->.r;.r out meta geom;way(r.r);out tags;")
    paths = {one["id"]: one["tags"] for one in found if one["type"] == "way" and "tags" in one}
    return [_route(one, paths) for one in found if one["type"] == "relation"]


def _route(relation: dict, paths: dict) -> dict:
    ways = [one for one in relation["members"] if one["type"] == "way" and one["role"] not in SIDE_ROLES]
    drawn = {one["ref"]: [(at["lat"], at["lon"]) for at in one["geometry"] if at] for one in ways if one.get("geometry")}
    lines = _join([drawn[one["ref"]] for one in ways if len(drawn.get(one["ref"], [])) > 1])
    return {"id": relation["id"], "tags": relation["tags"], "edited": relation["timestamp"][:10], "lines": lines,
            "undrawn": sum(not drawn.get(one["ref"]) for one in ways), "of": len(ways),
            "km": round(sum(map(_length, lines)) / 1000, 1),
            "paths": [(paths.get(ref, {}), _length(points)) for ref, points in drawn.items()],
            "parts": [one["ref"] for one in relation["members"] if one["type"] == "relation"]}


def _measured(route: dict) -> dict:
    """What an agent needs to choose: length, climb, time, where it starts and ends, and how hard the paths are."""
    lines, tags = route["lines"], route["tags"]
    step = max(STEP, route["km"] * 1000 / MOST_POINTS)
    points = [_spread(line, step) for line in lines]
    heights = iter(_heights([point for line in points for point in line]))
    climbs = [[next(heights) for _ in line] for line in points]
    known = all(height is not None for line in climbs for height in line)
    up, down = (sum(both) for both in zip(*map(_climb, climbs))) if known else (None, None)
    apart = metres(*lines[0][0], *lines[-1][-1])
    hardest = max((path["sac_scale"] for path, _ in route["paths"] if path.get("sac_scale") in SCALE),
                  key=SCALE.index, default=None)
    return {"id": route["id"], "name": tags.get("name") or tags.get("ref"), "km": route["km"], "recorded_length": tags.get("distance"),
            "climb_m": up, "descent_m": down, "hours": _hours(route["km"], up, down) if known else None,
            "loop": len(lines) == 1 and apart < 100, "end_is_km_from_start": round(apart / 1000, 1), "gaps": len(lines) - 1, "hardest_path": hardest,
            "start": {"lat": round(lines[0][0][0], 5), "lon": round(lines[0][0][1], 5)},
            "website": tags.get("website"), "map": f"https://www.openstreetmap.org/relation/{route['id']}",
            "last_edited": route["edited"]}


def _one(identifier: int) -> dict:
    found = _routes(f"relation({identifier})")
    if not found or found[0]["tags"].get("route") not in ("hiking", "foot"):
        raise ExperimentError(f"OpenStreetMap has no walk with the ID {identifier}. Next: co hike near \"<place>\"")
    if not found[0]["lines"]:
        parts = ", ".join(map(str, found[0]["parts"][:10])) or "none"
        raise ExperimentError(f"Route {identifier} has no path of its own, only parts: {parts}. Next: co hike show <part>")
    if found[0]["undrawn"]:  # measuring what is left would call a 60 km route a short walk
        raise ExperimentError(f"{found[0]['undrawn']} of the {found[0]['of']} paths of route {identifier} came without "
                              "their shape, so its length is unknown. Next: look at it on "
                              f"https://www.openstreetmap.org/relation/{identifier}")
    return found[0]


@hike_app.command("near", epilog='Example: co hike near --lat 49.99 --lon 11.53 --hours 3 --climb-max 400  |  co hike near "Katoomba NSW"')
def near(
    place: Optional[str] = typer.Argument(None, help="A place name, looked up with co maps; or give --lat and --lon"),
    lat: Optional[float] = typer.Option(None, min=-90, max=90, help="Latitude, such as 49.99"),
    lon: Optional[float] = typer.Option(None, min=-180, max=180, help="Longitude, such as 11.53"),
    hours: float = typer.Option(3, min=0.5, max=12, help="The most time to walk"),
    climb_max: Optional[int] = typer.Option(None, min=0, help="The most metres to climb"),
    within: float = typer.Option(5, min=0.5, max=25, help="The route comes this close to the place, in km"),
    limit: int = typer.Option(5, "--limit", "-n", min=1, max=10, help="How many routes"),
):
    """Find marked walks that fit your time and climb, longest first. For a walk that is no loop the hours are one way. Read-only."""
    if (place is None) == (lat is None and lon is None) or (lat is None) != (lon is None):
        raise ExperimentError("Give a place name, or both --lat and --lon. Next: co hike near --help")
    lat, lon, name = _where(place, lat, lon)
    routes = _routes(f'relation["route"~"^(hiking|foot)$"]["network"!~"^[in]wn$"](around:{within * 1000:.0f},{lat},{lon})')
    whole = [one for one in routes if one["lines"] and not one["undrawn"]]
    short = sorted((one for one in whole if _hours(one["km"], 0, 0) <= hours), key=lambda one: -one["km"])
    fitting, looked = [], 0
    for looked, route in enumerate(short[:3 * limit], 1):
        if looked > 1:
            time.sleep(1.1)
        walk = _measured(route)
        if walk["hours"] is not None and walk["hours"] <= hours and (climb_max is None or walk["climb_m"] <= climb_max):
            fitting.append(walk)
        if len(fitting) == limit:
            break
    emit({**({"place": name} if name else {}), "walks": fitting, "routes_nearby": len(routes),
          "too_long": len(whole) - len(short), "incomplete_in_the_data": len(routes) - len(whole),
          "too_steep_or_height_unknown": looked - len(fitting), "not_looked_at": len(short) - looked,
          **({} if fitting else {"nothing_fits": "Only marked routes are searched, and many good paths belong to none. "
                                                 "Try a larger --within or more --hours."}), "source": SOURCE, "note": NOTE})


@hike_app.command("show", epilog="Example: co hike show 1798924")
def show(route: int = ROUTE):
    """Show one walk: length, climb, estimated hours, surface, how hard its paths are, and when it was last edited. Read-only."""
    found = _one(route)
    surface, scale, closed = Counter(), Counter(), []
    for path, size in found["paths"]:
        surface[path.get("surface", "not recorded")] += size
        scale[path.get("sac_scale", "not recorded")] += size
        if path.get("access") in ("no", "private") and path.get("foot") not in ("yes", "designated", "permissive"):
            closed.append(path.get("name") or path.get("highway") or "a path")
    emit({**_measured(found), "signs": found["tags"].get("symbol") or found["tags"].get("osmc:symbol"),
          "operator": found["tags"].get("operator"),
          "surface_km": {kind: round(size / 1000, 1) for kind, size in surface.most_common()},
          "difficulty_km": {kind: round(size / 1000, 1) for kind, size in scale.most_common()},
          "marked_closed_to_walkers": closed, "source": SOURCE, "note": NOTE})


@hike_app.command("gpx", epilog="Example: co hike gpx 1798924 --out walk.gpx")
def gpx(route: int = ROUTE, out: Path = typer.Option(..., "--out", help="The new file, such as walk.gpx")):
    """Creates a GPX file of one walk, which most watches and map apps can import. Never replaces a file."""
    out = out.expanduser()
    if out.exists():
        raise ExperimentError(f"{out} already exists. Next: choose another name with --out")
    if not out.parent.is_dir():
        raise ExperimentError(f"There is no folder {out.parent}. Next: choose another place with --out")
    found = _one(route)
    root = ElementTree.Element("gpx", version="1.1", creator="co hike", xmlns="http://www.topografix.com/GPX/1/1")
    about = ElementTree.SubElement(root, "metadata")
    ElementTree.SubElement(ElementTree.SubElement(about, "copyright", author="OpenStreetMap contributors"), "license"
                           ).text = "https://www.openstreetmap.org/copyright"
    track = ElementTree.SubElement(root, "trk")
    ElementTree.SubElement(track, "name").text = found["tags"].get("name") or f"Route {route}"
    for line in found["lines"]:
        part = ElementTree.SubElement(track, "trkseg")
        for lat, lon in line:
            ElementTree.SubElement(part, "trkpt", lat=str(lat), lon=str(lon))
    ElementTree.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)
    emit({"file": str(out), "name": found["tags"].get("name"), "km": found["km"], "gaps": len(found["lines"]) - 1,
          "source": SOURCE, "note": NOTE})

"""Shared bikes for co maps (#4392), from GBFS, the open format in which bike systems publish what is free now.

A system names its files in one list. Versions differ: 1 and 2 nest that list under a language, write a station's name
as plain text and count num_bikes_available; 3 drops the language, writes names once per language and counts vehicles.
"""

import csv
import io
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx

from .api import ExperimentError
from .transit import metres, minutes, moment, now

CATALOG = "https://raw.githubusercontent.com/MobilityData/gbfs/master/systems.csv"
BIKES = ("bicycle", "cargo_bicycle")  # the same feeds also list scooters, mopeds and cars


def _get(url: str):
    response = httpx.get(url, follow_redirects=True, timeout=30)
    if not response.is_success:
        raise ExperimentError(f"{urlparse(url).hostname} answered HTTP {response.status_code}. Next: try again in a "
                              "minute, or another system from co maps bike-systems")
    return response


def systems(words: Optional[str], country: Optional[str]) -> list:
    """The public list's systems whose name or place has these words."""
    found = [{"id": row["System ID"], "name": row["Name"], "location": row["Location"], "country": row["Country Code"],
              "website": row["URL"], "feed": row["Auto-Discovery URL"], "needs_key": bool(row["Authentication Type"])}
             for row in csv.DictReader(io.StringIO(_get(CATALOG).text))]
    found = [one for one in found if (not country or one["country"] == country.upper())
             and (words or "").casefold() in f"{one['name']} {one['location']}".casefold()]
    if not found:
        raise ExperimentError("No system on the public GBFS list fits. That can mean nobody publishes open data there: "
                              "the operator's own app is then the only place to look. Next: co maps bike-systems with "
                              "one word, such as the city's name in its own language")
    return found


def _system(identifier: str) -> dict:
    found = next((one for one in systems(None, None) if one["id"] == identifier), None)
    if found is None:
        raise ExperimentError(f"No system has the ID {identifier}. Next: co maps bike-systems \"<city>\"")
    if found["needs_key"]:
        raise ExperimentError(f"{found['name']} gives its data only with a key, which co maps bikes does not take. "
                              f"Next: look in the operator's app, {found['website']}")
    return found


def _feeds(url: str) -> dict:
    data = _get(url).json()["data"]
    if "feeds" not in data:
        data = data.get("en") or next(iter(data.values()))
    return {feed["name"]: feed["url"] for feed in data["feeds"]}


def _rows(feeds: dict, name: str, *lists: str) -> list:
    if name not in feeds:
        return []
    data = _get(feeds[name]).json()["data"]
    return next((data[one] for one in lists if one in data), [])


def _name(value) -> str:
    return value if isinstance(value, str) else value[0]["text"]


def _age(reported) -> Optional[int]:
    """Whole minutes since a time that versions 1 and 2 write in seconds since 1970, and 3 as text."""
    if not reported:
        return None
    then = moment(reported) if isinstance(reported, str) else datetime.fromtimestamp(reported, timezone.utc)
    return max(0, minutes(now() - then))


def _count(status: dict, kinds: dict) -> tuple:
    """(bikes, electric ones or None when the feed does not say) that can be rented at a station now."""
    if not status.get("is_renting") or not status.get("is_installed"):
        return 0, None
    listed = {one["vehicle_type_id"]: one["count"] for one in status.get("vehicle_types_available") or []}
    if not kinds or not listed:
        return status.get("num_bikes_available", status.get("num_vehicles_available", 0)), None
    return (sum(count for kind, count in listed.items() if kinds.get(kind, {}).get("bike")),
            sum(count for kind, count in listed.items() if kinds.get(kind, {}).get("bike") and kinds[kind]["electric"]))


def _stations(feeds: dict, kinds: dict, lat: float, lon: float) -> list:
    """Every station, closest first."""
    status = {str(one["station_id"]): one for one in _rows(feeds, "station_status", "stations")}
    found = []
    for place in _rows(feeds, "station_information", "stations"):
        state = status.get(str(place["station_id"]))
        if state is None:
            continue
        bikes, electric = _count(state, kinds)
        found.append({"name": _name(place["name"]), "metres": metres(lat, lon, place["lat"], place["lon"]), "bikes": bikes,
                      "electric": electric, "free_docks": state.get("num_docks_available"),
                      "reported_minutes_ago": _age(state.get("last_reported")), "lat": place["lat"], "lon": place["lon"]})
    return sorted(found, key=lambda one: one["metres"])


def _loose(feeds: dict, kinds: dict, lat: float, lon: float) -> tuple:
    """Every bike that stands on its own and can be rented, closest first, and how many vehicles are no bikes. A bike's
    ID is left out: it is never needed here, and following one over time could show somebody's trip."""
    rows = _rows(feeds, "vehicle_status", "vehicles") or _rows(feeds, "free_bike_status", "bikes")
    found, others = [], 0
    for one in rows:
        kind = kinds.get(one.get("vehicle_type_id"), {"bike": not kinds, "electric": None})
        others += not kind["bike"]
        if not kind["bike"] or one["is_reserved"] or one["is_disabled"] or one.get("station_id") or one.get("lat") is None:
            continue
        reach = one.get("current_range_meters")
        found.append({"metres": metres(lat, lon, one["lat"], one["lon"]), "electric": kind["electric"],
                      "range_km": None if reach is None else round(reach / 1000), "lat": one["lat"], "lon": one["lon"]})
    return sorted(found, key=lambda one: one["metres"]), others


def _note(name: str, stations: list, loose: list, others: int, within: int) -> Optional[str]:
    """Why an empty answer is empty."""
    if not stations and not loose and others:
        return f"{name} lists no bike now, only other vehicles such as scooters ({others})."
    if not stations and not loose:
        return f"{name} publishes a feed, and it holds no station and no bike now. It may not be running."
    nearest = min(one["metres"] for one in stations[:1] + loose[:1])
    if nearest > within:
        return (f"Nothing within {within} metres. The closest is {nearest / 1000:.1f} km away: look further with --within, "
                "or check with co maps bike-systems that this is the right system.")
    return None


def near(identifier: str, lat: float, lon: float, within: int, least: int, limit: int) -> dict:
    system = _system(identifier)
    feeds = _feeds(system["feed"])
    kinds = {one["vehicle_type_id"]: {"bike": one["form_factor"] in BIKES, "electric": one["propulsion_type"] != "human"}
             for one in _rows(feeds, "vehicle_types", "vehicle_types")}
    stations, (loose, others) = _stations(feeds, kinds, lat, lon), _loose(feeds, kinds, lat, lon)
    note = _note(system["name"], stations, loose, others, within)
    close = [one for one in stations if one["metres"] <= within and one["bikes"] >= least]
    if not note and least and not close and not any(one["metres"] <= within for one in loose):
        note = f"No station within {within} metres has {least} free now."
    return {"system": system["name"], "stations": close[:limit],
            "single_bikes": [one for one in loose if one["metres"] <= within][:limit],
            "rent_in": system["website"], "source": f"GBFS feed of {system['name']}, under its own terms",
            **({"note": note} if note else {})}

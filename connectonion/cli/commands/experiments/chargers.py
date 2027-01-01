"""Car chargers for co maps (#4369), from Google's Places API (New): near a place, along a drive, and free now or not.

Google leaves the number of free plugs out when it has none, and gives the time of the last check beside it when it has
one. A number without a recent time is no answer to "is one free now?", so only a recent one is given as such.
"""

import math
import re
from datetime import timedelta
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, request, segment
from .transit import minutes, moment, now

RECENT = timedelta(minutes=30)  # about one fast charge: after that the cars at the plugs have changed
PLUGS = {"ccs2": "CCS_COMBO_2", "type2": "TYPE_2", "chademo": "CHADEMO", "tesla": "TESLA", "ccs1": "CCS_COMBO_1",
         "j1772": "J1772", "nacs": "NACS", "gbt": "UNSPECIFIED_GB_T"}
FIELDS = ("id", "displayName", "formattedAddress", "location", "evChargeOptions", "currentOpeningHours.openNow", "restroom",
          "googleMapsUri")
COUNTED = "One charger can have several plugs and fill one car at a time, so fewer cars may fit than plugs are free."

charge_app = typer.Typer(
    cls=_OneSuggestion, no_args_is_help=True,
    help="Car chargers near a place or along a drive: plugs, power, and how many are free, each with the time of the last "
         "check. Read-only. Every search is billed to your GOOGLE_MAPS_API_KEY at Google's Enterprise + Atmosphere rate.",
    epilog='Example: co maps charge along "Sydney" "Canberra" --kw 100')
KW = typer.Option(0, "--kw", min=0, max=1000, help="Only plugs with at least this power, such as 100 for a fast charger")
PLUG = typer.Option(None, "--plug", help=f"Only this plug: {', '.join(PLUGS)}. In Australia and Europe new cars take ccs2 (fast) "
                                         "and type2 (slow)")


def _fits(kw: float, plug: Optional[str]) -> dict:
    """The filter Google applies to a place. A place passes when any of its plugs does."""
    if plug and plug not in PLUGS:
        raise ExperimentError(f"--plug {plug} is not one of: {', '.join(PLUGS)}. Next: co maps charge near --help")
    return {**({"minimumChargingRateKw": kw} if kw else {}),
            **({"connectorTypes": [f"EV_CONNECTOR_TYPE_{PLUGS[plug]}"]} if plug else {})}


def _plugs(options: dict, kw: float, plug: Optional[str]) -> list:
    """The plugs at one place that the car can use, one row for each kind and power."""
    rows = []
    for one in options.get("connectorAggregation", []):
        kind, power = one.get("type", "").removeprefix("EV_CONNECTOR_TYPE_"), one.get("maxChargeRateKw")
        if (plug and kind != PLUGS[plug]) or (kw and (power or 0) < kw):
            continue
        name = next((short for short, long in PLUGS.items() if long == kind), kind.lower() or "not known")
        # Google writes up to nine digits after the second; Python 3.10 reads three or six.
        checked = moment(re.sub(r"\.\d+", "", one.get("availabilityLastUpdateTime", "")))
        rows.append({"plug": name, "kw": power, "count": one.get("count", 0), "free": one.get("availableCount"),
                     "out_of_order": one.get("outOfServiceCount"),
                     "checked_minutes_ago": max(0, minutes(now() - checked)) if checked else None})
    return rows


def _free_now(rows: list) -> str:
    """The one line that answers the question, or says why it cannot be answered."""
    told = [row for row in rows if row["free"] is not None and row["checked_minutes_ago"] is not None]
    recent = [row for row in told if row["checked_minutes_ago"] <= minutes(RECENT)]
    if recent:
        # Each kind on its own: "2 of 6 free" would hide that the two are the slow ones.
        kinds = ", ".join(f"{row['free']} of {row['count']} {row['plug']} {row['kw'] or 0:g} kW" for row in recent)
        rest = sum(row["count"] for row in rows) - sum(row["count"] for row in recent)
        return (f"{kinds}, checked {max(row['checked_minutes_ago'] for row in recent)} minutes ago"
                + (f"; nothing recent about {rest} more" if rest else ""))
    if told:
        age = min(row["checked_minutes_ago"] for row in told)
        return f"not known: the last check was {f'{age} minutes' if age < 120 else f'{age // 60} hours'} ago"
    return "not known: Google has no live number here"


def _station(place: dict, kw: float, plug: Optional[str]) -> dict:
    rows = _plugs(place.get("evChargeOptions", {}), kw, plug)
    return {"id": place["id"], "name": place["displayName"]["text"], "address": place.get("formattedAddress"),
            "free_now": _free_now(rows), "plugs": rows, "open_now": place.get("currentOpeningHours", {}).get("openNow"),
            "toilet": place.get("restroom"), "map": place.get("googleMapsUri")}


def _search(body: dict, kw: float, plug: Optional[str], extra: str = "") -> dict:
    from .maps import PLACES, _headers

    return request(PLACES, method="POST", headers=_headers(",".join(f"places.{field}" for field in FIELDS) + extra), body={
        "textQuery": "EV charging station", "includedType": "electric_vehicle_charging_station", "strictTypeFiltering": True,
        "evOptions": _fits(kw, plug), **body})


def _print(stations: list, **more) -> None:
    emit({**more, "stations": stations, "note": COUNTED, "source": "Google Maps"})


@charge_app.command("near", epilog='Example: co maps charge near "Goulburn NSW" --kw 50  |  co maps charge near --lat -34.75 --lon 149.72')
def near(
    place: Optional[str] = typer.Argument(None, help="A place name; or give --lat and --lon"),
    lat: Optional[float] = typer.Option(None, min=-90, max=90, help="Latitude, such as -34.75"),
    lon: Optional[float] = typer.Option(None, min=-180, max=180, help="Longitude, such as 149.72"),
    km: float = typer.Option(10, min=0.1, max=50, help="How far to look, in a straight line"),
    kw: float = KW, plug: Optional[str] = PLUG,
    limit: int = typer.Option(5, "--limit", "-n", min=1, max=20, help="How many stations"),
):
    """List the chargers near a place, closest first, with plugs, power and how many are free. Read-only; a place name costs one more search."""
    from .planes import _where
    from .transit import metres

    if (place is None) == (lat is None and lon is None) or (lat is None) != (lon is None):
        raise ExperimentError("Give a place name, or both --lat and --lon. Next: co maps charge near --help")
    _fits(kw, plug)
    lat, lon, name = _where(place, lat, lon)
    found = _search({"locationBias": {"circle": {"center": {"latitude": lat, "longitude": lon}, "radius": km * 1000}},
                     "rankPreference": "DISTANCE"}, kw, plug).get("places", [])
    stations = [{"km": round(metres(lat, lon, one["location"]["latitude"], one["location"]["longitude"]) / 1000, 1),
                 **_station(one, kw, plug)} for one in found]
    stations = sorted((one for one in stations if one["km"] <= km), key=lambda one: one["km"])
    if not stations:
        raise ExperimentError(f"Google lists no charger like that within {km:g} km. Next: a larger --km, a lower --kw, or no --plug")
    _print(stations[:limit], **({"near": name} if name else {}))


def _drive(origin: str, destination: str) -> dict:
    from .maps import ROUTES, _headers

    routes = request(ROUTES, method="POST", headers=_headers("routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline"),
                     body={"origin": {"address": origin}, "destination": {"address": destination}, "travelMode": "DRIVE",
                           "routingPreference": "TRAFFIC_AWARE"}).get("routes")
    if not routes:
        raise ExperimentError("Google found no way to drive there. Next: fuller addresses, such as \"Goulburn NSW\"")
    return routes[0]


def _seconds(leg: dict) -> float:
    return float(leg.get("duration", "0s").rstrip("s"))


@charge_app.command("along", epilog='Example: co maps charge along "Sydney" "Canberra" --kw 100 --plug ccs2')
def along(
    origin: str = typer.Argument(..., help="Start: an address or place name"),
    destination: str = typer.Argument(..., help="End: an address or place name"),
    kw: float = KW, plug: Optional[str] = PLUG,
    limit: int = typer.Option(8, "--limit", "-n", min=1, max=20, help="How many stations"),
):
    """List chargers along a drive, smallest detour first, with the minutes of driving until each. Read-only; one route and one search."""
    _fits(kw, plug)
    drive = _drive(origin, destination)
    answer = _search({"searchAlongRouteParameters": {"polyline": drive["polyline"]},
                      "routingParameters": {"travelMode": "DRIVE", "routingPreference": "TRAFFIC_AWARE"}},
                     kw, plug, extra=",routingSummaries")
    stations = []
    for place, summary in zip(answer.get("places", []), answer.get("routingSummaries", [])):
        legs = summary.get("legs", [])
        if len(legs) == 2:  # Google leaves the legs out when it found no way to that place
            stations.append({"minutes_from_start": round(_seconds(legs[0]) / 60),
                             "km_from_start": round(legs[0].get("distanceMeters", 0) / 1000),
                             "detour_minutes": max(0, math.ceil((sum(map(_seconds, legs)) - _seconds(drive)) / 60)),
                             **_station(place, kw, plug)})
    if not stations:
        raise ExperimentError("Google lists no charger like that along this drive. Next: a lower --kw, or no --plug")
    stations.sort(key=lambda one: (one["detour_minutes"], one["minutes_from_start"]))
    _print(stations[:limit], drive={"minutes": round(_seconds(drive) / 60), "km": round(drive.get("distanceMeters", 0) / 1000)})


@charge_app.command("show", epilog="Example: co maps charge show ChIJN1t_tDeuEmsRUsoyG83frY4")
def show(place_id: str = typer.Argument(..., help="The id from co maps charge near or along"),
         kw: float = KW, plug: Optional[str] = PLUG):
    """Read one station again: plugs, power, how many are free now, and how old that is. Read-only."""
    from .maps import PLACES, _headers

    _fits(kw, plug)
    place = request(f"{PLACES.removesuffix(':searchText')}/{segment(place_id)}", headers=_headers(",".join(FIELDS)))
    _print([_station(place, kw, plug)])

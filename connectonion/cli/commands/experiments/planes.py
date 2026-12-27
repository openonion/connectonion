"""Planes in the sky (#4304): what is flying over a place now, heard by adsb.lol's volunteers."""

import math
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, request

planes_app = group(
    "planes",
    "Planes: which one is overhead, and what is flying near a place now.",
    "no sign-in. adsb.lol answers 500 requests a day without a key; a key from adsb.lol raises that, saved as "
    "ADSBLOL_API_KEY with co env set --secret. Its data is free to reuse, also commercially, if you credit adsb.lol "
    "(ODbL 1.0). A place name instead of coordinates is looked up with co maps",
    "overhead --lat 22.308 --lon 113.918",
)

ADSB = "https://api.adsb.lol"
KM_PER_NM, M_PER_FT = 1.852, 0.3048
SKY_KM = 40  # an airliner at cruising height this far away stands about 15 degrees above the horizon
WINDS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()
PLACE = typer.Argument(None, help="A place name, looked up with co maps; or give --lat and --lon")
LAT = typer.Option(None, min=-90, max=90, help="Latitude, such as -33.87")
LON = typer.Option(None, min=-180, max=180, help="Longitude, such as 151.21")


def _adsb(path: str, **kwargs):
    from ....environment import load_environment, setting

    load_environment()
    token = setting("ADSBLOL_API_KEY")
    try:
        return request(f"{ADSB}/{path}", headers={"x-api-key": token} if token else None, **kwargs)
    except ExperimentError as error:
        if error.status == 429 and not token:
            raise ExperimentError(f"{error}\nWithout a key adsb.lol answers 500 requests a day for each internet "
                                  "address. Next: co env set ADSBLOL_API_KEY <key> --secret", status=429) from None
        raise


def _where(place: Optional[str], lat: Optional[float], lon: Optional[float]) -> tuple:
    """(latitude, longitude, the name of what Google found). Coordinates are used as given and have no name."""
    if place and lat is None and lon is None:
        from .maps import PLACES, _headers

        try:
            headers = _headers("places.displayName,places.location")
        except ExperimentError as error:
            raise ExperimentError(f"A place name is looked up with Google Maps: {error}\nOr give the place as "
                                  "--lat and --lon, which need no key.") from None
        found = request(PLACES, method="POST", body={"textQuery": place, "pageSize": 1}, headers=headers).get("places")
        if not found:
            raise ExperimentError(f"Google Maps found no place called {place}. Next: give --lat and --lon")
        spot = found[0]["location"]
        return spot["latitude"], spot["longitude"], found[0]["displayName"]["text"]
    if place or lat is None or lon is None:
        raise ExperimentError("Give a place name, or both --lat and --lon. Next: co planes overhead --help")
    return lat, lon, None


def _wind(degrees: Optional[float]) -> Optional[str]:
    return None if degrees is None else WINDS[round(degrees / 22.5) % 16]


def _climb(rate: Optional[float]) -> Optional[str]:
    if rate is None:
        return None
    return "climbing" if rate > 300 else "descending" if rate < -300 else "level"


def _flying(heard: dict) -> bool:
    return heard.get("alt_baro") != "ground" and heard.get("dst") is not None


def _plane(heard: dict) -> dict:
    """One aircraft in the units a person uses. angle_up is how high to look: 0 is the horizon, 90 straight up."""
    height = heard.get("alt_baro") if heard.get("alt_baro") is not None else heard.get("alt_geom")
    metres = None if height is None else round(height * M_PER_FT)
    away = heard["dst"] * KM_PER_NM
    speed, seen = heard.get("gs"), heard.get("seen_pos")
    return {
        "flight": (heard.get("flight") or "").strip() or None,
        "registration": heard.get("r"),
        "type": heard.get("t"),
        "look": _wind(heard.get("dir")),
        "angle_up": None if metres is None else max(0, round(math.degrees(math.atan2(metres / 1000, away)))),
        "distance_km": round(away, 1),
        "altitude_m": metres,
        "altitude_ft": height,
        "speed_kmh": None if speed is None else round(speed * KM_PER_NM),
        "heading": _wind(heard.get("track", heard.get("calc_track"))),
        "climb": _climb(heard.get("baro_rate", heard.get("geom_rate"))),
        "lat": heard.get("lat"),
        "lon": heard.get("lon"),
        "position_age_seconds": None if seen is None else round(seen),
    }


def _add_routes(planes: list) -> str:
    """Where each one is probably going, and a note when nobody could be asked. A plane does not say where it is
    going, so this is a lookup by flight number. adsb.lol marks a route that does not fit the plane's position;
    those stay unknown."""
    asked = [{"callsign": plane["flight"], "lat": plane["lat"], "lng": plane["lon"]} for plane in planes
             if plane["flight"] and plane["lat"] is not None]
    try:
        known, note = _adsb("api/0/routeset", method="POST", body={"planes": asked}) if asked else [], ""
    except (ExperimentError, httpx.HTTPError) as error:  # the planes are still a good answer without their routes
        what = f"HTTP {error.status}" if isinstance(error, ExperimentError) else type(error).__name__
        known, note = [], f"The route lookup failed ({what}), so every route is unknown this time."
    if not isinstance(known, list):  # with its route service down, adsb.lol answers 201 and an empty body
        known, note = [], "adsb.lol's route lookup gave an empty answer, so every route is unknown this time."
    routes = {route["callsign"]: route for route in known if route.get("plausible") and route.get("_airports")}
    for plane in planes:
        route = routes.get(plane["flight"])
        plane["likely_route"] = None if not route else [
            f"{stop.get('location') or stop['name']} ({stop.get('iata') or stop['icao']})" for stop in route["_airports"]]
    return note


def _sky(lat: float, lon: float, km: float) -> tuple:
    """The planes in the air within km, and how many more stand on the ground."""
    radius = min(250, math.ceil(km / KM_PER_NM))
    heard = _adsb(f"v2/point/{lat}/{lon}/{radius}").get("ac") or []
    near = [one for one in heard if one.get("dst") is not None and one["dst"] * KM_PER_NM <= km]
    flying = [_plane(one) for one in near if _flying(one)]
    return flying, len(near) - len(flying)


def _print(name: Optional[str], km: float, planes: list, **more) -> None:
    note = _add_routes(planes)
    if not planes:
        note = ("No plane in the air was heard here. That does not mean the sky is empty: adsb.lol only knows "
                "planes that a volunteer's receiver nearby can hear.")
    answer = {**({"place": name} if name else {}), "within_km": km, "planes": planes, **more, "source": "adsb.lol, ODbL 1.0"}
    emit({**answer, "note": note} if note else answer)


@planes_app.command("overhead", epilog='Example: co planes overhead --lat 22.308 --lon 113.918  |  co planes overhead "Bondi Beach"')
def overhead(place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON):
    """Name the plane highest in the sky above a place: where to look, its height, and its likely route. For every plane around, use co planes near. Read-only."""
    lat, lon, name = _where(place, lat, lon)
    flying, _ = _sky(lat, lon, SKY_KM)
    flying.sort(key=lambda plane: -(plane["angle_up"] or 0))
    _print(name, SKY_KM, flying[:1], others_in_the_air=max(0, len(flying) - 1))


@planes_app.command("near", epilog='Example: co planes near --lat -33.87 --lon 151.21 --km 40  |  co planes near "Heathrow" -n 5')
def near(
    place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
    km: float = typer.Option(20, min=1, max=460, help="How far around the place to look"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many planes, closest first"),
):
    """List planes in the air around a place, closest first, with height, speed, direction and likely route. Read-only."""
    lat, lon, name = _where(place, lat, lon)
    flying, parked = _sky(lat, lon, km)
    flying.sort(key=lambda plane: plane["distance_km"])
    _print(name, km, flying[:limit], more_in_the_air=max(0, len(flying) - limit), on_the_ground=parked)

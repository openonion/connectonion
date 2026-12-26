"""Maps: find a place, how long the trip takes (#2643), when the bus comes and when to leave (#4322).

Places and routes use Google's Places API (New) and Routes API with the user's own
API key. Both bill per request on the key's Google Cloud project. With --with apple
they come from Apple Maps (apple_maps.py, #4297). Buses and trains come from the
providers in transit.py.
"""

from typing import Optional

import typer

from . import apple_maps, transit
from .api import ExperimentError, emit, group, key, request

maps_app = group(
    "maps",
    "Maps: look up a place, the travel time between two places, live buses, and when to leave.",
    "for place and route, save GOOGLE_MAPS_API_KEY with co env set --secret (Places API (New) and Routes API enabled; "
    "requests bill to that key's project), or for Apple Maps save APPLE_MAPS_TOKEN, a Server API token from your Apple "
    "developer account. For stops and departures choose a --provider: kmb needs no key; nsw needs "
    "TFNSW_API_KEY, free from opendata.transport.nsw.gov.au (an application with Trip Planner APIs)",
    'place "Marina Bay Sands"',
)

PLACES = "https://places.googleapis.com/v1/places:searchText"
ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"
MODES = {"drive": "DRIVE", "transit": "TRANSIT", "walk": "WALK", "bicycle": "BICYCLE"}

PROVIDER = typer.Option(..., "--provider", help=(
    "kmb: Hong Kong's KMB and Long Win buses, no key, free to reuse if you credit DATA.GOV.HK; "
    "nsw: buses, trains, ferries and light rail in New South Wales, free key, CC BY licence"))


WITH = typer.Option(None, "--with", help=(
    "google or apple. By default CO_MAPS, or else the one whose key is saved. Apple's licence allows its maps only in "
    "connection with your own apps and websites"))


def _service(chosen: Optional[str]) -> str:
    from ....environment import load_environment, setting

    load_environment()
    name = chosen or setting("CO_MAPS")
    if name and name not in ("google", "apple"):
        raise ExperimentError(f"There is no map service called {name}: it is google or apple. Next: co env set CO_MAPS google")
    if name:
        return name
    return "apple" if apple_maps.configured(setting) and not setting("GOOGLE_MAPS_API_KEY") else "google"


def _transit_provider(name: str, allowed: tuple) -> str:
    if name not in allowed:
        raise typer.BadParameter(f"provider must be one of: {', '.join(allowed)}")
    return name


def _headers(fields: str) -> dict:
    return {"X-Goog-Api-Key": key("GOOGLE_MAPS_API_KEY"), "X-Goog-FieldMask": fields}


@maps_app.command("place", epilog='Example: co maps place "1A Depot Close, Singapore"  |  co maps place "coffee near Town Hall Sydney" -n 5')
def place(
    query: str = typer.Argument(..., help="What to look for: an address, a name, or 'thing near place'"),
    limit: int = typer.Option(3, "--limit", "-n", min=1, max=20, help="How many places"),
    service: Optional[str] = WITH,
):
    """Find places by text, with address, location, and from Google also rating and opening hours. Read-only."""
    if _service(service) == "apple":
        emit(apple_maps.place(query, limit))
        return
    fields = ("places.id,places.displayName,places.formattedAddress,places.location,places.rating,"
              "places.currentOpeningHours.openNow,places.googleMapsUri")
    emit(request(PLACES, method="POST", body={"textQuery": query, "pageSize": limit}, headers=_headers(fields)))


def _google_search(body: dict):
    """What transit.choose calls for journeys that arrive by a time, or that leave now."""
    def search(arrive) -> list:
        when = {"arrivalTime": arrive.astimezone(transit.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")} if arrive else {}
        found = request(ROUTES, method="POST", body={**body, **when}, headers=_headers(transit.GOOGLE_FIELDS)).get("routes")
        if not found:
            raise ExperimentError("Google found no way there by public transport. Next: try --mode drive, or a fuller address")
        return [transit.google_journey(one, arrive) for one in found]
    return search


@maps_app.command("route", epilog='Example: co maps route "Antler Singapore" "Marina Bay Sands" --mode transit  |  '
                                  'co maps route "UNSW" "Town Hall" --mode transit --provider nsw --arrive 15:00')
def route(
    origin: str = typer.Argument(..., help="Start: an address or place name"),
    destination: str = typer.Argument(..., help="End: an address or place name"),
    mode: str = typer.Option("drive", help="drive, transit, walk or bicycle"),
    arrive: Optional[str] = typer.Option(None, help="With --mode transit: be there by this time, such as 15:00 or "
                                                    "2027-01-05T15:00. nsw reads it as Sydney time, google as this computer's"),
    provider: str = typer.Option("google", help="google, or for --mode transit also nsw: live buses, trains and ferries "
                                                "in New South Wales, free key, CC BY licence"),
    service: Optional[str] = WITH,
):
    """Travel time and distance between two places, with current traffic when driving. With --mode transit: which bus or train to take and when to leave, each time marked live or scheduled. Read-only."""
    if mode not in MODES:
        raise typer.BadParameter(f"mode must be one of: {', '.join(MODES)}")
    _transit_provider(provider, ("google", "nsw"))
    if mode != "transit" and (arrive or provider != "google"):
        raise ExperimentError("--arrive and --provider nsw work with --mode transit. Next: co maps route --help")
    if provider == "nsw":
        by = transit.arrival(arrive, transit.SYDNEY) if arrive else None
        search, places = transit.nsw_search(origin, destination)
        emit(transit.plain(transit.choose("nsw", search, by, places)))
        return
    if _service(service) == "apple":
        emit(apple_maps.route(origin, destination, mode))
        return
    body = {"origin": {"address": origin}, "destination": {"address": destination}, "travelMode": MODES[mode]}
    if mode == "transit":
        by = transit.arrival(arrive, transit.now().astimezone().tzinfo) if arrive else None
        emit(transit.plain(transit.choose("google", _google_search(body), by)))
        return
    if mode == "drive":
        body["routingPreference"] = "TRAFFIC_AWARE"
    emit(request(ROUTES, method="POST", body=body,
                 headers=_headers("routes.duration,routes.distanceMeters,routes.description,routes.localizedValues")))


@maps_app.command("stops", epilog='Example: co maps stops "Star Ferry" --provider kmb  |  '
                                  'co maps stops --lat -33.884 --lon 151.206 --provider nsw')
def stops(
    query: Optional[str] = typer.Argument(None, help="Words in the stop's name; or give --lat and --lon"),
    provider: str = PROVIDER,
    lat: Optional[float] = typer.Option(None, min=-90, max=90, help="Latitude: list stops within 500 metres"),
    lon: Optional[float] = typer.Option(None, min=-180, max=180, help="Longitude"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many stops"),
):
    """Find bus stops and stations by name or around a point, with the ID that departures takes. Read-only."""
    _transit_provider(provider, ("kmb", "nsw"))
    if (lat is None) != (lon is None) or (query is None) == (lat is None):
        raise ExperimentError("Give words from the stop's name, or both --lat and --lon. Next: co maps stops --help")
    found = {"kmb": transit.kmb_stops, "nsw": transit.nsw_stops}[provider](query, lat, lon)
    emit(transit.plain({"provider": provider, "stops": found[:limit], "more": max(0, len(found) - limit),
                        "credit": transit.CREDIT[provider]}))


@maps_app.command("departures", epilog="Example: co maps departures C88E34E485B43EFB --provider kmb --line 1  |  "
                                       "co maps departures 200060 --provider nsw")
def departures(
    stop: str = typer.Argument(..., help="Stop ID from co maps stops"),
    provider: str = PROVIDER,
    line: Optional[str] = typer.Option(None, help="Only this line, such as 370"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many departures"),
):
    """Say when the next buses or trains leave a stop, soonest first. Each time is marked live (tracked) or scheduled (timetable only). Read-only."""
    emit(transit.plain(transit.board(_transit_provider(provider, ("kmb", "nsw")), stop, line, limit)))

"""Maps: find a place, how long the trip takes (#2643), when the bus comes and when to leave (#4322), free bikes (#4392).

Places and routes use Google's Places API (New) and Routes API with the user's own
API key. Both bill per request on the key's Google Cloud project. Buses and trains
come from the providers in transit.py, shared bikes from bikes.py.
"""

from typing import Optional

import typer

from . import bikes as shared, transit
from .api import ExperimentError, emit, group, key, request

maps_app = group(
    "maps",
    "Maps: look up a place, the travel time between two places, live buses, when to leave, and shared bikes.",
    "for place and route, save GOOGLE_MAPS_API_KEY with co env set --secret (Places API (New) and Routes API enabled; "
    "requests bill to that key's project). For stops and departures choose a --provider: kmb needs no key; nsw needs "
    "TFNSW_API_KEY, free from opendata.transport.nsw.gov.au (an application with Trip Planner APIs). Bikes need no key",
    'place "Marina Bay Sands"',
)

PLACES = "https://places.googleapis.com/v1/places:searchText"
ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"
MODES = {"drive": "DRIVE", "transit": "TRANSIT", "walk": "WALK", "bicycle": "BICYCLE"}

PROVIDER = typer.Option(..., "--provider", help=(
    "kmb: Hong Kong's KMB and Long Win buses, no key, free to reuse if you credit DATA.GOV.HK; "
    "nsw: buses, trains, ferries and light rail in New South Wales, free key, CC BY licence"))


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
):
    """Find places by text, with address, location, rating and opening hours. Read-only."""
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


@maps_app.command("bike-systems", epilog='Example: co maps bike-systems Oslo  |  co maps bike-systems --country AU')
def bike_systems(
    words: Optional[str] = typer.Argument(None, help="Words in the system's name or place, such as Paris"),
    country: Optional[str] = typer.Option(None, help="Two-letter country code, such as US"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=500, help="How many systems"),
):
    """List the shared bike and scooter systems that publish open data (GBFS), with the ID that co maps bikes takes. Read-only."""
    if country and len(country) != 2:
        raise ExperimentError(f"--country {country} is not a two-letter code. Next: co maps bike-systems --country NO")
    found = shared.systems(words, country)
    emit({"systems": found[:limit], "more": max(0, len(found) - limit), "source": "MobilityData's list of GBFS systems"})


@maps_app.command("bikes", epilog='Example: co maps bikes --system oslobysykkel --lat 59.911 --lon 10.752  |  '
                                  'co maps bikes "Union Square, San Francisco" --system lyft_bay --min 2')
def bikes(
    place: Optional[str] = typer.Argument(None, help="A place name, looked up with co maps place; or give --lat and --lon"),
    system: str = typer.Option(..., "--system", help="The system's ID from co maps bike-systems"),
    lat: Optional[float] = typer.Option(None, min=-90, max=90, help="Latitude, such as 59.911"),
    lon: Optional[float] = typer.Option(None, min=-180, max=180, help="Longitude, such as 10.752"),
    within: int = typer.Option(1000, min=50, max=50000, help="How far to look, in metres in a straight line"),
    least: int = typer.Option(0, "--min", min=0, max=50, help="Only stations with this many bikes free"),
    limit: int = typer.Option(5, "--limit", "-n", min=1, max=100, help="How many stations, and how many single bikes"),
):
    """Say how many shared bikes and docks are free near a place now, closest first. A bike can be gone when you arrive; renting is done in the operator's app. Read-only."""
    from .planes import _where

    if (place is None) == (lat is None and lon is None) or (lat is None) != (lon is None):
        raise ExperimentError("Give a place name, or both --lat and --lon. Next: co maps bikes --help")
    lat, lon, name = _where(place, lat, lon)
    emit({**({"place": name} if name else {}), **shared.near(system, lat, lon, within, least, limit)})

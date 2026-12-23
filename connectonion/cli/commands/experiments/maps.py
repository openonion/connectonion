"""Google Maps: find a place and how long the trip takes, so an agent stops guessing distances (#2643).

Uses the Places API (New) text search and the Routes API with the user's own
API key. Both bill per request on the key's Google Cloud project.
"""

import typer

from .api import emit, group, key, request

maps_app = group(
    "maps",
    "Google Maps: look up a place and the travel time between two places.",
    "save GOOGLE_MAPS_API_KEY with co env set --secret (Places API (New) and Routes API enabled; "
    "requests bill to that key's project)",
    'place "Marina Bay Sands"',
)

PLACES = "https://places.googleapis.com/v1/places:searchText"
ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"
MODES = {"drive": "DRIVE", "transit": "TRANSIT", "walk": "WALK", "bicycle": "BICYCLE"}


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


@maps_app.command("route", epilog='Example: co maps route "Antler Singapore" "Marina Bay Sands" --mode transit')
def route(
    origin: str = typer.Argument(..., help="Start: an address or place name"),
    destination: str = typer.Argument(..., help="End: an address or place name"),
    mode: str = typer.Option("drive", help="drive, transit, walk or bicycle"),
):
    """Travel time and distance between two places, with current traffic when driving. Read-only."""
    if mode not in MODES:
        raise typer.BadParameter(f"mode must be one of: {', '.join(MODES)}")
    body = {"origin": {"address": origin}, "destination": {"address": destination}, "travelMode": MODES[mode]}
    if mode == "drive":
        body["routingPreference"] = "TRAFFIC_AWARE"
    emit(request(ROUTES, method="POST", body=body,
                 headers=_headers("routes.duration,routes.distanceMeters,routes.description,routes.localizedValues")))

"""Apple's answers for co maps place and co maps route (#4297), from the Apple Maps Server API, in Google's shape."""

from urllib.parse import urlencode

from .api import ExperimentError, cache_name, key, request, with_cached_token
from .apple_key import apple_token

API = "https://maps-api.apple.com/v1"
MAKE_ONE = ("Make one at developer.apple.com/account under Services > Maps > Tokens, of the type Server API. "
            "Next: co env set APPLE_MAPS_TOKEN <token> --secret")
MODES = {"drive": "Automobile", "walk": "Walking", "bicycle": "Cycling"}


def configured(setting) -> bool:
    return bool(setting("APPLE_MAPS_TOKEN") or setting("APPLE_MAPS_PRIVATE_KEY"))


def _exchange(ready: str) -> dict:
    """Apple swaps a signed token for one that works for half an hour. ready is one made on Apple's website, or empty."""
    signed = ready or apple_token("APPLE_MAPS", {"iss": key("APPLE_MAPS_TEAM_ID"), "scope": "server_api"})
    try:
        given = request(f"{API}/token", token=signed)
    except ExperimentError as error:
        if ready and error.status == 401:
            raise ExperimentError(f"Apple refused APPLE_MAPS_TOKEN. Such a token lasts seven days. {MAKE_ONE}", status=401) from None
        raise
    return {"access_token": given.get("accessToken"), "expires_in": given.get("expiresInSeconds")}


def _apple(path: str, **params) -> dict:
    from ....environment import load_environment, setting

    load_environment()
    if not configured(setting):
        raise ExperimentError(f"Apple Maps needs a token from your Apple developer account. {MAKE_ONE}")
    ready = setting("APPLE_MAPS_TOKEN") or ""
    who = "website" if ready else key("APPLE_MAPS_KEY_ID")
    return with_cached_token(cache_name("apple-maps", who), lambda: _exchange(ready),
                             lambda token: request(f"{API}/{path}", token=token, params=params), retry=True)


def _place(found: dict) -> dict:
    at, name = found.get("coordinate") or found.get("center"), found.get("name")
    link = {"q": name, "ll": f"{at['latitude']},{at['longitude']}"}
    return {**({"id": found["id"]} if found.get("id") else {}), "displayName": {"text": name},
            "formattedAddress": ", ".join(found.get("formattedAddressLines") or []), "location": at,
            "appleMapsUri": f"https://maps.apple.com/?{urlencode(link)}"}


def place(query: str, limit: int) -> dict:
    found = _apple("search", q=query).get("results") or []
    return {"places": [_place(one) for one in found[:limit]], "more": max(0, len(found) - limit), "source": "Apple Maps"}


def route(origin: str, destination: str, mode: str) -> dict:
    """Apple takes the best match for a name and says nothing, so the answer names the two places that it took."""
    if mode not in MODES:
        raise ExperimentError("Apple gives no public transport times here. Next: repeat it with --with google, or in New "
                              "South Wales with --provider nsw")
    answer = _apple("directions", origin=origin, destination=destination, transportType=MODES[mode])
    if not answer.get("routes"):
        raise ExperimentError("Apple found no way there. Next: try a fuller address, or another --mode")
    routes = [{"duration": f"{one['durationSeconds']}s", "distanceMeters": one["distanceMeters"], "description": one.get("name"),
               "localizedValues": {"distance": {"text": f"{one['distanceMeters'] / 1000:.1f} km"},
                                   "duration": {"text": f"{round(one['durationSeconds'] / 60)} mins"}},
               "hasTolls": one.get("hasTolls", False)} for one in answer["routes"]]
    return {"routes": routes, **{end: _place(answer[end]) for end in ("origin", "destination") if answer.get(end)},
            "note": "Check that origin and destination are the places you meant.", "source": "Apple Maps"}

"""The one place that talks to a weather provider; tests replace `get_json`."""

USER_AGENT = 'connectonion/{version} github.com/openonion/connectonion'  # the project, never the person asking


class PlaceNotFound(Exception):
    """No city of that name: the user's setting to correct, not a fault here."""


def get_json(url: str, params: dict) -> dict:
    """The provider's JSON, with its Expires header kept as `expires`."""
    import httpx
    from .._version import __version__
    response = httpx.get(url, params=params, timeout=20, headers={'User-Agent': USER_AGENT.format(version=__version__)})
    if response.status_code >= 400:
        error = OSError(f'The weather provider answered HTTP {response.status_code}')
        error.status = response.status_code  # rem/fetch_stalls.py reads the provider's failure from here
        raise error
    return {**response.json(), 'expires': response.headers.get('Expires', '')}

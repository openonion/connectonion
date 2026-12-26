"""UniFi's official local API, for co router (#4343): the Network application on the user's own console."""

import hashlib
import ssl
from functools import lru_cache
from urllib.parse import urlparse

import httpx

from .api import ExperimentError, key, own_server, request

REFUSED = {
    401: "UniFi refused the key. Next: create one in Network > Settings > Integrations, then co env set UNIFI_API_KEY "
         "<key> --secret",
    404: "This console has no Integrations API. Next: update its Network application to 10.1.84 or later",
}


@lru_cache(maxsize=1)
def _certificate(address: str) -> ssl.SSLContext:
    """Trust exactly the certificate the user confirmed. A console signs its own, so no authority vouches for it."""
    from ....environment import setting

    pem = ssl.get_server_certificate((urlparse(address).hostname, urlparse(address).port or 443), timeout=10)
    shown, saved = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest(), setting("UNIFI_CERT")
    if shown != (saved or "").replace(":", "").lower():
        why = ("This is not the certificate you confirmed before: the console got a new one, or another machine is "
               "answering" if saved else "A UniFi console signs its own certificate, so confirm once that it is yours")
        raise ExperimentError(f"{why}. No key was sent. Compare this SHA-256 with the certificate your browser shows at "
                              f"{address}. Next: co env set UNIFI_CERT {shown}")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pem)
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.check_hostname = False  # it is this very certificate, whatever name it carries
    return context


def _get(path: str, **params):
    address, token = own_server("UNIFI_URL"), key("UNIFI_API_KEY")
    if not address.startswith("https://"):
        raise ExperimentError("A UniFi console answers on https. Next: co env set UNIFI_URL https://192.168.1.1")
    try:
        return request(f"{address}/proxy/network/integration/v1/{path}", headers={"X-API-Key": token}, params=params,
                       verify=_certificate(address))
    except (httpx.ConnectError, httpx.TimeoutException, OSError):
        raise ExperimentError("The UniFi console does not answer at UNIFI_URL. Next: check that this computer is on "
                              "that network, then co env set UNIFI_URL https://<address>") from None
    except ExperimentError as error:
        if error.status not in REFUSED:
            raise
        raise ExperimentError(REFUSED[error.status], status=error.status) from None


def pages(path: str) -> list:
    """Every item of a list that comes in pages."""
    found, page = [], {"totalCount": 1, "data": [None]}
    while page["data"] and len(found) < page["totalCount"]:
        page = _get(path, offset=len(found), limit=200)
        found += page["data"]
    return found


def is_gateway(device: dict) -> bool:
    """A Dream Machine can list only "switching" among its features, so its model counts too."""
    model = (device["model"] or "").upper()
    return "gateway" in device["features"] or model.startswith(("UDM", "UDR", "UDW", "UCG", "UXG", "USG", "UX", "DREAM"))


def devices() -> list:
    """Every UniFi device on every site, with what it says about itself now."""
    found = []
    for site in pages("sites"):
        for one in pages(f"sites/{site['id']}/devices"):
            now = _get(f"sites/{site['id']}/devices/{one['id']}/statistics/latest") if one["state"] == "ONLINE" else {}
            found.append({"site": site.get("name"), **{name: one[name] for name in ("name", "model", "state", "features")},
                          "up_seconds": now.get("uptimeSec"), "load_1min": now.get("loadAverage1Min"),
                          "uplink": now.get("uplink")})
    return found

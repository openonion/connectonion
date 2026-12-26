"""Report a broken thing to a city through Open311 GeoReport v2 (#4402), the open standard that cities offer for it."""

import math
import re
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, request, segment

cityfix_app = group(
    "cityfix",
    "City reports: tell a city about a broken street light, a pothole or a full bin.",
    "reading needs nothing. To send a report, ask the city for its Open311 key; report names the setting to save it in",
    'services --city cologne --search Leucht',
    writes="Sends a report only with --yes. Danger is a phone call: for a fallen power line, gas or a blocked road, call "
           "the emergency number and send nothing here.",
)

# Address and jurisdiction_id. Any other Open311 city works by its address: wiki.open311.org/GeoReport_v2/Servers
CITIES = {
    "bloomington": ("https://bloomington.in.gov/crm/open311/v2", "bloomington.in.gov"),
    "boston": ("https://311.boston.gov/open311/v2", None),
    "cologne": ("https://sags-uns.stadt-koeln.de/georeport/v2", "stadt-koeln.de"),
    "helsinki": ("https://palautteet.hel.fi/public-api/open311-public-service/v1", None),
    "zurich": ("https://www.zueriwieneu.ch/open311/v2", "stadt-zuerich.ch"),
}
NEAR_M = 100
City = typer.Option(..., help=f"{', '.join(CITIES)}, or the https:// address of another city's Open311 server, up to /v2")
Area = typer.Option(None, "--jurisdiction", help="jurisdiction_id, when the server of another city asks for one")


def _server(city: str, area: Optional[str]) -> tuple:
    if city.lower() in CITIES:
        return CITIES[city.lower()]
    address = urlparse(city)
    if address.scheme != "https" or not address.hostname or address.username or address.query:
        raise ExperimentError(f"No city called {city} here. Next: use {', '.join(CITIES)}, or the https:// address of the "
                              "city's Open311 server from wiki.open311.org/GeoReport_v2/Servers")
    return city.rstrip("/"), area


def _ask(server: tuple, path: str, **kwargs) -> list:
    """Open311 answers with a list. path parts must be quoted: Zurich has a type called Beleuchtung/Uhren."""
    fields = {"jurisdiction_id": server[1]} if server[1] else {}
    if "form" in kwargs:
        kwargs["form"] |= fields
    else:
        kwargs["params"] = {**kwargs.get("params", {}), **fields}
    try:
        answer = request(f"{server[0]}/{path}.json", **kwargs)
    except ExperimentError:
        raise
    except ValueError:
        answer = None
    answer = [answer] if isinstance(answer, dict) else answer
    if not isinstance(answer, list) or not all(isinstance(one, dict) for one in answer):
        raise ExperimentError("The server did not answer with Open311 JSON. Next: check the address; some cities offer "
                              "only XML, which this command does not read")
    return answer


def _type(server: tuple, code: str) -> dict:
    kinds = _ask(server, "services")
    found = next((one for one in kinds if str(one.get("service_code")) == code), None)
    if not found:
        raise ExperimentError(f"This city takes no reports of type {code}; it has {len(kinds)} types. Next: co cityfix "
                              "services --city <city>")
    return found


def _spot(at: Optional[str], photo: Optional[Path]) -> tuple:
    """(latitude, longitude, where it comes from): --at, or else the place that the camera wrote into the photo."""
    if at:
        try:
            lat, long = (float(part) for part in at.split(","))
        except ValueError:
            raise ExperimentError(f'--at {at} is no position. Next: write it as --at "42.35,-71.06"')
        source = "--at"
    else:
        lat, long, source = *_photo_spot(photo), "the photo"
    if not (-90 <= lat <= 90 and -180 <= long <= 180) or (lat, long) == (0, 0):
        raise ExperimentError(f"{lat},{long} is no place on earth. Next: give latitude first, then longitude")
    return round(lat, 6), round(long, 6), source


def _photo_spot(photo: Optional[Path]) -> tuple:
    from PIL import Image

    try:
        with Image.open(photo) as picture:
            gps = picture.getexif().get_ifd(0x8825)
        south, lat, west, long = gps[1], gps[2], gps[3], gps[4]
        lat, long = (float(d) + float(m) / 60 + float(s) / 3600 for d, m, s in (lat, long))
    except (OSError, AttributeError, KeyError, TypeError, ValueError, ZeroDivisionError):
        raise ExperimentError('No position: give a photo that carries one, or add --at "<latitude>,<longitude>". Many apps '
                              "take the position out of a photo")
    return -lat if south == "S" else lat, -long if west == "W" else long


def _near(server: tuple, code: str, lat: float, long: float) -> dict:
    """Open reports of the same type close by, among those that the city lists."""
    try:
        listed, near = _ask(server, "requests", params={"service_code": code, "status": "open"}), []
    except (ExperimentError, httpx.HTTPError):
        return {"checked": 0, "note": "The city's open reports could not be read, so this may be reported already."}
    for one in listed:
        try:
            north = (float(one["lat"]) - lat) * 111_320
            east = (float(one["long"]) - long) * 111_320 * math.cos(math.radians(lat))
        except (KeyError, TypeError, ValueError):
            continue
        if (metres := round(math.hypot(north, east))) <= NEAR_M and one.get("status") != "closed":
            near.append({"id": one.get("service_request_id"), "metres": metres, "since": one.get("requested_datetime"),
                         "text": str(one.get("description") or "")[:200]})
    return {"checked": len(listed), "open_within_100_m": sorted(near, key=lambda one: one["metres"])}


def _answers(server: tuple, kind: dict, given: List[str]) -> dict:
    """The city's own questions for this type, answered with --answer code=value."""
    if bad := [one for one in given if "=" not in one]:
        raise ExperimentError(f"--answer {bad[0]} must be code=value")
    answers = dict(one.split("=", 1) for one in given)
    if str(kind.get("metadata")).lower() != "true":  # some cities write "false" as text
        questions = []
    else:
        questions = _ask(server, f"services/{segment(str(kind['service_code']))}")[0].get("attributes") or []
    missing = []
    for one in questions:
        choices = [f"{value.get('key')} ({value.get('name')})" for value in one.get("values") or []]
        if str(one.get("required")).lower() == "true" and one.get("code") not in answers:
            missing.append(f"{one.get('code')}: {one.get('description')}" + (f" [{', '.join(choices)}]" if choices else ""))
    if missing:
        raise ExperimentError("The city also asks:\n" + "\n".join(missing) + "\nNext: add --answer <code>=<value> for each")
    if strange := set(answers) - {one.get("code") for one in questions}:
        raise ExperimentError(f"This type has no question {', '.join(sorted(strange))}. Next: leave that --answer out")
    return {f"attribute[{code}]": value for code, value in answers.items()}


@cityfix_app.command("services", epilog="Example: co cityfix services --city cologne --search Leucht")
def services(city: str = City, area: Optional[str] = Area,
             search: str = typer.Option("", help="Only types with this word, in the city's own language")):
    """List what a city takes reports about, with the code for each type. Read-only."""
    kinds = _ask(_server(city, area), "services")
    shown = [{"type": one.get("service_code"), "name": one.get("service_name"), "group": one.get("group"),
              "about": " ".join(re.sub(r"<[^>]+>", " ", str(one.get("description") or "")).split())[:300]} for one in kinds]
    word = search.lower()
    emit({"types": len(kinds), "shown": [one for one in shown if word in " ".join(map(str, one.values())).lower()]})


@cityfix_app.command("report", epilog='Example: co cityfix report lamp.jpg --city cologne --type 2.6.1 --text "Lamp is dark"')
def report(
    photo: Optional[Path] = typer.Argument(None, help="Photo to take the position from; it is not sent"),
    city: str = City, area: Optional[str] = Area,
    kind: str = typer.Option(..., "--type", help="Type code from services"),
    text: str = typer.Option(..., help="Two plain sentences: what is broken, and where exactly"),
    at: Optional[str] = typer.Option(None, help='Position as "latitude,longitude", when the photo has none'),
    answer: List[str] = typer.Option([], help="code=value for a question that the city asks; repeat it for more"),
    first_name: Optional[str] = typer.Option(None, help="Given to the city"),
    last_name: Optional[str] = typer.Option(None, help="Given to the city"),
    email: Optional[str] = typer.Option(None, help="Given to the city, for its questions"),
    photo_url: Optional[str] = typer.Option(None, help="https:// link to a photo that anyone may open"),
    yes: bool = typer.Option(False, "--yes", help="Send the report. Without it, only a preview is printed"),
):
    """Sends one report to the city with --yes. The preview shows it, and open reports of the same thing nearby."""
    if not text.strip() or len(text) > 4000 or (photo_url and not photo_url.startswith("https://")):
        raise ExperimentError("--text needs 1 to 4000 characters, and --photo-url must start with https://")
    server = _server(city, area)
    lat, long, source = _spot(at, photo)
    service = _type(server, kind)
    form = {"service_code": kind, "lat": lat, "long": long, "description": text, **_answers(server, service, answer)}
    person = {"first_name": first_name, "last_name": last_name, "email": email, "media_url": photo_url}
    form |= {name: value for name, value in person.items() if value}
    seen = {"city": server[0], "type": service.get("service_name"), "city_says": service.get("description"),
            "position_from": source, "map": f"https://www.openstreetmap.org/?mlat={lat}&mlon={long}#map=19/{lat}/{long}"}
    if not yes:
        seen["already_reported"] = _near(server, kind, lat, long)
    note = ("It goes to the city in this person's name and can't be taken back. Send nothing when nothing is broken or it "
            "is reported already. The photo itself is not sent: Open311 takes only a link. In danger, call the emergency "
            "number.")
    if mutation(yes, "Send this report to the city", form, target=seen, note=note):
        _send(server, city, form)


def _send(server: tuple, city: str, form: dict) -> None:
    name = "OPEN311_KEY_" + re.sub(r"\W+", "_", urlparse(server[0]).hostname).upper()  # one for each city
    got = _ask(server, "requests", method="POST", form={**form, "api_key": key(name)})
    got = got[0] if got else {}
    number, token = got.get("service_request_id"), got.get("token")
    if not number and not token:
        emit({"sent": True, "city_says": got.get("service_notice"), "note": "The city gave no number to follow it by."})
        return
    emit({"sent": True, "id": number, "token": token, "city_says": got.get("service_notice"),
          "next": f"co cityfix status {number or token} --city {city}" + ("" if number else " --token")})


@cityfix_app.command("status", epilog="Example: co cityfix status 23259-2026 --city cologne")
def status(
    number: str = typer.Argument(..., help="The id that report printed, or its token with --token"),
    city: str = City, area: Optional[str] = Area,
    token: bool = typer.Option(False, "--token", help="The number is a token, given before the city makes the real id"),
):
    """Show whether the city has dealt with a report. Read-only."""
    server = _server(city, area)
    if token:
        found = _ask(server, f"tokens/{segment(number)}")
        number = (found[0] if found else {}).get("service_request_id")
        if not number:
            raise ExperimentError("The city has not numbered this report yet. Next: run the same command again tomorrow")
    found = _ask(server, f"requests/{segment(str(number))}")
    if not found:
        raise ExperimentError(f"The city shows no report {number}. Next: check the id; some cities publish a report later")
    names = ("service_request_id", "status", "status_notes", "service_name", "description", "address", "requested_datetime",
             "updated_datetime", "expected_datetime")
    emit({name: found[0].get(name) for name in names})

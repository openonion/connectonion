"""Official fire warnings near the places somebody cares about (#4365), from the NSW Rural Fire Service.

People may act on this, so every doubt about the feed ends in "cannot see", never in an empty list.
"""

import json
import math
import os
import re
import sys
import time
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import typer

from .api import ExperimentError, emit, group, request

warnings_app = group(
    "warnings",
    "Warnings: official bush fire warnings in New South Wales, near the places you name.",
    "none for --lat and --lon; a place name is looked up with co maps. It reads fires in New South Wales only, no "
    "storms, no floods and no other state",
    "now",
    writes="Changes only its own list of places. It does not replace the official app, the radio or an emergency call: "
           "in danger in Australia call 000.",
)

FEEDS = {"fire": "https://www.rfs.nsw.gov.au/feeds/majorIncidentsCAP.xml",
         "alert": "https://www.rfs.nsw.gov.au/feeds/IncidentAlerts.xml"}
SITE = "https://www.rfs.nsw.gov.au/fire-information/fires-near-me"
SOURCE = "© State of New South Wales (NSW Rural Fire Service). For current information go to www.rfs.nsw.gov.au."
IMPORTANT = ("This may be late, wrong or incomplete, and covers only fires in New South Wales. It does not replace the "
             "official app, the radio or an emergency call. In danger call 000.")
# (latitude, longitude) round the state, a few km off at most: the northern border, the sea, then down the Murray.
BORDER = [(-29, 141), (-29, 148.95), (-28.62, 149.6), (-28.54, 150.3), (-28.66, 150.7), (-28.87, 151.15),
          (-29.04, 151.28), (-28.97, 151.55), (-28.92, 151.95), (-28.7, 152.03), (-28.5, 152.05), (-28.38, 152.3),
          (-28.25, 152.48), (-28.35, 152.72), (-28.32, 153), (-28.25, 153.3), (-28.16, 153.55), (-28.15, 154), (-37.6, 154),
          (-37.505, 149.98), (-36.8, 148.2), (-36.5, 148.13), (-36.1, 147.98), (-35.93, 147.7), (-36, 147.3),
          (-36.1, 146.92), (-36, 146.4), (-36.01, 146), (-35.92, 145.65), (-35.81, 145.55), (-36.02, 144.97),
          (-36.12, 144.75), (-35.63, 144.12), (-35.34, 143.57), (-35.03, 143.33), (-34.6, 142.77), (-34.18, 142.17),
          (-34.1, 141.9), (-34.03, 141), (-29, 141)]
CANBERRA = [(-35.15, 148.95), (-35.15, 149.17), (-35.5, 149.17), (-35.5, 148.95), (-35.15, 148.95)]
OLDEST = timedelta(minutes=90)  # the Rural Fire Service says it updates the list every 30 minutes
LEVELS = {"Emergency Warning": 0, "Watch and Act": 1, "Advice": 2, "Not Applicable": 3}
COMPARED = ("message", "level", "headline", "event", "status", "size", "official_advice", "distance_km")


def _state_file() -> Path:
    from ....environment import global_config_dir

    global_config_dir().mkdir(parents=True, exist_ok=True)
    return global_config_dir() / "warnings.json"


def _state() -> dict:
    kept = json.loads(_state_file().read_text(encoding="utf-8")) if _state_file().exists() else {}
    return {"places": {}, "last_read": None, **kept}


def _save(state: dict) -> None:
    part = _state_file().with_suffix(f".{os.getpid()}.part")  # watch and now may write at the same moment
    part.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    part.replace(_state_file())


def _blind(why: str) -> ExperimentError:
    last = _state()["last_read"]
    return ExperimentError(f"I can't see the warnings right now: {why}. This does not mean that there are none. The "
                           f"last good look was {'at ' + last if last else 'never'}. Next: look at {SITE} and listen to the "
                           "radio. In danger call 000")


def _feed(url: str) -> tuple:
    """(when the source wrote the feed, its CAP alerts). An entry that cannot be read counts as not seeing."""
    try:
        root = ElementTree.fromstring(request(url, whole=True).content)
        written = datetime.fromisoformat(root.findtext("{*}dateTimeSent") or "")
        alerts = root.findall(".//{*}alert")
        whole = [alert.findtext("{*}identifier") and _shapes(alert.find("{*}info")) is not None for alert in alerts]
        if written.tzinfo is None or not all(whole) or len(whole) != len(root.findall("{*}contentObject")):
            raise ValueError("a time without a zone, or an entry that is not a whole CAP alert")
    except ExperimentError as error:
        raise _blind(f"the Rural Fire Service answered HTTP {error.status}") from None
    except httpx.HTTPError as error:
        raise _blind(f"the Rural Fire Service could not be reached ({type(error).__name__})") from None
    except (ElementTree.ParseError, ValueError, AttributeError):
        raise _blind("the Rural Fire Service's feed could not be understood") from None
    return written, alerts


def _in_or_near_state(lat: float, lon: float) -> bool:
    return -38.6 <= lat <= -27.1 and 139.9 <= lon <= 154.7


def _covered(lat: float, lon: float) -> bool:
    """In New South Wales, or so close to its border that this rough outline cannot tell."""
    return _km(lat, lon, 0, BORDER) <= 10 and _km(lat, lon, 0, CANBERRA) > 0


def _shapes(info) -> list:
    """(radius in km, [(latitude, longitude)]) of every polygon and circle. One far outside the state is a mistake."""
    texts = [f"{shape.text or ''} 0" for shape in info.findall("{*}area/{*}polygon")]
    texts += [circle.text or "" for circle in info.findall("{*}area/{*}circle")]
    shapes = []
    for *pairs, radius in filter(None, map(str.split, texts)):
        points = [tuple(map(float, pair.split(","))) for pair in pairs]
        if points and all(_in_or_near_state(lat, lon) for lat, lon in points):
            shapes.append((float(radius), points))
    return shapes


def _km(lat: float, lon: float, radius: float, shape: list) -> float:
    """From a place to the nearest edge of a shape, on a flat map around the place; 0 inside it."""
    east = 111.32 * math.cos(math.radians(lat))
    points = [((there[1] - lon) * east, (there[0] - lat) * 110.57) for there in shape]
    inside, nearest = False, min(math.hypot(x, y) for x, y in points)
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if (y1 > 0) != (y2 > 0) and x1 - y1 * (x2 - x1) / (y2 - y1) > 0:
            inside = not inside
        length = (x2 - x1) ** 2 + (y2 - y1) ** 2
        along = 0 if not length else max(0, min(1, -(x1 * (x2 - x1) + y1 * (y2 - y1)) / length))
        nearest = min(nearest, math.hypot(x1 + along * (x2 - x1), y1 + along * (y2 - y1)))
    return 0 if inside else max(0, nearest - radius)


def _read() -> dict:
    """Both feeds, or an error. The alert areas are written only when one changes, so only the fires can be too old."""
    now, written, alerts = datetime.now(timezone.utc), {}, []
    for name, url in FEEDS.items():
        written[name], found = _feed(url)
        alerts += [(name, alert) for alert in found]
    read_at = now.astimezone(written["fire"].tzinfo).isoformat(timespec="seconds")  # in the source's own time zone
    if abs(now - written["fire"]) > OLDEST:
        raise _blind(f"the newest list is from {written['fire'].isoformat()}, too far from this computer's time, {read_at}")
    _save({**_state(), "last_read": read_at})
    return {"read_at": read_at, "alerts": alerts,
            "source_updated": {name: when.isoformat() for name, when in written.items()}}


def _warning(name: str, alert, place: dict) -> dict:
    """One alert in the source's own words, and how far it is from a place."""
    info = alert.find("{*}info")
    extra = {one.findtext("{*}valueName"): one.findtext("{*}value") for one in info.findall("{*}parameter")}
    headline, shapes = info.findtext("{*}headline") or "", _shapes(info)
    known = shapes and "unmapped incident" not in headline.casefold()  # drawn in the middle of its council area
    return {
        "id": f"{name}/{(alert.findtext('{*}identifier') or '').rsplit(':', 1)[-1]}",
        "message": f"{alert.findtext('{*}status')}, {alert.findtext('{*}msgType')}",
        "level": extra.get("AlertLevel") or info.findtext("{*}severity"),
        "headline": headline,
        "distance_km": round(min(_km(place["lat"], place["lon"], *shape) for shape in shapes), 1) if known else None,
        "event": info.findtext("{*}event"),
        "status": extra.get("Status"),
        "size": extra.get("Fireground"),
        "official_advice": info.findtext("{*}instruction"),
        "updated": alert.findtext("{*}sent"),
        "link": info.findtext("{*}web") or SITE,
    }


def _near(place: dict, alerts: list) -> list:
    """The highest level first, then the closest. A warning whose place is unknown is always kept."""
    found = [_warning(name, alert, place) for name, alert in alerts]
    near = [one for one in found if one["distance_km"] is None or one["distance_km"] <= place["km"]]
    return sorted(near, key=lambda one: (LEVELS.get(one["level"], 0), one["distance_km"] or 0))


def _places() -> dict:
    if not _state()["places"]:
        raise ExperimentError('No place is watched yet. Next: co warnings add Home --lat -33.71 --lon 150.31')
    return _state()["places"]


@warnings_app.command("add", epilog='Example: co warnings add "Mum" --at "Katoomba NSW" --km 25')
def add(
    name: str = typer.Argument(..., help="What you call the place, such as Home"),
    at: str = typer.Option(None, "--at", help="A place name or address, looked up with co maps"),
    lat: float = typer.Option(None, min=-90, max=90, help="Latitude, such as -33.71, in place of --at"),
    lon: float = typer.Option(None, min=-180, max=180, help="Longitude, such as 150.31"),
    km: float = typer.Option(25, min=1, max=500, help="How far around the place a fire matters"),
):
    """Remember a place in New South Wales, or change it. Changes only the list on this computer."""
    from .planes import _where

    if bool(at) == (lat is not None and lon is not None):
        raise ExperimentError("Give --at, or both --lat and --lon. Next: co warnings add --help")
    lat, lon, found = _where(at, lat, lon)
    if not _covered(lat, lon):
        raise ExperimentError(f"{found or 'This place'} ({lat}, {lon}) is not in New South Wales, and no other "
                              "state's warnings can be read here. Next: use the official app or site for that place")
    state = _state()
    state["places"][name] = {"lat": lat, "lon": lon, "km": km}
    _save(state)
    emit({"place": name, "found": found, **state["places"][name], "important": IMPORTANT,
          "note": "Fires across the state border, or in the ACT, are not seen. Next: co warnings now"})


@warnings_app.command("rm", epilog='Example: co warnings rm "Mum"')
def rm(name: str = typer.Argument(..., help="The place's name")):
    """Forget a place. Changes only the list on this computer."""
    state = _state()
    if not state["places"].pop(name, None):
        raise ExperimentError(f"{name} is not on the list: {', '.join(state['places']) or 'it is empty'}. Next: co warnings now")
    _save(state)
    emit({"forgotten": name, "places": state["places"]})


@warnings_app.command("now", epilog="Example: co warnings now")
def now():
    """Print the official fire warnings near every place, and when the source wrote them. It fails when it cannot see. Read-only."""
    places, read = _places(), _read()
    answer = []
    for name, place in places.items():
        near = _near(place, read["alerts"])
        note = {} if near else {"note": f"The Rural Fire Service lists nothing within {place['km']:g} km. That does not "
                                        "mean it is safe there."}
        answer.append({"place": name, "within_km": place["km"], "warnings": near, **note})
    emit({"places": answer, "listed_in_the_state": len(read.pop("alerts")), **read, "source": SOURCE, "important": IMPORTANT})


@warnings_app.command("show", epilog="Example: co warnings show fire/688361")
def show(warning: str = typer.Argument(..., help="A warning's id from co warnings now")):
    """Print one warning's official text, whole and unchanged. Read-only."""
    read = _read()
    for name, alert in read.pop("alerts"):
        if _warning(name, alert, {"lat": 0, "lon": 0})["id"] == warning:
            fields = [(one.tag.rsplit("}", 1)[-1], one.text) for one in alert.iter() if one.text and one.text.strip()]
            text = "\n".join(f"{field}: {re.sub('<br */?>', chr(10), value.strip())}" for field, value in fields
                             if field not in ("polygon", "circle"))
            return emit({"id": warning, "official_text": text, **read, "source": SOURCE, "important": IMPORTANT})
    raise ExperimentError(f"{warning} is not listed now. The source gives no reason, and it does not mean the danger is "
                          "over. Next: co warnings now")


def _changes(before: dict, after: dict) -> list:
    """What to tell somebody, from {(place, id): warning} then and now."""
    told = [{"what": "new", "place": key[0], "warning": one} for key, one in after.items() if key not in before]
    for key in [key for key in after if key in before]:
        was = {field: before[key][field] for field in COMPARED if before[key][field] != after[key][field]}
        if was:
            told.append({"what": "changed", "place": key[0], "warning": after[key], "was": was})
    return told + [{"what": "no longer listed near here", "place": key[0], "warning": before[key],
                    "note": "The source gives no reason. It does not mean the danger is over."}
                   for key in before if key not in after]


@warnings_app.command("watch", epilog="Example: co warnings watch --every 10")
def watch(every: int = typer.Option(10, min=5, max=60, help="Minutes between two looks")):
    """Keep looking. Prints a line for each new, changed or ended warning, and for each look that fails. Runs until stopped."""
    before, blind = {}, True
    _places()
    while True:
        try:
            places, read = _places(), _read()  # a place added while this runs is watched from the next look on
            before = {key: one for key, one in before.items() if key[0] in places}
            after = {(name, one["id"]): one for name, place in places.items() for one in _near(place, read["alerts"])}
            told = ([{"what": "can see the warnings", "places": places}] if blind else []) + _changes(before, after)
            before, blind = after, False
        except ExperimentError as error:
            told, read, blind = [{"what": "cannot see", "note": str(error)}], {}, True
        for one in told:
            emit({**one, "read_at": read.get("read_at"), "source": SOURCE, "important": IMPORTANT})
        sys.stdout.flush()
        time.sleep(every * 60)

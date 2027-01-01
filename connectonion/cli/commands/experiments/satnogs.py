"""SatNOGS (#4310): satellites that volunteers' ground stations have recorded, and what will fly over next."""

import json
import math
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl, urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, request
from .planes import LAT, LON, PLACE, WINDS, _where

satnogs_app = group(
    "satnogs",
    "SatNOGS: listen to satellites that volunteers have recorded, and see which will fly over.",
    "no sign-in; the network answers about 60 requests an hour. passes also needs pip install 'connectonion\\[satnogs]'. "
    "Most satellites are beeps and noise. The space station (ISS) can carry voices, and the METEOR-M weather satellites "
    "send pictures of the clouds. This listens to satellites; it does not name aircraft (co planes) and "
    "it cannot record on demand, which only people who run a station can do",
    "heard --lat -33.87 --lon 151.21",
)

NETWORK, ORBITS = "https://network.satnogs.org/api", "https://db.satnogs.org/api/tle/"
CREDIT = "SatNOGS Network, CC BY-SA 4.0"
FROM = 10  # degrees above the horizon; below that, houses and hills are in the way
ASKED = 5  # stations asked per search, to stay well under the hourly limit


def _ask(url: str, **params):
    try:
        return request(url, params=params, whole=True, timeout=60)
    except httpx.TransportError as error:
        raise ExperimentError(f"No answer from {urlparse(url).hostname} ({type(error).__name__}). Next: check the "
                              "internet connection and run it again") from None
    except ExperimentError as error:
        if error.status == 429:
            raise ExperimentError("SatNOGS answers about 60 requests an hour without an account, and this was one too "
                                  "many. Next: run it again in an hour", status=429) from None
        raise


def _daily(name: str, url: str) -> list:
    """A whole public list, kept for a day, so that a search does not ask a volunteer project for it each time."""
    from ....environment import global_config_dir

    path = global_config_dir() / f"satnogs-{name}.json"
    if path.exists() and time.time() - path.stat().st_mtime < 86400:
        return json.loads(path.read_text(encoding="utf-8"))
    found, more = [], {"format": "json"}
    while more:
        answer = _ask(url, **more)
        found += answer.json()
        more = dict(parse_qsl(urlparse(answer.links.get("next", {}).get("url", "")).query))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found), encoding="utf-8")
    return found


def _km(lat: float, lon: float, station: dict) -> int:
    there, here = math.radians(station["lat"]), math.radians(lat)
    turn = math.radians(station["lng"] - lon)
    chord = math.sin((there - here) / 2) ** 2 + math.cos(here) * math.cos(there) * math.sin(turn / 2) ** 2
    return round(2 * 6371 * math.asin(math.sqrt(chord)))


def _nearest(lat: float, lon: float) -> list:
    """(km, station), closest first, for stations that were connected in the last three days."""
    since = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    alive = [one for one in _daily("stations", f"{NETWORK}/stations/") if (one.get("last_seen") or "") > since]
    return sorted(((_km(lat, lon, one), one) for one in alive), key=lambda pair: pair[0])


def _recording(seen: dict, km: Optional[int] = None) -> dict:
    files = [one["payload_demod"] for one in seen["demoddata"]]
    pictures = sum(file.endswith((".png", ".jpg")) for file in files)
    signal = seen.get("transmitter_description") or ""
    return {
        "id": seen["id"], "satellite": seen["tle0"].removeprefix("0 "), "start": seen["start"], "end": seen["end"],
        "station": seen["station_name"], **({} if km is None else {"km": km}), "highest_degrees": round(seen["max_altitude"]),
        "signal": signal, "voice_channel": "voice" in signal.lower(),
        "sound": bool(seen["payload"] or seen["archive_url"]), "pictures": pictures, "data_frames": len(files) - pictures,
        "signal_confirmed": bool(files) or seen["waterfall_status"] == "with-signal", "rating": seen["status"],
        "page": f"https://network.satnogs.org/observations/{seen['id']}/",
    }


def _worth(one: dict) -> tuple:
    return (one["voice_channel"] or one["pictures"] > 0, one["signal_confirmed"], one["sound"], one["highest_degrees"])


@satnogs_app.command("heard", epilog="Example: co satnogs heard --lat -33.87 --lon 151.21  |  co satnogs heard Sydney --hours 48")
def heard(
    place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
    hours: int = typer.Option(24, min=1, max=168, help="How far back to look"),
    km: int = typer.Option(500, min=1, max=5000, help="How far away a station may be"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=100, help="How many recordings"),
    everything: bool = typer.Option(False, "--all", help="Also recordings that are not rated good"),
):
    """List satellites that the nearest ground stations recorded lately: voices and pictures first, then the strongest passes. Says what each recording holds, since some have pictures and no sound. Read-only."""
    lat, lon, name = _where(place, lat, lon)
    stations = _nearest(lat, lon)
    if not stations:
        raise ExperimentError("No SatNOGS station was connected in the last three days. Next: try again later")
    near = [pair for pair in stations if pair[0] <= km][:ASKED]
    if not near:
        away, closest = stations[0]
        raise ExperimentError(f"No active station within {km} km. The closest is {closest['name']}, {away} km away. "
                              f"Next: repeat with --km {min(5000, away + 1)}")
    now = datetime.now(timezone.utc)
    window = {"start": f"{now - timedelta(hours=hours):%Y-%m-%dT%H:%M:%SZ}", "end": f"{now:%Y-%m-%dT%H:%M:%SZ}"}
    found = []
    for away, station in near:
        rows = _ask(f"{NETWORK}/observations/", format="json", ground_station=station["id"],
                    status=None if everything else "good", **window).json()
        # The API ignores a filter it does not know and answers with everything, so check that it did filter.
        found += [_recording(row, away) for row in rows if row["ground_station"] == station["id"]]
    found.sort(key=_worth, reverse=True)
    emit({**({"place": name} if name else {}), "recordings": found[:limit], "more": max(0, len(found) - limit),
          "stations_asked": [{"name": one["name"], "km": away} for away, one in near], "source": CREDIT})


@satnogs_app.command("get", epilog="Example: co satnogs get 15736076 --output recordings")
def get(
    observation: int = typer.Argument(..., min=1, help="Number from heard, or from the address of its page"),
    output: Path = typer.Option(Path("."), "--output", "-o", help="Folder to write in"),
    frames: int = typer.Option(20, min=0, max=500, help="How many data files at most; pictures always come first"),
):
    """Download one recording: the sound, the picture of the signal, pictures and data. Creates a folder satnogs-<id> with them and a credit.txt to pass on with them."""
    folder = output / f"satnogs-{observation}"
    if folder.exists():
        raise ExperimentError(f"{folder} is there already. Next: use it, or give another --output")
    seen = _ask(f"{NETWORK}/observations/{observation}/", format="json").json()
    if seen["status"] == "future":
        raise ExperimentError(f"This one is still to come: it starts at {seen['start']}. Next: get it after {seen['end']}")
    data = sorted((one["payload_demod"] for one in seen["demoddata"]), key=lambda url: not url.endswith((".png", ".jpg")))
    folder.mkdir(parents=True)
    saved, missing = [], []
    for url in filter(None, [seen["payload"], seen["waterfall"], *data[:frames]]):
        name = Path(urlparse(url).path).name
        try:
            (folder / name).write_bytes(_ask(url).content)
            saved.append(name)
        except ExperimentError as error:
            missing.append(f"{name}: {str(error).splitlines()[0]}")
    about = _recording(seen)
    (folder / "credit.txt").write_text(f"{about['satellite']}, {seen['start']}, recorded by {seen['station_name']}.\n"
                                       f"{about['page']}\n{CREDIT}\n", encoding="utf-8")
    emit({"folder": str(folder), "files": saved, "missing": missing, "data_left_out": max(0, len(data) - frames),
          **({"sound_in_archive": seen["archive_url"]} if not seen["payload"] and seen["archive_url"] else {}),
          "recording": about, "source": CREDIT})


def _crossings(satellite, spot, start, end) -> list:
    """Each pass as (rise, highest, set). One that is already up at the start, or still up at the end, is left out."""
    times, events = satellite.find_events(spot, start, end, altitude_degrees=FROM)
    return [tuple(times[at:at + 3]) for at in range(len(events) - 2) if list(events[at:at + 3]) == [0, 1, 2]]


def _look(satellite, spot, when) -> tuple:
    height, direction, _ = (satellite - spot).at(when).altaz()
    return round(height.degrees), WINDS[round(direction.degrees / 22.5) % 16]


@satnogs_app.command("passes", epilog="Example: co satnogs passes --lat -33.87 --lon 151.21 --satellite ISS --height 10")
def passes(
    place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
    hours: int = typer.Option(12, min=1, max=72, help="How far ahead"),
    satellite: str = typer.Option("", help="Only satellites with a word in their name that starts so, such as ISS or METEOR"),
    height: int = typer.Option(60, min=FROM, max=90, help="Only passes that climb at least this high, in degrees"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=200, help="How many passes, the next one first"),
):
    """Work out on this computer which satellites will fly over a place, when, how high and where to look. Times are when a satellite can be heard, which says nothing about seeing it. Read-only."""
    try:
        from skyfield.api import EarthSatellite, load, wgs84
    except ImportError:
        raise ExperimentError("The orbit library is not installed. Next: pip install 'connectonion[satnogs]'") from None
    lat, lon, name = _where(place, lat, lon)
    known = [one for one in _daily("orbits", ORBITS) if re.search(rf"\b{re.escape(satellite)}", one["tle0"], re.I)]
    if not known:
        raise ExperimentError(f"SatNOGS has no satellite with a word that starts with {satellite}. Next: a shorter part of it")
    clock, now = load.timescale(builtin=True), datetime.now(timezone.utc)
    start, end, spot = clock.from_datetime(now), clock.from_datetime(now + timedelta(hours=hours)), wgs84.latlon(lat, lon)
    found = []
    for one in known:
        orbit = EarthSatellite(one["tle1"], one["tle2"], one["tle0"].removeprefix("0 "), clock)
        if abs(start - orbit.epoch) > 14:  # an orbit this old puts the satellite in the wrong part of the sky
            continue
        for rise, top, fall in _crossings(orbit, spot, start, end):
            highest, direction = _look(orbit, spot, top)
            if highest >= height:
                found.append({"satellite": orbit.name, "norad": one["norad_cat_id"], **dict(zip(
                    ("rises", "highest", "sets"), (when.utc_datetime().astimezone().isoformat(timespec="seconds")
                                                   for when in (rise, top, fall)))),
                    "highest_degrees": highest, "comes_from": _look(orbit, spot, rise)[1], "highest_in": direction,
                    "goes_to": _look(orbit, spot, fall)[1]})
    found.sort(key=lambda one: one["rises"])
    emit({**({"place": name} if name else {}), "passes": found[:limit], "more": max(0, len(found) - limit),
          "counted_from": f"{FROM} degrees above the horizon", "source": "Orbits: SatNOGS DB, CC BY-SA 4.0"})

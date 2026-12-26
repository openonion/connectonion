"""Sun, moon and tides for a place (#4335), worked out on this computer.

The sun's position is the Astronomical Almanac's low-precision formula, the moon's the largest terms of Meeus,
Astronomical Algorithms, chapter 47. Tides come from the opentideconstants package, an optional extra.
"""

import math
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
from typing import Optional
from zoneinfo import ZoneInfo

import typer

from .api import ExperimentError, emit, group

almanac_app = group(
    "almanac",
    "Sun, golden hour, moon and tides for a place and a date.",
    "none for the sun and the moon. Tides need pip install opentideconstants, which downloads a few MB of tide "
    "constants the first time. A city name is found offline; any other place name is looked up with co maps",
    "day Sydney",
    writes="Read-only.",
)

RISE = -0.833  # the sun's or moon's centre when its top edge shows: half its width plus the air's bending
GOLDEN_HIGH, GOLDEN_LOW, CIVIL = 6, -4, -6
GAUGE_KM = 50
NOT_SAFETY = ("A prediction from past sea levels: wind and air pressure move the real water. Not for navigation, diving "
              "or rock fishing.")
PHASES = ("new moon", "waxing crescent", "first quarter", "waxing gibbous",
          "full moon", "waning gibbous", "last quarter", "waning crescent")
PLACE = typer.Argument(None, help="A city, or any place name that co maps can find; or give --lat and --lon")
LAT = typer.Option(None, min=-90, max=90, help="Latitude, such as -33.87")
LON = typer.Option(None, min=-180, max=180, help="Longitude, such as 151.21")
DATE = typer.Option(None, "--date", help="The first day, such as 2027-01-02; today at the place if left out")
DAYS = typer.Option(1, "--days", min=1, max=31, help="How many days")

# Degrees, and how many times the moon's distance from the sun (D), the sun's anomaly (M), the moon's (N) and the
# moon's distance from its node (F) go into each sine.
MOON_LONGITUDE = ((6.2888, 0, 0, 1, 0), (1.2740, 2, 0, -1, 0), (0.6583, 2, 0, 0, 0), (0.2136, 0, 0, 2, 0),
                  (-0.1851, 0, 1, 0, 0), (-0.1143, 0, 0, 0, 2), (0.0588, 2, 0, -2, 0), (0.0571, 2, -1, -1, 0),
                  (0.0533, 2, 0, 1, 0), (0.0458, 2, -1, 0, 0), (-0.0409, 0, 1, -1, 0), (-0.0347, 1, 0, 0, 0),
                  (-0.0304, 0, 1, 1, 0), (0.0153, 2, 0, 0, -2))
MOON_LATITUDE = ((5.1281, 0, 0, 0, 1), (0.2806, 0, 0, 1, 1), (0.2777, 0, 0, 1, -1), (0.1732, 2, 0, 0, -1),
                 (0.0554, 2, 0, -1, 1), (0.0463, 2, 0, -1, -1), (0.0326, 2, 0, 0, 1), (0.0172, 0, 0, 2, 1))


def _sun(days: float) -> tuple:
    """Ecliptic longitude and latitude and the parallax, in degrees, so many days after 2000-01-01 12:00 UTC."""
    anomaly = math.radians(357.529 + 0.98560028 * days)
    return 280.459 + 0.98564736 * days + 1.915 * math.sin(anomaly) + 0.020 * math.sin(2 * anomaly), 0, 0


def _moon(days: float) -> tuple:
    d, m, n, f = (math.radians(start + rate * days) for start, rate in (
        (297.8502, 12.19074912), (357.5291, 0.98560028), (134.9634, 13.06499295), (93.2721, 13.22935024)))

    def add(terms):
        return sum(size * math.sin(a * d + b * m + c * n + e * f) for size, a, b, c, e in terms)

    parallax = 0.9507 + 0.0518 * math.cos(n) + 0.0095 * math.cos(2 * d - n) + 0.0078 * math.cos(2 * d)
    return 218.3164 + 13.17639648 * days + add(MOON_LONGITUDE), add(MOON_LATITUDE), parallax


def _days(moment: float) -> float:
    return (moment - 946728000) / 86400


def _height(body, moment: float, lat: float, lon: float) -> float:
    """How many degrees the body's centre stands above the horizon, seen from the ground, without the air's bending."""
    days = _days(moment)
    along, across, parallax = body(days)
    along, across, tilt, here = map(math.radians, (along, across, 23.439 - 0.0000004 * days, lat))
    declination = math.asin(math.sin(across) * math.cos(tilt) + math.cos(across) * math.sin(tilt) * math.sin(along))
    ascension = math.atan2(math.sin(along) * math.cos(tilt) - math.tan(across) * math.sin(tilt), math.cos(along))
    turned = math.radians(280.46062 + 360.98564737 * days + lon) - ascension
    height = math.asin(math.sin(here) * math.sin(declination)
                       + math.cos(here) * math.cos(declination) * math.cos(turned))
    return math.degrees(height) - parallax * math.cos(height)


def _crossings(value, start: float, end: float, step: float):
    """(moment, whether it went up) each time value(moment) changes sign."""
    while start < end:
        after = min(start + step, end)
        low, high, up = start, after, value(after) >= 0
        if (value(low) >= 0) != up:
            while high - low > 1:
                middle = (low + high) / 2
                low, high = (low, middle) if (value(middle) >= 0) == up else (middle, high)
            yield high, up
        start = after


def _local(moment: float, zone: str) -> str:
    return datetime.fromtimestamp(round(moment / 60) * 60, ZoneInfo(zone)).isoformat(timespec="minutes")


def _bounds(day: date, zone: str, days: int = 1) -> tuple:
    return tuple(datetime.combine(edge, time(), ZoneInfo(zone)).timestamp() for edge in (day, day + timedelta(days=days)))


def _passes(body, spot: dict, day: date, height: float) -> tuple:
    """When the body first rises above this height on this date, and when it first sinks below it; None if never."""
    start, end = _bounds(day, spot["timezone"])
    found = list(_crossings(lambda at: _height(body, at, spot["latitude"], spot["longitude"]) - height, start, end, 600))
    return tuple(next((_local(at, spot["timezone"]) for at, up in found if up is wanted), None) for wanted in (True, False))


def _sun_day(spot: dict, day: date) -> dict:
    (dawn, dusk), (rise, sets), (low_up, low_down), (high_up, high_down) = (
        _passes(_sun, spot, day, height) for height in (CIVIL, RISE, GOLDEN_LOW, GOLDEN_HIGH))
    answer = {"date": day.isoformat(), "dawn": dawn, "sunrise": rise, "golden_hour_morning": [low_up, high_up],
              "golden_hour_evening": [high_down, low_down], "sunset": sets, "dusk": dusk}
    if rise or sets:
        return answer
    noon = _height(_sun, sum(_bounds(day, spot["timezone"])) / 2, spot["latitude"], spot["longitude"])
    return {**answer, "note": "The sun stays up all day." if noon > RISE else "The sun does not rise."}


def _ahead(moment: float) -> float:
    """How many degrees the moon is ahead of the sun: 0 new, 180 full."""
    return (_moon(_days(moment))[0] - _sun(_days(moment))[0]) % 360


def _moon_day(spot: dict, day: date) -> dict:
    rise, sets = _passes(_moon, spot, day, RISE)
    ahead = _ahead(sum(_bounds(day, spot["timezone"])) / 2)
    return {"moonrise": rise, "moonset": sets, "phase": PHASES[round(ahead / 45) % 8],
            "lit_percent": round(50 * (1 - math.cos(math.radians(ahead))))}


def _where(place: Optional[str], lat: Optional[float], lon: Optional[float]) -> dict:
    """The place with its coordinates and timezone, from the city list that co rem's weather uses."""
    from ....forecast.cities import PlaceNotFound, find
    from .planes import _where as look_up

    if place and lat is None and lon is None:
        try:
            return find(place)
        except PlaceNotFound:
            lat, lon, place = look_up(place, None, None)
    elif place or lat is None or lon is None:
        raise ExperimentError("Give a place name, or both --lat and --lon. Next: co almanac day --help")
    return {**find(f"{lat:.2f},{lon:.2f}"), **({"name": place} if place else {})}


def _day(text: Optional[str], zone: str) -> date:
    if text is None:
        return datetime.now(ZoneInfo(zone)).date()
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise ExperimentError(f"--date {text} is not a date. Next: write it as 2027-01-02") from None
    if not 1950 <= day.year <= 2100:
        raise ExperimentError(f"--date {text}: the formulas hold from 1950 to 2100. Next: pick a year in that range")
    return day


def _tides(spot: dict, day: date, days: int) -> dict:
    """High and low water at the nearest gauge, or why there is none."""
    try:
        from opentideconstants import OpenTideConstants, OpenTideConstantsError
    except ImportError:
        raise ExperimentError("Tides need one more package. Next: pip install 'connectonion[almanac]'") from None
    start, stop = (datetime.fromtimestamp(edge, timezone.utc) for edge in _bounds(day, spot["timezone"], days))
    try:
        with OpenTideConstants() as constants:
            near = constants.nearest(lat=spot["latitude"], lon=spot["longitude"], kind="tide", include_fallback=True)
            gauge = {"name": near.station.name, "distance_km": round(near.distance_km, 1), "id": near.station.station_id}
            if near.distance_km > GAUGE_KM:
                return {"tides": [], "nearest_gauge": gauge, "note": f"No tide gauge within {GAUGE_KM} km. "
                        "Inland that means there is no tide; on a coast, only that this dataset has no gauge there."}
            found = constants.extremes(near.station, start=start, stop=stop)
            credit, used = constants.attribution([near.station]), near.station.recommended_set
            if used:  # a few thousand points come from an ocean model and never had an instrument
                gauge["constants_from"] = str(used.source_type.value)
    except OpenTideConstantsError as error:
        raise ExperimentError(f"The tide data gave no answer: {error}. Next: check the internet connection and the date, "
                              "then repeat the command") from None
    answer = {"tides": [{"time": _local(one.time.timestamp(), spot["timezone"]), "type": str(one.type.value),
                         "height_m": round(one.height_m, 2)} for one in found.items],
              "zero": found.datum_name, "gauge": gauge, "credit": credit, "note": NOT_SAFETY}
    if used:
        answer["commercial_use"] = used.licence.commercial_use
        if used.fallback:
            answer["caution"] = used.fallback.otc_finding
    return answer


def _head(spot: dict) -> dict:
    return {"place": spot["name"], "country": spot["country_code"] or None, "lat": spot["latitude"],
            "lon": spot["longitude"], "timezone": spot["timezone"]}


@almanac_app.command("day", epilog='Example: co almanac day Sydney --date 2027-01-02  |  co almanac day "Bondi Beach"')
def day_(place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON, day: Optional[str] = DATE):
    """Show one day at a place: sun, golden hour, moon, and high and low water. Times are the place's own; null means it does not happen on that date. Read-only."""
    spot = _where(place, lat, lon)
    first = _day(day, spot["timezone"])
    try:
        sea = _tides(spot, first, 1)
    except ExperimentError as error:  # the sun and the moon are still a good answer without the sea
        sea = {"tides": None, "note": str(error)}
    emit({**_head(spot), "sun": _sun_day(spot, first), "moon": _moon_day(spot, first), "sea": sea})


@almanac_app.command("sun", epilog="Example: co almanac sun Shanghai --days 7")
def sun(place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
        day: Optional[str] = DATE, days: int = DAYS):
    """Show dawn, sunrise, golden hour, sunset and dusk. Golden hour is the sun from 4 degrees below the horizon to 6 above; dawn and dusk are 6 below. Hills and buildings hide the sun earlier. Read-only."""
    spot = _where(place, lat, lon)
    first = _day(day, spot["timezone"])
    emit({**_head(spot), "days": [_sun_day(spot, first + timedelta(days=after)) for after in range(days)]})


@almanac_app.command("tides", epilog="Example: co almanac tides Sydney --days 3")
def tides(place: Optional[str] = PLACE, lat: Optional[float] = LAT, lon: Optional[float] = LON,
          day: Optional[str] = DATE, days: int = DAYS):
    """Predict high and low water at the nearest gauge within 50 km, in metres from mean sea level (a printed table counts from a low-water mark, so its numbers are higher). Not for navigation. Read-only."""
    spot = _where(place, lat, lon)
    emit({**_head(spot), **_tides(spot, _day(day, spot["timezone"]), days)})


class Phase(str, Enum):
    new, first, full, last = PHASES[::2]


@almanac_app.command("next", epilog='Example: co almanac next "full moon"  |  co almanac next "new moon" Sydney --count 3')
def next_(phase: Phase = typer.Argument(..., help="Which phase of the moon"),
          place: Optional[str] = typer.Argument(None, help="Whose clock to use; UTC if left out"),
          day: Optional[str] = typer.Option(None, "--date", help="Search from this day on; today if left out"),
          count: int = typer.Option(1, "--count", "-n", min=1, max=13, help="How many")):
    """Say when the next new moon, first quarter, full moon or last quarter is, to within a few minutes. Read-only."""
    zone = _where(place, None, None)["timezone"] if place else "UTC"
    start = _bounds(_day(day, zone), zone)[0] if day else datetime.now(timezone.utc).timestamp()
    target = PHASES.index(phase.value) * 45
    found = _crossings(lambda at: (_ahead(at) - target + 180) % 360 - 180, start, start + (count + 1) * 30 * 86400, 21600)
    emit({"phase": phase.value, "timezone": zone, "times": [_local(at, zone) for at, up in found if up][:count]})

"""Where things stand in the sky (#4281), for co telescope. Angles are degrees, moments are seconds since 1970."""

import re
from datetime import datetime
from math import asin, atan2, cos, degrees, radians, sin, sqrt
from typing import Optional
from urllib.parse import quote

import httpx

from .api import ExperimentError, request

CATALOGUES = ("https://cds.unistra.fr/cgi-bin/nph-sesame/-oI/SNV", "https://vizier.cfa.harvard.edu/viz-bin/nph-sesame/-oI/SNV")
HORIZONS = "https://ssd.jpl.nasa.gov/api/horizons.api"
PLANETS = {"mercury": 199, "venus": 299, "moon": 301, "mars": 499, "jupiter": 599, "saturn": 699, "uranus": 799, "neptune": 899}
LOWEST = 10  # degrees above the horizon; lower is haze, trees and houses
DARK = -12   # height of the Sun when the sky is dark enough for a picture


def _days(moment: float) -> float:
    return moment / 86400 + 2440587.5 - 2451545.0  # since noon on 1 January 2000


def _sin(angle: float) -> float:
    return sin(radians(angle))


def _cos(angle: float) -> float:
    return cos(radians(angle))


def precess(ra: float, dec: float, moment: float, back: bool = False) -> tuple:
    """J2000 to today's coordinates, or back. The sky's grid has turned by a third of a degree since 2000."""
    t = _days(moment) / 36525
    first = (2306.2181 * t + 0.30188 * t * t) / 3600
    last = (2306.2181 * t + 1.09468 * t * t) / 3600
    tilt = (2004.3109 * t - 0.42665 * t * t) / 3600
    if back:
        first, last, tilt = -last, -first, -tilt
    across = _cos(dec) * _cos(ra + first)
    turned = degrees(atan2(_cos(dec) * _sin(ra + first), _cos(tilt) * across - _sin(tilt) * _sin(dec))) + last
    return turned % 360, degrees(asin(_sin(tilt) * across + _cos(tilt) * _sin(dec)))


def sun(moment: float) -> tuple:
    """Where the Sun is in today's coordinates, to about 0.01 degrees (the Astronomical Almanac's short formula)."""
    n = _days(moment)
    g = 357.528 + 0.9856003 * n
    along, tilt = 280.460 + 0.9856474 * n + 1.915 * _sin(g) + 0.020 * _sin(2 * g), 23.439 - 0.0000004 * n
    return degrees(atan2(_cos(tilt) * _sin(along), _cos(along))) % 360, degrees(asin(_sin(tilt) * _sin(along)))


def sidereal(lon: float, moment: float) -> float:
    """The right ascension that is due south or north of a longitude just now, in degrees."""
    return (280.46061837 + 360.98564736629 * _days(moment) + lon) % 360


def height(ra: float, dec: float, lat: float, lon: float, moment: float) -> tuple:
    """(degrees above the horizon, compass direction) from a place on Earth."""
    turn = sidereal(lon, moment) - ra
    up = _sin(lat) * _sin(dec) + _cos(lat) * _cos(dec) * _cos(turn)
    around = atan2(-_cos(dec) * _sin(turn), _cos(lat) * _sin(dec) - _sin(lat) * _cos(dec) * _cos(turn))
    return degrees(asin(up)), degrees(around) % 360


def apart(one: tuple, other: tuple) -> float:
    half = _sin((one[1] - other[1]) / 2) ** 2 + _cos(one[1]) * _cos(other[1]) * _sin((one[0] - other[0]) / 2) ** 2
    return degrees(2 * asin(sqrt(half)))


def _planet(name: str, lat: float, lon: float, moment: float) -> tuple:
    """From NASA's Horizons, seen from about this place: the Moon shifts by up to a degree with where you stand. A tenth
    of a degree is exact enough for that and does not tell NASA the address."""
    answer = request(HORIZONS, params={
        "format": "json", "COMMAND": f"'{PLANETS[name]}'", "OBJ_DATA": "'NO'", "EPHEM_TYPE": "'OBSERVER'", "CENTER": "'coord@399'",
        "SITE_COORD": f"'{lon:.1f},{lat:.1f},0'", "TLIST": f"'{_days(moment) + 2451545.0}'", "QUANTITIES": "'2'",
        "ANG_FORMAT": "'DEG'", "CSV_FORMAT": "'YES'"})
    row = answer["result"].split("$$SOE")[1].split("$$EOE")[0].split(",")
    return float(row[3]), float(row[4])


def _catalogue(name: str) -> tuple:
    """The J2000 place of a star or a deep-sky object, from the name service of the Strasbourg data centre (CDS)."""
    for service in CATALOGUES:
        try:
            found = re.search(r"%J +([\d.]+) +([-+][\d.]+)", request(f"{service}?{quote(name)}", raw=True))
        except (ExperimentError, httpx.HTTPError):
            continue  # the second address is the same service at Harvard
        if found:
            return float(found[1]), float(found[2])
        raise ExperimentError(f"The name service gave no position for {name}. Next: try its catalogue number, such as M42 or "
                              "NGC 7293, or give the place itself with --ra and --dec")
    raise ExperimentError("The name service did not answer. Next: give the place itself with --ra and --dec")


def target(name: Optional[str], ra: Optional[float], dec: Optional[float], place: tuple, moment: float) -> tuple:
    """(label, today's coordinates). J2000 is what catalogues print; the Moon and planets come in today's already."""
    if name and ra is None and dec is None:
        known = name.strip().casefold()
        if known == "sun":
            return "the Sun", sun(moment)
        return name, _planet(known, *place, moment) if known in PLANETS else precess(*_catalogue(name), moment)
    if name or ra is None or dec is None:
        raise ExperimentError("Give a name, or both --ra and --dec in degrees. Next: co telescope find --help")
    return f"{ra} {dec}", precess(ra, dec, moment)


def _clock(moment: float) -> str:
    return datetime.fromtimestamp(moment).astimezone().isoformat(timespec="minutes")


def sky(spot: tuple, place: tuple, moment: float) -> dict:
    """Where the target stands now, and its next time in a dark sky within a day."""
    up_now, around = height(*spot, *place, moment)
    steps = [(at, height(*spot, *place, at)[0]) for at in (moment + 300 * n for n in range(289))]
    good = [up >= LOWEST and height(*sun(at), *place, at)[0] <= DARK for at, up in steps]
    start = good.index(True) if True in good else None
    window = steps[start:(good + [False]).index(False, start)] if start is not None else []
    best = max(window, key=lambda step: step[1], default=None)
    return {"altitude": round(up_now, 1), "azimuth": round(around, 1), "degrees_from_sun": round(apart(spot, sun(moment)), 1),
            "next_dark_and_up": best and {"from": _clock(window[0][0]), "to": _clock(window[-1][0]),
                                          "highest_at": _clock(best[0]), "highest_altitude": round(best[1], 1)}}

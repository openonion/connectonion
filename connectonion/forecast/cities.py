"""A city's coordinates from a list on this computer, so its name is sent to nobody.

cities.tsv.gz holds the 34,006 places with more than 15,000 people from GeoNames (geonames.org, CC BY 4.0, as
packaged by geonamescache 3.0.2), largest first, and the timezone cities GeoNames leaves out, from the tz
database's zone.tab (public domain). Columns: name, country, latitude, longitude,
timezone, other names. The other names
are the Chinese and Japanese ones, and every Latin one for cities over a million people.
"""

import gzip
import math
import re
import unicodedata
from pathlib import Path

from .fetch import PlaceNotFound


def _fold(name: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKD', name).casefold() if not unicodedata.combining(c))


def _rows():
    with gzip.open(Path(__file__).with_name('cities.tsv.gz'), 'rt', encoding='utf-8') as rows:
        for row in rows:
            name, country, latitude, longitude, zone, others = row.rstrip('\n').split('\t')
            yield ({'name': name, 'latitude': float(latitude), 'longitude': float(longitude), 'country_code': country},
                   zone, others.split('|') if others else [])


def zone_at(place: dict) -> str:
    """The timezone of the listed city closest to a place, so a forecast in UTC can be read in local days."""
    east = math.cos(math.radians(place['latitude']))  # a degree of longitude shrinks towards the poles

    def away(row):
        city = row[0]
        degrees = abs(city['longitude'] - place['longitude'])
        return (city['latitude'] - place['latitude']) ** 2 + (min(degrees, 360 - degrees) * east) ** 2
    return min(_rows(), key=away)[1]


def namesakes(place: dict) -> list[dict]:
    """Other cities of exactly this name, largest first."""
    return [city for city, _, _ in _rows() if _fold(city['name']) == _fold(place['name']) and city != place]


def similar(name: str) -> list[str]:
    """Up to five names spelled like one the list lacks."""
    import difflib
    names = {}
    for city, _, others in _rows():
        for one in (city['name'], *others):
            names.setdefault(_fold(one), city['name'])
    return list(dict.fromkeys(names[close] for close in difflib.get_close_matches(_fold(name.strip()), names, 5, .75)))


def find(name: str) -> dict:
    """The largest city called `name`, or 'latitude,longitude' for a place the list lacks."""
    pair = re.fullmatch(r'\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*', name)
    if pair and abs(float(pair[1])) <= 90 and abs(float(pair[2])) <= 180:
        latitude, longitude = (round(float(part), 2) for part in pair.groups())
        # The label is printed in text and JSON. Keep the same precision as the request.
        label = f"{latitude},{longitude}" if re.search(r"\.\d{3}", name) else name.strip()
        return {'name': label, 'latitude': latitude, 'longitude': longitude, 'country_code': ''}
    wanted, second = _fold(name.strip()), None
    for found, _, others in _rows():
        if _fold(found['name']) == wanted:
            return found
        if second is None and wanted in map(_fold, others):
            second = found
    if second is None:
        raise PlaceNotFound(name)
    return second

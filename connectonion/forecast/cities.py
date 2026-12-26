"""A city's coordinates from a list on this computer, so its name is sent to nobody.

cities.tsv.gz holds the 34,006 places with more than 15,000 people from GeoNames (geonames.org, CC BY 4.0, as
packaged by geonamescache 3.0.2), largest first, and the timezone cities GeoNames leaves out, from the tz
database's zone.tab (public domain). Columns: name, country, latitude, longitude, other names, timezone. The other
names are the Chinese and Japanese ones, and every Latin one for cities over a million people.
"""

import gzip
import math
import re
import unicodedata
from pathlib import Path

from .fetch import PlaceNotFound


def _fold(name: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKD', name).casefold() if not unicodedata.combining(c))


def _cities():
    """Every city in the list, and its other names."""
    with gzip.open(Path(__file__).with_name('cities.tsv.gz'), 'rt', encoding='utf-8') as rows:
        for row in rows:
            city, country, latitude, longitude, others, zone = row.rstrip('\n').split('\t')
            yield {'name': city, 'latitude': float(latitude), 'longitude': float(longitude), 'country_code': country,
                   'timezone': zone}, others


def nearest(latitude: float, longitude: float) -> dict:
    """The city closest to a point; flat-earth distances are enough to rank neighbours."""
    def away(city):
        east = abs(city['longitude'] - longitude)
        return math.hypot(city['latitude'] - latitude, min(east, 360 - east) * math.cos(math.radians(latitude)))
    return min((city for city, _ in _cities()), key=away)


def find(name: str) -> dict:
    """The largest city called `name`, or 'latitude,longitude' for a place the list lacks."""
    pair = re.fullmatch(r'\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*', name)
    if pair and abs(float(pair[1])) <= 90 and abs(float(pair[2])) <= 180:
        latitude, longitude = round(float(pair[1]), 2), round(float(pair[2]), 2)
        return {'name': name.strip(), 'latitude': latitude, 'longitude': longitude, 'country_code': '',
                'timezone': nearest(latitude, longitude)['timezone']}
    wanted, second = _fold(name.strip()), None
    for city, others in _cities():
        if _fold(city['name']) == wanted:
            return city
        if second is None and others and wanted in map(_fold, others.split('|')):
            second = city
    if second is None:
        raise PlaceNotFound(name)
    return second

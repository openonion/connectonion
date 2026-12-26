"""A city's coordinates from a list on this computer, so its name is sent to nobody.

cities.tsv.gz holds the 34,006 places with more than 15,000 people from GeoNames (geonames.org, CC BY 4.0, as
packaged by geonamescache 3.0.2), largest first, and the timezone cities GeoNames leaves out, from the tz
database's zone.tab (public domain). Columns: name, country, latitude, longitude, other names. The other names
are the Chinese and Japanese ones, and every Latin one for cities over a million people.
"""

import gzip
import re
import unicodedata
from pathlib import Path

from .fetch import PlaceNotFound


def _fold(name: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKD', name).casefold() if not unicodedata.combining(c))


def find(name: str) -> dict:
    """The largest city called `name`, or 'latitude,longitude' for a place the list lacks."""
    pair = re.fullmatch(r'\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*', name)
    if pair and abs(float(pair[1])) <= 90 and abs(float(pair[2])) <= 180:
        return {'name': name.strip(), 'latitude': round(float(pair[1]), 2), 'longitude': round(float(pair[2]), 2),
                'country_code': ''}
    wanted, second = _fold(name.strip()), None
    with gzip.open(Path(__file__).with_name('cities.tsv.gz'), 'rt', encoding='utf-8') as rows:
        for row in rows:
            city, country, latitude, longitude, others = row.rstrip('\n').split('\t')
            found = {'name': city, 'latitude': float(latitude), 'longitude': float(longitude), 'country_code': country}
            if _fold(city) == wanted:
                return found
            if second is None and others and wanted in map(_fold, others.split('|')):
                second = found
    if second is None:
        raise PlaceNotFound(name)
    return second

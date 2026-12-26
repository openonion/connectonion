"""MET Norway (the Norwegian Meteorological Institute): no key, no account, any use with credit, any place on earth.

It gives hours, in UTC, for about nine days; the days here are the place's own. Two differences from Open-Meteo
that a reader sees: a chance of rain exists only for the Nordic countries, so elsewhere a day carries the amount
(`rain_mm`) and no `rain`; and it starts at the present hour, so today's figures cover what is left of today.
Its terms (api.met.no/doc/TermsOfService, read 2026-12-25) ask a program to name itself, to send at most four
decimals, and not to repeat a request before the answer's Expires time.
"""

from collections import defaultdict
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from . import fetch
from .cities import find

NAME = 'MET Norway'
TERMS = 'free for any use, commercial too, with credit to MET Norway (CC BY 4.0, api.met.no/doc/TermsOfService)'
FORECAST = 'https://api.met.no/weatherapi/locationforecast/2.0/complete'
# Its symbol codes (github.com/metno/weathericons, weather/legend.csv) by the first of these they contain, the most
# severe first, into the eight conditions the page has a word and a picture for. Sleet is drawn as snow.
SYMBOLS = (('thunder', 'storm'), ('snow', 'snow'), ('sleet', 'snow'), ('showers', 'showers'), ('rain', 'rain'),
           ('fog', 'fog'), ('partlycloudy', 'partly cloudy'), ('cloudy', 'cloudy'), ('fair', 'clear'), ('clearsky', 'clear'))
SEVERITY = ('clear', 'partly cloudy', 'cloudy', 'fog', 'showers', 'rain', 'snow', 'storm')

locate = find


def condition(symbol: str) -> str:
    return next((word for part, word in SYMBOLS if part in symbol), 'cloudy')


def _add(day: dict, step: dict, hours: int) -> None:
    """One step of the forecast into its day: an hour, or six where the hours have run out."""
    period = step[f'next_{hours}_hours']
    details = period.get('details', {})
    day['temperatures'] += [details[name] for name in ('air_temperature_max', 'air_temperature_min') if name in details]
    symbol = period.get('summary', {}).get('symbol_code')
    if symbol:
        day['conditions'].append(condition(symbol))
    day['mm'] += details.get('precipitation_amount', 0)
    chance = step.get('next_6_hours', {}).get('details', {}).get('probability_of_precipitation')
    if chance is not None:
        day['chances'].append(chance)


def _by_day(series: list, zone: ZoneInfo) -> dict:
    days = defaultdict(lambda: {'temperatures': [], 'conditions': [], 'mm': 0, 'chances': []})
    for entry in series:
        step, at = entry['data'], datetime.fromisoformat(entry['time'].replace('Z', '+00:00')).astimezone(zone)
        days[at.date()]['temperatures'].append(step['instant']['details']['air_temperature'])
        hours = 1 if 'next_1_hours' in step else 6 if 'next_6_hours' in step else 0
        if hours:  # six hours belong to the day their middle falls in
            _add(days[(at + timedelta(hours=hours / 2)).date()], step, hours)
    return days


def forecast(place: dict, zone: str, unit: str, days: int) -> tuple[list[dict], str]:
    """Each day's condition word, high, low, millimetres and any chance of rain; and when it may be asked again."""
    rows, _, expires = outlook(place, zone, unit, days, 0)
    return rows, expires


def _by_hour(series: list, zone: ZoneInfo, degrees) -> list[dict]:
    return [{'time': datetime.fromisoformat(entry['time'].replace('Z', '+00:00')).astimezone(zone).isoformat(timespec='minutes'),
             'condition': condition(entry['data']['next_1_hours']['summary']['symbol_code']),
             'temperature': degrees(entry['data']['instant']['details']['air_temperature']),
             'rain': None, 'rain_mm': round(entry['data']['next_1_hours']['details'].get('precipitation_amount', 0), 1),
             'wind_kmh': round(entry['data']['instant']['details'].get('wind_speed', 0) * 3.6)}
            for entry in series if 'next_1_hours' in entry['data']]


def outlook(place: dict, zone: str, unit: str, days: int, hours: int) -> tuple[list[dict], list[dict], str]:
    """The days, the hours from the present one on, and when it may be asked again."""
    answer = fetch.get_json(FORECAST, {'lat': place['latitude'], 'lon': place['longitude']})
    degrees = (lambda c: round(c * 9 / 5 + 32)) if unit == 'F' else round
    rows = [{'date': day.isoformat(), 'condition': max(seen['conditions'], key=SEVERITY.index),
             'high': degrees(max(seen['temperatures'])), 'low': degrees(min(seen['temperatures'])),
             'rain': round(max(seen['chances'])) if seen['chances'] else None, 'rain_mm': round(seen['mm'], 1)}
            for day, seen in sorted(_by_day(answer['properties']['timeseries'], ZoneInfo(zone or 'UTC')).items())
            if seen['conditions']]
    expires = answer.get('expires')
    by_hour = _by_hour(answer['properties']['timeseries'], ZoneInfo(zone or 'UTC'), degrees) if hours else []
    return rows[:days], by_hour[:hours], parsedate_to_datetime(expires).isoformat() if expires else ''

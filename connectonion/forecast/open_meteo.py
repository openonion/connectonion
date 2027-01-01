"""Open-Meteo: no key, no account; a chance of rain everywhere. The city's name goes to its geocoding."""

from . import fetch
from .fetch import PlaceNotFound

NAME = 'Open-Meteo'
TERMS = 'the free service is for non-commercial use, under 10,000 calls a day (open-meteo.com/en/terms); data CC BY 4.0'
PLACES = 'https://geocoding-api.open-meteo.com/v1/search'
FORECAST = 'https://api.open-meteo.com/v1/forecast'
DAILY = 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max'
HOURLY = 'weather_code,temperature_2m,precipitation_probability,precipitation,wind_speed_10m'
# WMO weather interpretation codes (WW) as Open-Meteo lists them (open-meteo.com/en/docs, read 2026-11-17),
# folded into the eight conditions the page has a word and a picture for. Drizzle and freezing rain are rain.
CONDITIONS = {'clear': (0, 1), 'partly cloudy': (2,), 'cloudy': (3,), 'fog': (45, 48),
              'rain': (51, 53, 55, 56, 57, 61, 63, 65, 66, 67), 'showers': (80, 81, 82),
              'snow': (71, 73, 75, 77, 85, 86), 'storm': (95, 96, 97, 99)}


def condition(code) -> str:
    return next((word for word, codes in CONDITIONS.items() if code in codes), 'cloudy')


def locate(name: str) -> dict:
    found = fetch.get_json(PLACES, {'name': name, 'count': 1, 'language': 'en', 'format': 'json'}).get('results') or []
    if not found:
        raise PlaceNotFound(name)
    return {'name': found[0]['name'], 'latitude': round(found[0]['latitude'], 2),
            'longitude': round(found[0]['longitude'], 2), 'country_code': found[0].get('country_code', '')}


def forecast(place: dict, zone: str, unit: str, days: int) -> tuple[list[dict], str]:
    """Each day's condition word, high, low and chance of rain; and '', since it sets no time to wait."""
    rows, _, expires = outlook(place, zone, unit, days, 0)
    return rows, expires


def outlook(place: dict, zone: str, unit: str, days: int, hours: int) -> tuple[list[dict], list[dict], str]:
    """The days, the hours from the present one on, and ''."""
    answer = fetch.get_json(FORECAST, {
        'latitude': place['latitude'], 'longitude': place['longitude'], 'daily': DAILY, 'timezone': zone or 'auto',
        'forecast_days': days, 'temperature_unit': 'fahrenheit' if unit == 'F' else 'celsius',
        **({'hourly': HOURLY, 'forecast_hours': hours} if hours else {})})
    daily, hourly = answer['daily'], answer.get('hourly') or {}
    rows = zip(daily['time'], daily['weather_code'], daily['temperature_2m_max'], daily['temperature_2m_min'],
               daily['precipitation_probability_max'])
    return [{'date': day, 'condition': condition(code), 'high': round(high), 'low': round(low), 'rain': rain}
            for day, code, high, low, rain in rows if high is not None and low is not None], [
                {'time': time, 'condition': condition(code), 'temperature': round(degrees), 'rain': rain, 'rain_mm': mm,
                 'wind_kmh': round(wind)}
                for time, code, degrees, rain, mm, wind in zip(*(hourly.get(name, []) for name in ('time', *HOURLY.split(','))))], ''

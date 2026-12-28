"""Open-Meteo: no key, no account; a chance of rain everywhere. The city's name goes to its geocoding."""

from . import fetch
from .fetch import PlaceNotFound

NAME = 'Open-Meteo'
TERMS = 'the free service is for non-commercial use, under 10,000 calls a day (open-meteo.com/en/terms); data CC BY 4.0'
PLACES = 'https://geocoding-api.open-meteo.com/v1/search'
FORECAST = 'https://api.open-meteo.com/v1/forecast'
DAILY = 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max'
MARINE = 'https://marine-api.open-meteo.com/v1/marine'
WAVES = 'wave_height,wave_period,wave_direction,swell_wave_height,swell_wave_period,swell_wave_direction'
SNOW = 'snowfall,snow_depth'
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


def _hours(url: str, names: str, place: dict, zone: str, days: int) -> tuple[dict, list[dict]]:
    """The whole answer, and its hours as rows. They begin yesterday, for what fell in the night before today."""
    answer = fetch.get_json(url, {'latitude': place['latitude'], 'longitude': place['longitude'], 'hourly': names,
                                  'timezone': zone, 'past_days': 1, 'forecast_days': days})
    columns = ['time', *names.split(',')]
    return answer, [dict(zip(columns, row)) for row in zip(*(answer['hourly'][name] for name in columns))]


def waves(place: dict, zone: str, days: int) -> dict:
    """The sea point the model used, and its waves every hour. Directions are where the waves come from."""
    answer, rows = _hours(MARINE, WAVES, place, zone, days)
    return {'at': {'latitude': round(answer['latitude'], 2), 'longitude': round(answer['longitude'], 2)}, 'hours': [
        {'time': row['time'], 'height_m': row['wave_height'], 'period_s': row['wave_period'],
         'from_degrees': row['wave_direction'], 'swell_m': row['swell_wave_height'],
         'swell_period_s': row['swell_wave_period'], 'swell_from_degrees': row['swell_wave_direction']}
        for row in rows if row['wave_height'] is not None]}


def snow(place: dict, zone: str, days: int) -> dict:
    """The height above the sea the forecast is for, and for every hour the snow of the 24 hours before it."""
    answer, rows = _hours(FORECAST, SNOW, place, zone, days)
    fallen = [row['snowfall'] for row in rows]
    return {'at': {'elevation_m': round(answer['elevation'])}, 'hours': [
        {'time': row['time'], 'new_cm': round(sum(fallen[n - 23:n + 1]), 1),
         'depth_cm': None if row['snow_depth'] is None else round(row['snow_depth'] * 100)}
        for n, row in enumerate(rows) if n >= 23 and None not in fallen[n - 23:n + 1]]}

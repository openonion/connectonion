"""The forecast for the days on the owner's calendar, saved by the night for Agenda.

Owner, 2026-11-17: «Why isn't the weather for these days shown on the calendar?»
The step of the night that saves `.state/calendar.json` asks the weather
provider for the next week's forecast and saves it to `.state/weather.json`;
the reader shows that file and never calls anyone. A read that fails keeps the
forecast saved before, with when and why, and never stops the night
(calendar.py's shape): a provider's failure is one word, a fault in REM carries
its exception's name here and its traceback to `co rem logs`.

The provider is `weather.provider` (connectonion/forecast): MET Norway unless
the owner picks another. Owner, 2026-12-25: we provide the tool, and the user
judges a provider's terms.

What leaves this computer, once a night: the city's coordinates, rounded to two
decimals. With Open-Meteo, also the city's name, the first time. Never an
address, a calendar entry or anything from the notebook. The city is
`weather.place` (`co rem config set weather.place Sydney`), else the city of
the notebook's timezone; `weather.place off` asks nobody.
"""

import traceback
from datetime import datetime

from ..forecast import DAYS, DEFAULT, PROVIDERS, PlaceNotFound
from .files import read_json, state_path, write_json

# Units follow the place: the countries that read a forecast in Fahrenheit; everywhere else Celsius.
FAHRENHEIT = {'US', 'BS', 'BZ', 'KY', 'LR', 'PW', 'FM', 'MH'}


def place_name(config: dict) -> str:
    """The city to ask about: weather.place, else the notebook timezone's city; '' when off or unknown."""
    asked = str(config.get('weather', {}).get('place', '')).strip()
    if asked.casefold() == 'off':
        return ''
    zone = config.get('schedule', {}).get('timezone', '')
    return asked or (zone.rsplit('/', 1)[-1].replace('_', ' ') if '/' in zone else '')


def _provider(config: dict):
    return PROVIDERS[config.get('weather', {}).get('provider', DEFAULT)]


def _too_soon(state: dict, moment) -> bool:
    """The provider asked not to be asked again yet, and its last answer is here."""
    expires = state.get('expires')
    return bool(expires and state['days'] and moment < datetime.fromisoformat(expires))


def save(root, moment, config: dict) -> dict:
    """Read the week's forecast into .state/weather.json; `night` calls this."""
    from .calendar import BUG, _reason
    path, stamp, name = state_path(root, 'weather.json'), moment.isoformat(timespec='seconds'), place_name(config)
    if not name:
        write_json(path, {'saved_at': stamp, 'off': True, 'days': []})
        return {'days': 0, 'off': True}
    provider, saved = _provider(config), read_json(path, {})
    # Another city's forecast is not this one's, and another provider's is not shown under this one's name;
    # a city already found stays found, whoever found it.
    known = saved['place'] if saved.get('place', {}).get('asked') == name else {'asked': name, 'name': name}
    kept = saved if known is saved.get('place') and saved.get('source') == provider.NAME else {}
    state = {'saved_at': stamp, 'source': provider.NAME, 'place': known,
             'unit': kept.get('unit', 'C'), 'read_at': kept.get('read_at', ''), 'days': kept.get('days', []),
             'expires': kept.get('expires', ''), 'error': None}
    fault = {}
    try:
        if not _too_soon(state, moment):
            place = known if 'latitude' in known else {'asked': name, **provider.locate(name)}
            unit = 'F' if place['country_code'] in FAHRENHEIT else 'C'
            days, expires = provider.forecast(place, config.get('schedule', {}).get('timezone', ''), unit, DAYS)
            state.update(place=place, unit=unit, days=days, expires=expires, read_at=stamp)
    except Exception as error:  # noqa: BLE001 - no forecast may stop the night; a fault in REM is named, not hidden
        reason = 'not_found' if isinstance(error, PlaceNotFound) else _reason(error)
        state['error'] = {'reason': reason or BUG, 'at': stamp, **({} if reason else {'error': type(error).__name__})}
        fault = {} if reason else {'traceback': traceback.format_exc()}
    write_json(path, state)
    return {'days': len(state['days']), 'error': state['error'], **fault}


def night(root, moment) -> dict:
    """The night's weather step. A fault in REM is a failed run with its traceback in `co rem logs`, out of the
    round's result; nothing here stops the rest of the night."""
    from .config import read_config
    from .daily import _reserve
    try:
        result = save(root, moment, read_config(root))
    except Exception as error:  # noqa: BLE001 - same background isolation as the calendar snapshot
        result = {'days': 0, 'error': {'reason': 'bug', 'at': moment.isoformat(), 'error': type(error).__name__},
                  'traceback': traceback.format_exc()}
    if 'traceback' in result:
        record, path = _reserve(root, 'weather', 0, {})
        record.update(outcome='failed', error='weather: ' + result.pop('traceback'), finished_at=moment.isoformat())
        write_json(path, record)
    return result


def read(root) -> dict | None:
    """What Agenda shows; None when no night has saved a forecast or weather is off."""
    from .fetch_stalls import PHRASES
    saved = read_json(state_path(root, 'weather.json'), None)
    if saved is None or saved.get('off'):
        return None
    error = saved.get('error')
    return {'place': saved['place'].get('name', ''), 'source': saved['source'], 'unit': saved['unit'],
            'read_at': saved.get('read_at', ''), 'days': saved.get('days', []),
            'error': error and {'at': error['at'], 'reason': PHRASES.get(error['reason'], 'a fault in REM'),
                                'error': error.get('error', '')}}

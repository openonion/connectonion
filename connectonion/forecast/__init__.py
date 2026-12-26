"""Weather forecasts, one module per provider, chosen by the user (`co rem config set weather.provider NAME`).

A provider is a module with NAME (shown as the source), TERMS (one line for the person choosing), `locate(name)`
and `forecast(place, zone, unit)`. co says what a provider's terms are; whether a use fits them is the user's
decision. To add one, write its module and list it in PROVIDERS.
"""

from . import met_norway, open_meteo
from .fetch import PlaceNotFound

DEFAULT = 'met-norway'
PROVIDERS = {'met-norway': met_norway, 'open-meteo': open_meteo}
DAYS = 7  # a forecast past a week says little

__all__ = ['DAYS', 'DEFAULT', 'PROVIDERS', 'PlaceNotFound']

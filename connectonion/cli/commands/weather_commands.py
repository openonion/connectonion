"""co weather: the forecast for any place, with no key (#4306).

LLM-Note:
  Dependencies: imports from [forecast/, environment.py, experiments/api.py] | imported by [cli/main.py] | tested by [tests/unit/test_weather_commands.py]
  Data flow: place name → forecast/cities.py on this computer → coordinates → the chosen provider → lines, or JSON with --json
  State/Effects: read-only | keeps each answer in ~/.co/weather-cache.json until the provider allows another request
  Errors: an unknown place or provider names the choices and raises ExperimentError, exit 1
"""

import json
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ...environment import global_config_dir, load_environment, setting
from ...forecast import DAYS, DEFAULT, FAHRENHEIT, HOURS, PROVIDERS, PlaceNotFound, cities
from .experiments.api import ExperimentError, emit

CACHE_FILE = "weather-cache.json"
REPEAT_AFTER = timedelta(minutes=10)  # for a provider that sets no time of its own


def _provider(name: str | None) -> str:
    load_environment()
    chosen = name or setting("CO_WEATHER_PROVIDER") or DEFAULT
    if chosen not in PROVIDERS:
        raise ExperimentError(f"No weather provider is called {chosen}. Choose one: {', '.join(PROVIDERS)}")
    return chosen


def _place(name: str) -> dict:
    try:
        return cities.find(name)
    except PlaceNotFound:
        close = cities.similar(name)
        meant = f" Did you mean {', '.join(close)}?" if close else ""
        raise ExperimentError(f"{name} is not on co's list of cities with more than 15,000 people.{meant} "
                              "Or give coordinates, such as co weather 31.2,121.4") from None


def _outlook(provider: str, place: dict, zone: str, unit: str, now: datetime) -> dict:
    """A week and a day of hours, asked for once and then read from the cache until it runs out."""
    path = global_config_dir() / CACHE_FILE
    key = f"{provider} {place['latitude']},{place['longitude']} {unit}"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    fresh = {name: one for name, one in saved.items() if datetime.fromisoformat(one["until"]) > now}
    if key not in fresh:
        days, hours, expires = PROVIDERS[provider].outlook(place, zone, unit, DAYS, HOURS)
        fresh[key] = {"until": expires or (now + REPEAT_AFTER).isoformat(), "days": days, "hours": hours}
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_suffix(f".{os.getpid()}.tmp")  # two commands at once must not leave half a file
        half.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
        os.replace(half, path)
    return fresh[key]


def _rain(row: dict) -> str:
    chance = "" if row["rain"] is None else f", {row['rain']}% chance of rain"
    return chance + (f", {row['rain_mm']} mm" if row.get("rain_mm") else "")


def _day_line(row: dict, today) -> str:
    day = datetime.fromisoformat(row["date"]).date()  # by date: just before midnight a forecast can begin with tomorrow
    name = {0: "today", 1: "tomorrow"}.get((day - today).days, f"{day:%a %d %b}")
    return f"{name:<10} {row['low']}° to {row['high']}°, {row['condition']}{_rain(row)}"


def _hour_line(label: str, row: dict) -> str:
    return f"{label:<10} {row['temperature']}°, {row['condition']}{_rain(row)}, wind {row['wind_kmh']} km/h"


def handle_weather(name: str, days: int, hourly: bool, provider: str | None, unit: str | None, as_json: bool) -> None:
    provider, place, now = _provider(provider), _place(name), datetime.now(timezone.utc)
    zone = cities.zone_at(place)
    unit = unit or ("F" if place["country_code"] in FAHRENHEIT else "C")
    outlook = _outlook(provider, place, zone, unit, now)
    today, this_hour = now.astimezone(ZoneInfo(zone)), now.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%dT%H:00")
    # An answer kept past midnight or past the hour starts with rows that are over.
    rows = [row for row in outlook["days"] if row["date"] >= today.date().isoformat()][:days]
    hours = [row for row in outlook["hours"] if row["time"][:16] >= this_hour]
    others = cities.namesakes(place)
    source = PROVIDERS[provider]
    if as_json:
        emit({"place": place, "timezone": zone, "unit": unit, "now": hours[0] if hours else None, "days": rows,
              **({"hours": hours} if hourly else {}), "same_name": others, "source": source.NAME, "terms": source.TERMS})
        return
    where = f"{place['name']}, {place['country_code']}" if place["country_code"] else place["name"]
    print(f"{where}, {today:%a %d %b %H:%M} ({zone}), °{unit}")
    if hourly:
        print("\n".join(_hour_line(f"{datetime.fromisoformat(row['time']):%a %H:%M}", row) for row in hours))
    else:
        print("\n".join(([_hour_line("now", hours[0])] if hours else []) + [_day_line(row, today.date()) for row in rows]))
    if others:
        listed = "; ".join(f"{one['country_code']} {round(one['latitude'], 2)},{round(one['longitude'], 2)}" for one in others[:5])
        print(f"Also called {place['name']}: {listed}. Give the coordinates to choose one.")
    print(f"Data from {source.NAME}. Not a storm warning service.")

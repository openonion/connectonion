"""co weather: the forecast for any place, with no key (#4306), and its waves or fresh snow (#4372).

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
from ...forecast import DAYS, DEFAULT, FAHRENHEIT, HOURS, PROVIDERS, PlaceNotFound, cities, open_meteo
from .experiments.api import ExperimentError, emit
from .experiments.planes import _wind
from .experiments.transit import metres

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


def _kept(key: str, now: datetime, ask) -> dict:
    """What ask() answers, asked for once and then read from the cache until it runs out."""
    path = global_config_dir() / CACHE_FILE
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    fresh = {name: one for name, one in saved.items() if datetime.fromisoformat(one["until"]) > now}
    if key not in fresh:
        answer = ask()
        fresh[key] = {**answer, "until": answer.get("until") or (now + REPEAT_AFTER).isoformat()}
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_suffix(f".{os.getpid()}.tmp")  # two commands at once must not leave half a file
        half.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
        os.replace(half, path)
    return fresh[key]


def _outlook(provider: str, place: dict, zone: str, unit: str, now: datetime) -> dict:
    """A week and a day of hours."""
    def ask() -> dict:
        days, hours, expires = PROVIDERS[provider].outlook(place, zone, unit, DAYS, HOURS)
        return {"until": expires, "days": days, "hours": hours}
    return _kept(f"{provider} {place['latitude']},{place['longitude']} {unit}", now, ask)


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


def _wave_line(row: dict) -> str:
    swell = "" if row["swell_m"] is None else (
        f"; swell {row['swell_m']:.1f} m, {row['swell_period_s']:.0f} s, from {_wind(row['swell_from_degrees'])}")
    return f"{row['height_m']:.1f} m, {row['period_s']:.0f} s, from {_wind(row['from_degrees'])}{swell}"


def _snow_line(row: dict) -> str:
    depth = "" if row["depth_cm"] is None else f", {row['depth_cm']} cm on the ground"
    return f"{row['new_cm']:g} cm new in 24 hours{depth}"


# How to print an hour, which number --at-least and --at-most look at, and what the numbers are not.
MORNING = {
    "waves": (_wave_line, "height_m", "A model of the open sea on a grid of about 8 km: reefs, sandbars and shelter "
              "change the waves at the beach. It does not say whether the sea is safe."),
    "snow": (_snow_line, "new_cm", "A model's forecast. It does not say which runs or roads are open, or whether a "
             "slope is safe."),
}


def _morning_hours(kind: str, provider: str, place: dict, zone: str, now: datetime) -> dict:
    ask = getattr(PROVIDERS[provider], kind, None)
    if ask is None:
        raise ExperimentError(f"{PROVIDERS[provider].NAME} has no {kind}. Next: add --provider open-meteo, whose terms "
                              f"are: {open_meteo.TERMS}")
    nothing = ExperimentError(f"No {kind} forecast for {place['name']}. Next: give coordinates "
                              f"{'on the coast' if kind == 'waves' else 'of the place'}, such as co weather "
                              f"{'-33.89,151.28 --waves' if kind == 'waves' else '-36.50,148.30 --snow'}")
    try:
        found = _kept(f"{provider} {place['latitude']},{place['longitude']} {kind}", now, lambda: ask(place, zone, DAYS + 1))
    except OSError as error:
        if getattr(error, "status", None) != 400:  # what Open-Meteo answers where it has no data
            raise
        raise nothing from None
    if not found["hours"]:
        raise nothing
    return found


def handle_morning(kind: str, name: str, days: int, provider: str | None, least: float | None, most: float | None,
                   as_json: bool) -> None:
    """Waves or snow at six on each morning still to come."""
    load_environment()
    provider = _provider(provider or setting("CO_WEATHER_PROVIDER") or "open-meteo")
    place, now = _place(name), datetime.now(timezone.utc)
    zone = cities.zone_at(place)
    here = now.astimezone(ZoneInfo(zone))
    found = _morning_hours(kind, provider, place, zone, now)
    line, number, note = MORNING[kind]
    rows = [row for row in found["hours"] if row["time"].endswith("T06:00") and row["time"] >= f"{here:%Y-%m-%dT%H:%M}"]
    rows = [row for row in rows[:days] if (least is None or row[number] >= least) and (most is None or row[number] <= most)]
    source = PROVIDERS[provider]
    if as_json:
        emit({"place": place, "timezone": zone, "at": found["at"], "mornings": rows, "source": source.NAME,
              "terms": source.TERMS, "note": note})
        return
    if not rows:  # an ordinary day: a schedule that prints this command stays silent
        return
    at = found["at"]
    where = f"forecast for {at['elevation_m']} m above sea level" if kind == "snow" else (
        f"sea at {at['latitude']},{at['longitude']}, "
        f"{metres(place['latitude'], place['longitude'], at['latitude'], at['longitude']) / 1000:.0f} km away")
    print(f"{place['name']} at 06:00 ({zone}), {where}")
    for row in rows:
        print(f"{datetime.fromisoformat(row['time']):%a %d %b}  {line(row)}")
    print(f"{note} Data from {source.NAME}: {source.TERMS}.")

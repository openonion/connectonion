"""Commuter car parks for co maps (#4374): how many spaces are free, from Transport for NSW's Car Park API.

Gates count cars in and out, so a free space is spots minus cars. A gate that lost power keeps its last count, and the
API goes on sending it: the time of the count, MessageDate, is Sydney time without saying so.
"""

from datetime import date, datetime, timedelta
from typing import Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, key, request
from .transit import CREDIT, SYDNEY, metres, minutes, now

API = "https://api.transport.nsw.gov.au/v1/carpark"
OLD_MINUTES = 60  # most counters report every 10 minutes even when no car moves
ALMOST = 0.1      # Transport for NSW shows "almost full" below a tenth

parking_app = typer.Typer(
    cls=_OneSuggestion, no_args_is_help=True,
    help="Free spaces at commuter (Park&Ride) car parks in New South Wales, each with the time of the count. Read-only. Needs "
         "TFNSW_API_KEY, free from opendata.transport.nsw.gov.au: the key's application must include Car Park API. Shopping "
         "centres, private car parks and other places are not in it.",
    epilog='Example: co maps parking show "Tallawong"')


def _ask(path: str = "", **params) -> list:
    try:
        return request(API + path, headers={"Authorization": f"apikey {key('TFNSW_API_KEY')}"}, params=params, timeout=60)
    except ExperimentError as error:
        if error.status not in (401, 403):
            raise
        raise ExperimentError(f"Transport for NSW refused the request (HTTP {error.status}). Either TFNSW_API_KEY is wrong, or "
                              "the key's application does not include Car Park API. Next: check the application at "
                              "opendata.transport.nsw.gov.au", status=error.status) from None


def _counted(record: dict) -> tuple:
    """(when, spots, free or None without a count) of one record. The API writes its numbers as text."""
    when = datetime.fromisoformat(record["MessageDate"]).replace(tzinfo=SYDNEY)
    spots, cars = int(record["spots"]), record["occupancy"].get("total")
    return when, spots, None if cars is None else max(0, spots - int(cars))


def _free_now(spots: int, free: Optional[int], age: int) -> str:
    if free is None:
        return "not known: this car park sent no count"
    if age > OLD_MINUTES:
        old = f"{age} minutes" if age < 120 else f"{age // 60} hours"
        return f"not known: the last count is {old} old ({free} of {spots} free then)"
    return "full" if free < 1 else f"about {free} of {spots}" + (", almost full" if free < spots * ALMOST else "")


def _car_parks() -> list:
    found = []
    for record in _ask("/full-list"):
        when, spots, free = _counted(record)
        age, place = max(0, minutes(now() - when)), record["location"]
        found.append({"id": record["facility_id"], "name": record["facility_name"].replace("Park&Ride", "").strip(" -–"),
                      "free_now": _free_now(spots, free, age), "spots": spots, "counted_minutes_ago": age,
                      "address": f"{place['address']}, {place['suburb']}", "lat": float(place["latitude"]),
                      "lon": float(place["longitude"])})
    return sorted(found, key=lambda one: one["name"])


def _named(words: str) -> list:
    """The car parks with this ID, or with these words in the name or address. A station can have several."""
    every = _car_parks()
    found = [one for one in every if one["id"] == words] or [
        one for one in every if words.casefold() in f"{one['name']} {one['address']}".casefold()]
    if not found:
        raise ExperimentError(f"No commuter car park called {words} is counted. Next: co maps parking list")
    return found


def _counts(identifier: str, first: date, last: date) -> list:
    """(when, spots, free) of every count on these Sydney days, oldest first. The API's day may be a UTC day, whose
    evening is the next Sydney morning, so the day before is read too and each record goes by its own time."""
    days = [first + timedelta(days=step) for step in range(-1, (last - first).days + 1)]
    rows = {_counted(record) for day in days for record in _ask("/history", facility=identifier, eventdate=day.isoformat())}
    return sorted(row for row in rows if row[2] is not None and first <= row[0].date() <= last)


def _trend(identifier: str) -> str:
    today = now().astimezone(SYDNEY).date()
    recent = [row for row in _counts(identifier, today, today) if now() - row[0] <= timedelta(minutes=30)]
    if len(recent) < 2:
        return "not known: fewer than two counts in the last 30 minutes"
    change = recent[-1][2] - recent[0][2]
    if not change:
        return "no change over the last 30 minutes"
    return f"{abs(change)} {'more' if change > 0 else 'fewer'} free than {minutes(recent[-1][0] - recent[0][0])} minutes earlier"


@parking_app.command("list", epilog="Example: co maps parking list")
def list_():
    """List every counted car park with its ID and the free spaces now. Read-only."""
    emit({"car_parks": _car_parks(), "credit": CREDIT["nsw"]})


@parking_app.command("show", epilog='Example: co maps parking show "Tallawong"  |  co maps parking show 33 --trend')
def show(
    name: str = typer.Argument(..., help="Words in the name or suburb, or an ID from the list. A station can have several"),
    trend: bool = typer.Option(False, "--trend", help="Also how it changed in the last 30 minutes. Slow: two more requests for each"),
):
    """Say how many spaces are free at a car park now, and how old the count is. A space can be gone when you arrive. Read-only."""
    found = _named(name)
    for one in found if trend else []:
        one["trend"] = _trend(one["id"])
    emit({"car_parks": found, "credit": CREDIT["nsw"]})


@parking_app.command("near", epilog='Example: co maps parking near --lat -33.71 --lon 150.95  |  co maps parking near "Kellyville"')
def near(
    place: Optional[str] = typer.Argument(None, help="A place name, looked up with co maps place; or give --lat and --lon"),
    lat: Optional[float] = typer.Option(None, min=-90, max=90, help="Latitude, such as -33.71"),
    lon: Optional[float] = typer.Option(None, min=-180, max=180, help="Longitude, such as 150.95"),
    limit: int = typer.Option(3, "--limit", "-n", min=1, max=50, help="How many car parks"),
):
    """List the counted car parks closest to a place, in a straight line, with free spaces now. Read-only."""
    from .planes import _where

    if (place is None) == (lat is None and lon is None) or (lat is None) != (lon is None):
        raise ExperimentError("Give a place name, or both --lat and --lon. Next: co maps parking near --help")
    lat, lon, found = _where(place, lat, lon)
    rows = [{"km": round(metres(lat, lon, one["lat"], one["lon"]) / 1000, 1), **one} for one in _car_parks()]
    emit({**({"near": found} if found else {}), "car_parks": sorted(rows, key=lambda one: one["km"])[:limit], "credit": CREDIT["nsw"]})


def _day(rows: list) -> dict:
    """When one day's counts first reached almost full and full. A count that never moved says nothing about that day."""
    head = {"date": rows[0][0].date().isoformat(), "weekday": rows[0][0].strftime("%a")}
    if len({row[2] for row in rows}) == 1:
        return {**head, "note": "the count never changed that day, so it was probably stuck"}
    first = {name: next((row[0].strftime("%H:%M") for row in rows if row[2] < max(1, row[1] * share)), None)
             for name, share in (("almost_full_at", ALMOST), ("full_at", 0))}
    return {**head, **first, "fewest_free": min(row[2] for row in rows)}


@parking_app.command("usual", epilog='Example: co maps parking usual "Cherrybrook" --days 14')
def usual(
    name: str = typer.Argument(..., help="Words that fit one car park only, or its ID"),
    days: int = typer.Option(7, min=1, max=28, help="How many past days to read. One request each, and each can take 15 seconds"),
):
    """Say when a car park filled up on each of the past days, in Sydney time. Read-only."""
    found = _named(name)
    if len(found) > 1:
        raise ExperimentError(f"{name} fits several: {', '.join(one['name'] + ' (' + one['id'] + ')' for one in found)}. "
                              "Next: co maps parking usual with one ID")
    yesterday = now().astimezone(SYDNEY).date() - timedelta(days=1)
    by_day = {}
    for row in _counts(found[0]["id"], yesterday - timedelta(days=days - 1), yesterday):
        by_day.setdefault(row[0].date(), []).append(row)
    if not by_day:
        raise ExperimentError(f"Transport for NSW has no counts of {found[0]['name']} for these days. Next: a larger --days")
    emit({"car_park": found[0]["name"], "days": [_day(rows) for rows in by_day.values()],
          "missing_days": days - len(by_day), "credit": CREDIT["nsw"]})

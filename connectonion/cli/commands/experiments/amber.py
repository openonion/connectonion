"""Amber Electric's live power price (#4328): now, the forecast, the cheapest hours before a deadline, and past use.

Every price in Amber's API is what the customer pays in cents per kWh, GST and network charges included, on the feed-in
channel too. So minus 10 there is good news: ten cents earned for each kWh sold. The answers here say so in words.
"""

import math
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import typer

from .api import ExperimentError, emit, group, key, request, segment
from .transit import moment, now, stamp

amber_app = group(
    "amber",
    "Amber Electric (Australia): the live power price, its forecast, the cheapest hours before a deadline, and your past use.",
    "save AMBER_API_TOKEN with co env set --secret; an Amber customer makes one at app.amber.com.au, with Developers Mode on, under Generate a new token",
    "cheapest --hours 3 --before 07:00", writes="Read-only.")

API = "https://api.amber.com.au/v1"
CHANNELS = {"general": "buy", "controlledLoad": "controlled_load", "feedIn": "sell"}
SITE = typer.Option(None, "--site", help="Site ID, only needed when your account has several; the error then lists them")


def _ask(path: str, **params) -> list:
    return request(f"{API}/{path}", token=key("AMBER_API_TOKEN"), params=params)


def _site(wanted: Optional[str]) -> tuple:
    """(id, time zone) of the customer's home. Networks in Queensland and South Australia keep another clock than Sydney."""
    active = [one for one in _ask("sites") if one["status"] == "active"]
    sites = [one for one in active if wanted in (None, one["id"])]
    if not active:
        raise ExperimentError("This Amber account has no active site, so it has no price. Next: look in Amber's app when yours starts")
    if len(sites) != 1:
        listed = ", ".join(f"{one['id']} ({one['network']})" for one in active)
        raise ExperimentError(f"Which site? Active in this account: {listed}. Next: repeat the command with --site and one of these IDs")
    network = sites[0]["network"].lower()
    city = "Brisbane" if "energex" in network or "ergon" in network else "Adelaide" if network.startswith("sa") else "Sydney"
    return segment(sites[0]["id"]), ZoneInfo(f"Australia/{city}")


def _says(channel: str, cents: float) -> str:
    size = f"{abs(cents):.1f} cents for each kWh"
    if channel == "feedIn":
        return f"you are paid {size} you sell" if cents < 0 else f"selling costs you {size}: use the power or stop exporting"
    return f"you pay {size} you use" if cents >= 0 else f"you are paid {size} you use"


def _expected(row: dict, which: str = "predicted") -> float:
    """Amber's own forecast where it gives one, which it recommends over the market operator's."""
    return row["advancedPrice"][which] if row["type"] == "ForecastInterval" and row.get("advancedPrice") else row["perKwh"]


def _span(row: dict) -> tuple:
    """Start and end. Amber's starts are one second late (02:00:01), so the start is worked out from the end."""
    end = moment(row["endTime"])
    return end - timedelta(minutes=row["duration"]), end


def _coming(site: str, hours: float) -> list:
    return _ask(f"sites/{site}/prices/current", next=int(hours * 2), resolution=30)


@amber_app.command("now", epilog="Example: co amber now")
def current(site: Optional[str] = SITE):
    """Say what power costs now, and what you are paid or charged for solar that you sell. Read-only."""
    identifier, zone = _site(site)
    rows = [row for row in _ask(f"sites/{identifier}/prices/current") if row["type"] == "CurrentInterval"]
    emit({CHANNELS[row["channelType"]]: {
        "price": _says(row["channelType"], row["perKwh"]), "level": row["descriptor"], "spike": row["spikeStatus"],
        "until": stamp(_span(row)[1].astimezone(zone)), "final": not row["estimate"]} for row in rows}
        | {"renewables_percent": rows[0]["renewables"] if rows else None})


@amber_app.command("forecast", epilog="Example: co amber forecast --hours 12")
def forecast(hours: int = typer.Option(12, min=1, max=48, help="How far ahead"), site: Optional[str] = SITE):
    """List the forecast price for each half hour ahead, in cents per kWh. sell is what you earn, and below 0 what selling costs. Read-only."""
    identifier, zone = _site(site)
    rows = {}
    for row in _coming(identifier, hours):
        start = stamp(_span(row)[0].astimezone(zone))
        cents = _expected(row) * (-1 if row["channelType"] == "feedIn" else 1)
        rows.setdefault(start, {"from": start})[CHANNELS[row["channelType"]]] = round(cents, 1)
    emit({"unit": "cents per kWh, all charges included", "half_hours": list(rows.values()),
          "note": "Forecasts change. Read co amber now before you act on one."})


def _deadline(text: str, zone) -> datetime:
    """07:00 is the next 07:00 where the meter is, wherever this computer is."""
    here = now().astimezone(zone)
    try:
        when = datetime.combine(here.date(), datetime.strptime(text, "%H:%M").time(), zone) if len(text) <= 5 else moment(text)
    except ValueError:
        raise ExperimentError(f"--before {text} is not a time. Next: write it like 07:00 or 2027-01-05T07:00") from None
    when = when if when.tzinfo else when.replace(tzinfo=zone)
    return when + timedelta(days=1) if len(text) <= 5 and when <= here else when


def _average(rows: list, start: datetime, end: datetime, which: str) -> float:
    """The mean price from start to end, each half hour for the part of it inside. A gap in the forecast is no free power."""
    parts = [((min(end, _span(row)[1]) - max(start, _span(row)[0])).total_seconds(), _expected(row, which)) for row in rows]
    parts, length = [(seconds, cents) for seconds, cents in parts if seconds > 0], (end - start).total_seconds()
    return sum(seconds * cents for seconds, cents in parts) / length if sum(seconds for seconds, _ in parts) >= length - 1 else math.inf


@amber_app.command("cheapest", epilog="Example: co amber cheapest --hours 3 --before 07:00  |  co amber cheapest --hours 2 --before 21:00 --sell")
def cheapest(
    hours: float = typer.Option(..., min=0.5, max=24, help="How long the device runs without a break, such as 3 or 1.5"),
    before: str = typer.Option(..., help="It must be done by then: 07:00 is the next 07:00 at your home, or 2027-01-05T07:00"),
    sell: bool = typer.Option(False, "--sell", help="Find the hours that pay most for solar or battery power that you sell"),
    site: Optional[str] = SITE,
):
    """Find the cheapest unbroken hours before a deadline, from now on, by the forecast. It switches nothing on. Read-only."""
    identifier, zone = _site(site)
    here, end, length = now(), _deadline(before, zone), timedelta(hours=hours)
    if not length <= end - here <= timedelta(hours=48):
        raise ExperimentError(f"--before {stamp(end)} is not between {hours:g} and 48 hours from now. Next: another --before or fewer --hours")
    channel = "feedIn" if sell else "general"
    rows = [row for row in _coming(identifier, (end - here) / timedelta(hours=1) + 1) if row["channelType"] == channel]
    known = max((_span(row)[1] for row in rows), default=here)
    starts = [here] + [_span(row)[0] for row in rows if _span(row)[0] > here]
    fitting = [start for start in starts if start + length <= min(end, known) and _average(rows, start, start + length, "predicted") < math.inf]
    if not fitting:
        raise ExperimentError("Amber has no forecast that covers this. Next: co amber forecast, then fewer --hours"
                              + (". An account without solar has no selling price" if sell else ""))
    best = min(fitting, key=lambda start: _average(rows, start, start + length, "predicted"))
    likely, low, high = (_average(rows, best, best + length, which) for which in ("predicted", "low", "high"))
    emit({"start": stamp(best.astimezone(zone)), "end": stamp((best + length).astimezone(zone)), "average": _says(channel, likely),
          "between": sorted(round(-cents if sell else cents, 1) for cents in (low, high)),
          "if_started_now": _says(channel, _average(rows, here, here + length, "predicted")) if here in fitting else None,
          "forecast_until": stamp(min(end, known).astimezone(zone)),
          "note": "A forecast. Run this again shortly before the start, and read co amber now before you act."})


@amber_app.command("usage", epilog="Example: co amber usage --from 2026-12-01 --to 2026-12-14")
def usage(
    first: datetime = typer.Option(..., "--from", formats=["%Y-%m-%d"], help="First day, such as 2026-12-01; Amber keeps 90 days"),
    last: Optional[datetime] = typer.Option(None, "--to", formats=["%Y-%m-%d"], help="Last day, included; yesterday if you leave it out"),
    site: Optional[str] = SITE,
):
    """Add up what you used and sold on past days, in kWh and dollars, without Amber's monthly fee. Read-only."""
    identifier, zone = _site(site)
    yesterday = now().astimezone(zone).date() - timedelta(days=1)
    start, end, days = first.date(), last.date() if last else yesterday, {}
    if not start <= end <= yesterday or (end - start).days >= 90:
        raise ExperimentError(f"The days must be in order, at most 90, and end by {yesterday}. Next: co amber usage --from {yesterday}")
    while start <= end:  # Amber answers a week at a time
        until = min(end, start + timedelta(days=6))
        for row in _ask(f"sites/{identifier}/usage", startDate=start.isoformat(), endDate=until.isoformat()):
            part = days.setdefault(row["date"], {}).setdefault(CHANNELS[row["channelType"]], {"kwh": 0, "cents": 0, "estimated": False})
            part["kwh"] += abs(row["kwh"])
            part["cents"] += row["cost"]
            part["estimated"] |= row["quality"] == "estimated"
        start = until + timedelta(days=1)
    emit(_summary(days))


def _summary(days: dict) -> dict:
    """Totals and one row a day. Amber's cost is in cents, and below zero when the customer earned it."""
    totals = {}
    for parts in days.values():
        for name, part in parts.items():
            total = totals.setdefault(name, {"kwh": 0, "cents": 0})
            total["kwh"], total["cents"] = total["kwh"] + part["kwh"], total["cents"] + part["cents"]

    def told(name: str, part: dict) -> dict:
        money = {"earned_dollars": round(-part["cents"] / 100 + 0, 2)} if name == "sell" else {"cost_dollars": round(part["cents"] / 100, 2)}
        return {"kwh": round(part["kwh"], 3), **money, **({"estimated": True} if part.get("estimated") else {})}

    return {"total": {name: told(name, part) for name, part in totals.items()},
            "days": [{"date": day, **{name: told(name, part) for name, part in parts.items()}} for day, parts in sorted(days.items())]}

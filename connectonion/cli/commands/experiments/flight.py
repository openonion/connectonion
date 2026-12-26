"""Is my flight on time (#4349): status, delay and gate from FlightAware or VariFlight, and what changed since the last look."""

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import typer

from .api import ExperimentError, emit, group, key, request

flight_app = group(
    "flight",
    "Your flight: whether it is on time, its terminal and gate, and what changed since the last look.",
    "a key from one provider. FlightAware (AeroAPI, its Personal plan is for private use and never for work): co env set "
    "FLIGHTAWARE_API_KEY <key> --secret. VariFlight (飞常准, strong in China, 0.50 yuan a look-up): co env set "
    "VARIFLIGHT_API_KEY <key> --secret. For a plane overhead use co planes",
    "status MU562 --date 2027-01-05",
    writes="Read-only; each look-up counts against your provider's plan.",
)

AERO = "https://aeroapi.flightaware.com/aeroapi/flights/"
VARI = "https://mcp.variflight.com/api/v1/mcp/data"  # what VariFlight's own npm package calls
KEYS = {"flightaware": "FLIGHTAWARE_API_KEY", "variflight": "VARIFLIGHT_API_KEY"}
VARI_STATES = {
    "计划": "scheduled", "schedule": "scheduled", "延误": "delayed", "delay": "delayed", "起飞": "departed", "departure": "departed",
    "到达": "arrived", "arrival": "arrived", "取消": "cancelled", "cancel": "cancelled", "提前取消": "cancelled",
    "cancel in advance": "cancelled", "备降": "diverted", "diversion": "diverted", "返航": "returned", "return": "returned",
}
WATCHED = ("state", "departure_terminal", "departure_gate", "check_in_desks", "arrival_terminal", "arrival_gate", "baggage_belt")
UNKNOWN = ("unknown means that the provider lost track of this flight or knows nothing yet. It does not mean on time, late or "
           "cancelled. Ask the airline.")

FLIGHT = typer.Argument(..., help="The flight number on the ticket, such as MU562")
DAY = typer.Option(..., "--date", formats=["%Y-%m-%d"], help="The day it leaves, on the clock of the airport it leaves from")
PROVIDER = typer.Option(None, help="flightaware or variflight; without it, the one whose key you saved")


def _provider(name: Optional[str]) -> str:
    from ....environment import load_environment, setting

    if name and name not in KEYS:
        raise ExperimentError(f"--provider {name} is not one of {', '.join(KEYS)}. Next: co flight --help")
    load_environment()
    return name or next((one for one in KEYS if setting(KEYS[one])), "flightaware")


def _aware_state(flight: dict) -> str:
    """FlightAware sets cancelled whenever it stops tracking a flight, so only the word in status is believed."""
    said = (flight.get("status") or "").lower()
    if "cancelled" in said:
        return "cancelled"
    if flight.get("diverted"):
        return "diverted"
    if flight.get("cancelled") or "unknown" in said:
        return "unknown"
    if flight.get("actual_on") or flight.get("actual_in") or "arrived" in said:
        return "arrived"
    if flight.get("actual_out") or flight.get("actual_off") or "en route" in said:
        return "departed"
    return "delayed" if "delayed" in said else "scheduled" if "scheduled" in said else "unknown"


def _aware_leg(flight: dict) -> dict:
    start, end = flight.get("origin") or {}, flight.get("destination") or {}

    def at(place: dict, *names):
        text = next((flight[name] for name in names if flight.get(name)), None)
        moment = text and datetime.fromisoformat(text.replace("Z", "+00:00"))
        return moment and moment.astimezone(ZoneInfo(place.get("timezone") or "UTC"))

    return _leg(flight.get("ident_iata") or flight["ident"], start.get("code_iata") or start.get("code"),
                end.get("code_iata") or end.get("code"), _aware_state(flight), flight.get("status"),
                (at(start, "scheduled_out", "scheduled_off"), at(start, "estimated_out", "estimated_off"), at(start, "actual_out", "actual_off")),
                (at(end, "scheduled_in", "scheduled_on"), at(end, "estimated_in", "estimated_on"), at(end, "actual_in", "actual_on")),
                departure_terminal=flight.get("terminal_origin"), departure_gate=flight.get("gate_origin"), check_in_desks=None,
                arrival_terminal=flight.get("terminal_destination"), arrival_gate=flight.get("gate_destination"),
                baggage_belt=flight.get("baggage_claim"))


def _aware(number: str, day: date) -> list:
    """FlightAware filters by UTC and only up to two days ahead, so ask for this date in every time zone and keep the local one."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    start = midnight - timedelta(hours=14)
    end = min(midnight + timedelta(hours=36), datetime.now(timezone.utc) + timedelta(hours=47))
    if start >= end:
        return []
    params = {"ident_type": "designator", "start": f"{start:%Y-%m-%dT%H:%M:%SZ}", "end": f"{end:%Y-%m-%dT%H:%M:%SZ}"}
    answer = request(AERO + number, params=params, headers={"x-apikey": key(KEYS["flightaware"])})
    legs = [_aware_leg(flight) for flight in answer["flights"]]
    return [leg for leg in legs if (leg["departure_scheduled"] or "").startswith(day.isoformat())]


def _vari_leg(flight: dict) -> dict:
    def at(name: str, zone: str):
        text = flight.get(name)
        return datetime.fromisoformat(text).replace(tzinfo=timezone(timedelta(seconds=int(flight[zone])))) if text else None

    def times(end: str, zone: str):
        return tuple(at(f"Flight{end}time{kind}Date", zone) for kind in ("Plan", "Ready", ""))

    said = flight.get("FlightState")
    return _leg(flight["FlightNo"], flight["FlightDepcode"], flight["FlightArrcode"], VARI_STATES.get(said, "unknown"), said,
                times("Dep", "org_timezone"), times("Arr", "dst_timezone"),
                departure_terminal=flight.get("FlightHTerminal"), departure_gate=flight.get("BoardGate"),
                check_in_desks=flight.get("CheckinTable"), arrival_terminal=flight.get("FlightTerminal"),
                arrival_gate=None, baggage_belt=flight.get("BaggageID"))


def _vari(number: str, day: date) -> list:
    answer = request(VARI, method="POST", body={"endpoint": "flight", "params": {"fnum": number, "date": day.isoformat()}},
                     headers={"X-VARIFLIGHT-KEY": key(KEYS["variflight"])})
    if isinstance(answer.get("data"), list):
        return [_vari_leg(flight) for flight in answer["data"]]
    if str(answer.get("error_code")) == "10":  # its code for no data
        return []
    raise ExperimentError(f"VariFlight answered: {answer.get('message') or answer.get('error') or 'no flight data'}. "
                          "Next: check the key and its balance at https://mcp.variflight.com")


def _leg(number, start, end, state, said, departure: tuple, arrival: tuple, **places) -> dict:
    """One flight between two airports, times on the clock of each airport. late_minutes is null when nobody said."""
    def side(name: str, scheduled, expected, actual) -> dict:
        known = actual or expected
        return {f"{name}_scheduled": scheduled and scheduled.isoformat(), f"{name}_expected": expected and expected.isoformat(),
                f"{name}_actual": actual and actual.isoformat(),
                f"{name}_late_minutes": round((known - scheduled).total_seconds() / 60) if known and scheduled else None}

    leaves = departure[1] or departure[0]
    if state in ("scheduled", "delayed") and leaves and leaves < datetime.now(timezone.utc) - timedelta(hours=1):
        state = "unknown"  # it should have left an hour ago and nobody has said that it did
    return {"flight": number, "from": start, "to": end, "state": state, "provider_says": said,
            **side("departure", *departure), **side("arrival", *arrival), **{name: value or None for name, value in places.items()}}


def _look(flight: str, day: datetime, provider: Optional[str]) -> tuple:
    number = flight.replace(" ", "").upper()
    if not re.fullmatch(r"(?=.?.?[A-Z])[A-Z0-9]{2}[A-Z]?[0-9]{1,4}[A-Z]?", number):
        raise ExperimentError(f"{flight} is not a flight number. Next: co flight status MU562 --date 2027-01-05")
    provider = _provider(provider)
    return provider, number, (_aware if provider == "flightaware" else _vari)(number, day.date())


@flight_app.command("status", epilog="Example: co flight status MU562 --date 2027-01-05")
def status(flight: str = FLIGHT, day: datetime = DAY, provider: Optional[str] = PROVIDER):
    """Say whether a flight is on time, with its times, terminals and gate. A state nobody knows is told as unknown. Read-only."""
    provider, number, legs = _look(flight, day, provider)
    answer = {"flights": legs, "provider": provider}
    if not legs:
        answer["note"] = (f"{provider} has nothing about {number} on this date, which says nothing about whether it flies. Check the "
                          "number and the date. FlightAware tells of a flight only from about two days before.")
    elif any(leg["state"] == "unknown" for leg in legs):
        answer["note"] = UNKNOWN
    elif all(leg["departure_late_minutes"] is None for leg in legs):
        answer["note"] = "The provider gave only the timetable. Nobody has said yet whether the flight is on time."
    emit(answer)


def _changes(old: dict, new: dict, minutes: int) -> list:
    """What differs between two looks at the same leg. A gate that disappears from the answer is no news."""
    found = [{"what": name, "was": old[name], "now": new[name]} for name in WATCHED if new[name] and new[name] != old[name]]
    for side in ("departure", "arrival"):
        was, now = [leg[f"{side}_late_minutes"] or 0 for leg in (old, new)]
        if abs(now - was) >= minutes:
            best = [leg[f"{side}_actual"] or leg[f"{side}_expected"] or leg[f"{side}_scheduled"] for leg in (old, new)]
            found.append({"what": f"{side} time", "was": best[0], "now": best[1], "late_minutes": now})
    return found


@flight_app.command("watch", epilog="Example: co flight watch MU562 --date 2027-01-05")
def watch(flight: str = FLIGHT, day: datetime = DAY, provider: Optional[str] = PROVIDER,
          minutes: int = typer.Option(10, min=1, max=600, help="Tell of a new time only when it moved this much since the last one told")):
    """Look once and say what changed since the last look, each change once. Run it from co schedule. Changes only a file on this computer."""
    from ....environment import global_config_dir

    provider, number, legs = _look(flight, day, provider)
    path = global_config_dir() / "flight-watch.json"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    name = f"{day.date()} {number} {provider}"
    before = saved.get(name) or {"legs": {}, "look_ups": 0}
    now = {f"{leg['from']}-{leg['to']}": leg for leg in legs}
    changes = []
    for route, old in before["legs"].items():
        new = now.get(route) or {**old, "state": "unknown"}
        found = _changes(old, new, minutes)
        changes += [{"route": route, **change} for change in found]
        now[route] = new if found else old  # small moves add up until they are worth telling
    told = {"flight": number, "date": str(day.date()), "changes": changes, "look_ups": before["look_ups"] + 1}
    if not before["legs"]:
        told["first_look"] = legs
    if any(leg["state"] == "unknown" for leg in now.values()) or not now:
        told["note"] = UNKNOWN
    last_month = str(date.today() - timedelta(days=30))
    kept = {one: value for one, value in saved.items() if one >= last_month}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**kept, name: {"legs": now, "look_ups": told["look_ups"]}}, ensure_ascii=False), encoding="utf-8")
    emit(told)

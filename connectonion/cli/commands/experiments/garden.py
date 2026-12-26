"""Garden (#4393): water one zone for some minutes, skip watering before rain, and stop, on a Rachio controller."""

import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, request

garden_app = group(
    "garden",
    "Garden: water one zone, skip watering before rain, and stop, on a Rachio sprinkler controller.",
    "copy the API key from Account Settings on app.rach.io and save it as RACHIO_API_KEY with co env set --secret. "
    "Rachio allows 3,500 requests a day. Other brands work through Home Assistant with co hass",
    "status",
    writes="water, skip and resume preview until --yes; stop runs at once.",
)

RACHIO = "https://api.rach.io/1/public"
CONFIRM = 20  # seconds for the controller to report what it was told
CONTROLLER = typer.Option(None, help="Only this controller, by name; all of them if left out")


def rachio(path: str, **kwargs):
    try:
        return request(f"{RACHIO}/{path}", token=key("RACHIO_API_KEY"), **kwargs)
    except ExperimentError as error:
        if error.status in (401, 403):
            raise ExperimentError("Rachio refused the key. Copy it again from Account Settings on app.rach.io. "
                                  "Next: co env set RACHIO_API_KEY <key> --secret", status=error.status) from None
        raise
    except httpx.TimeoutException:
        raise ExperimentError("Rachio did not answer in time, and the request may still have worked. "
                              "Next: co garden status") from None
    except httpx.TransportError:
        raise ExperimentError("Rachio cannot be reached. A zone that co garden water started got its end time with the "
                              "start, and does not wait for this computer. Next: check this computer's connection, then "
                              "co garden status") from None


def _controllers(name: Optional[str] = None) -> list:
    found = rachio(f"person/{rachio('person/info')['id']}").get("devices") or []
    if name:
        found = [one for one in found if one["name"].casefold() == name.casefold()]
    if not found:
        raise ExperimentError(f"This Rachio account has no controller{f' called {name}' if name else ''}. "
                              "Next: co garden zones")
    return found


def _zone(wanted: str) -> tuple:
    """(controller, zone) for a zone's name, or its number where that is enough to know which."""
    every = [(device, zone) for device in _controllers() for zone in device["zones"] if zone["enabled"]]
    found = [pair for pair in every if pair[1]["name"].casefold() == wanted.casefold()]
    found = found or [pair for pair in every if str(pair[1]["zoneNumber"]) == wanted]
    if len(found) != 1:
        names = ", ".join(f"{zone['name']} (number {zone['zoneNumber']}, {device['name']})" for device, zone in every)
        raise ExperimentError(f"{'More than one' if found else 'No'} active zone is {wanted}. There are: {names}. "
                              "Next: co garden zones")
    return found[0]


def _until(device: dict) -> Optional[str]:
    """When skipping ends, in the garden's own time; None when nothing is skipped."""
    ends = datetime.fromtimestamp((device.get("rainDelayExpirationDate") or 0) / 1000, timezone.utc)
    return _local(device, ends) if ends > datetime.now(timezone.utc) else None


def _local(device: dict, when: datetime) -> str:
    return when.astimezone(ZoneInfo(device.get("timeZone") or "UTC")).isoformat(timespec="minutes")


def _running(device: dict) -> Optional[dict]:
    """What waters now, as Rachio says it; None when it answers with nothing."""
    answer = rachio(f"device/{device['id']}/current_schedule")
    return None if answer in ({}, {"status": 204}) else answer


def _wait(device: dict, done, failed: str) -> None:
    """Return once the controller reports what it was told."""
    deadline = time.monotonic() + CONFIRM
    while not done(_running(device)):
        if time.monotonic() > deadline:
            raise ExperimentError(f"Rachio accepted the command, but {failed}. Look at the garden. Next: co garden status")
        time.sleep(4)


@garden_app.command("zones", epilog="Example: co garden zones")
def zones():
    """List every controller's active zones, with the names that co garden water takes. Read-only."""
    emit([{"zone": zone["name"], "number": zone["zoneNumber"], "controller": device["name"],
           "last_watered": _local(device, datetime.fromtimestamp(zone["lastWateredDate"] / 1000, timezone.utc))
           if zone.get("lastWateredDate") else None}
          for device in _controllers() for zone in sorted(device["zones"], key=lambda one: one["zoneNumber"])
          if zone["enabled"]])


@garden_app.command("status", epilog="Example: co garden status")
def status():
    """Show what waters now, and until when watering is skipped. Read-only."""
    emit([{"controller": device["name"], "online": device["status"] == "ONLINE", "schedules_on": device["on"],
           "skipped_until": _until(device), "running": _running(device)}
          for device in _controllers()])


@garden_app.command("forecast", epilog="Example: co garden forecast")
def forecast(controller: Optional[str] = CONTROLLER):
    """Show the weather forecast that Rachio has for the garden's place, as Rachio gives it. Read-only."""
    emit([{"controller": device["name"], "forecast": rachio(f"device/{device['id']}/forecast", params={"units": "METRIC"})}
          for device in _controllers(controller)])


@garden_app.command("water", epilog='Example: co garden water "Front lawn" --minutes 10 --yes')
def water(
    zone: str = typer.Argument(..., help="Zone name or number from co garden zones"),
    minutes: int = typer.Option(..., min=1, max=60, help="How long; the controller itself stops after this"),
    yes: bool = typer.Option(False, help="Open the valve; otherwise preview"),
):
    """Water one zone for some minutes. Starts only with --yes, then checks that it really runs; otherwise previews."""
    device, found = _zone(zone)
    if device["status"] != "ONLINE":
        raise ExperimentError(f"The controller {device['name']} is offline, so nothing can be started. Check its WiFi. "
                              "Next: co garden status")
    if _running(device):
        raise ExperimentError(f"{device['name']} is watering already. Next: co garden status, or co garden stop")
    ends = _local(device, datetime.now(timezone.utc) + timedelta(minutes=minutes))
    body = {"id": found["id"], "duration": minutes * 60}
    if not mutation(yes, f"Water {found['name']} for {minutes} minutes", body, {"controller": device["name"]},
                    note=f"Water flows at once, until about {ends}. co garden stop ends it earlier. Many places ban "
                         "watering at some hours, and co does not know those rules."):
        return
    rachio("zone/start", method="PUT", body=body)
    _wait(device, lambda running: running and running.get("zoneId") == found["id"], f"{found['name']} is not running yet")
    emit({"watering": found["name"], "controller": device["name"], "until": ends, "stop": "co garden stop"})


@garden_app.command("stop", epilog="Example: co garden stop")
def stop():
    """Stops all watering on every controller, at once. Later schedules still run; co garden skip holds those."""
    refused, devices = None, _controllers()
    for device in devices:  # every controller is told to stop before anything is checked or complained about
        try:
            rachio("device/stop_water", method="PUT", body={"id": device["id"]})
        except ExperimentError as error:
            refused = ExperimentError(f"{device['name']} did not take the stop: {error}\nClose the tap if water runs.")
    if refused:
        raise refused
    online = [device for device in devices if device["status"] == "ONLINE"]
    for device in online:
        _wait(device, lambda running: not running, f"{device['name']} still reports watering")
    emit({"stopped": [device["name"] for device in online]})
    if len(online) < len(devices):
        away = ", ".join(device["name"] for device in devices if device not in online)
        typer.echo(f"Offline, so the stop may not have arrived: {away}. If water runs there, close the tap. "
                   "Next: co garden status", err=True)


def _delay(yes: bool, controller: Optional[str], hours: int, operation: str, note: str) -> None:
    devices = _controllers(controller)
    names = [device["name"] for device in devices]
    if not mutation(yes, operation, {"duration": hours * 3600}, {"controllers": names}, note=note):
        return
    for device in devices:
        rachio("device/rain_delay", method="PUT", body={"id": device["id"], "duration": hours * 3600})
    emit([{"controller": device["name"], "online": device["status"] == "ONLINE", "skipped_until": _until(device)}
          for device in _controllers(controller)])


@garden_app.command("skip", epilog="Example: co garden skip --hours 24 --yes")
def skip(hours: int = typer.Option(24, min=1, max=168, help="How long to skip, from now"),
         controller: Optional[str] = CONTROLLER, yes: bool = typer.Option(False, help="Skip; otherwise preview")):
    """Skip all scheduled watering for some hours, for example because rain is coming. Changes the controller only with --yes; schedules come back by themselves."""
    _delay(yes, controller, hours, f"Skip scheduled watering for {hours} hours",
           "No schedule waters until then, even when the rain does not come. A skip already set is replaced. "
           "co garden resume --yes ends it.")


@garden_app.command("resume", epilog="Example: co garden resume --yes")
def resume(controller: Optional[str] = CONTROLLER, yes: bool = typer.Option(False, help="Resume; otherwise preview")):
    """End a skip, so that schedules water again. Changes the controller only with --yes."""
    _delay(yes, controller, 0, "End the skip", "Schedules water again at their next time.")

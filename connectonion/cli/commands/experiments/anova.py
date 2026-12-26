"""Anova ovens and sous vide cookers (#4356), through the WebSocket service Anova documents for owners.

https://developer.anovaculinary.com/docs/devices/wifi/overview
"""

import json
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

import typer

from .api import ExperimentError, emit, group, key, mutation

anova_app = group(
    "anova",
    "Anova oven or sous vide cooker: read it, set temperature and time, stop it.",
    "in the Anova Oven app (also for cookers) open More > Developer > Personal Access Tokens, make one, and save it as "
    "ANOVA_TOKEN with co env set --secret. This turns on HEAT, and it stays on after the timer until it is stopped",
    "status",
    writes="Read-only, except set, which previews until --yes, and stop, which acts at once.",
)

SERVICE = "wss://devices.anovaculinary.io"
LISTS = {"EVENT_APC_WIFI_LIST": "cooker", "EVENT_APO_WIFI_LIST": "oven"}
WAIT = {"devices": 5, "state": 20, "answer": 30}  # seconds
HEAT = ("This turns on HEAT. Find out whether someone is home, and whether there is water around the cooker, or nothing in "
        "the oven that should not be there. The timer only rings: the heat stays on after it, and also when this computer "
        "is off, until co anova stop, the app or the button on the appliance.")
DEVICE = typer.Argument(None, help="Name or ID from co anova devices; not needed when there is only one")


class _Service:
    """One connection. Messages that nobody waited for are kept, because the first state can come before the list."""

    def __init__(self, socket):
        self.socket, self.heard, self.sent = socket, [], False

    def wait(self, wanted, seconds: float, since: int = 0):
        """The first message, heard or still to come, for which wanted(message) is true; None when time is up."""
        for message in self.heard[since:]:
            if wanted(message):
                return message
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            try:
                message = json.loads(self.socket.recv(timeout=left))
            except TimeoutError:
                return None
            except ValueError:
                continue
            if isinstance(message, dict):
                self.heard.append(message)
                if wanted(message):
                    return message
        return None


@contextmanager
def _anova():
    from urllib.parse import quote

    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    token = key("ANOVA_TOKEN")
    if not token.startswith("anova-"):
        raise ExperimentError("ANOVA_TOKEN is not an Anova token, which starts with anova-. "
                              "Next: co env set ANOVA_TOKEN <token> --secret")
    try:
        socket = connect(f"{SERVICE}?token={quote(token, safe='')}&supportedAccessories=APC,APO", open_timeout=20)
    except (OSError, WebSocketException) as error:
        raise ExperimentError(f"No connection to Anova ({type(error).__name__}): no internet, or it refused the token. "
                              "Nothing was sent. An appliance that is heating goes on heating; its own button stops it. "
                              "Next: co env set ANOVA_TOKEN <token> --secret, or try again") from None
    service = _Service(socket)
    try:
        yield service
    except (OSError, WebSocketException):
        if not service.sent:
            raise ExperimentError("Anova closed the connection before anything was sent. The token is wrong or revoked, or "
                                  "Anova limits this account for a while. Next: co env set ANOVA_TOKEN <token> --secret, "
                                  "or wait and run it again") from None
        raise ExperimentError("The connection to Anova broke off. The appliance goes on with what it was told last, and "
                              "may have heard this command too. Next: co anova status") from None
    finally:
        socket.close()


def _devices(service: _Service) -> list:
    service.wait(lambda _: LISTS.keys() <= {one.get("command") for one in service.heard}, WAIT["devices"])
    found = [{"id": one["cookerId"], "name": one.get("name") or one["cookerId"], "kind": LISTS[message["command"]],
              "type": one.get("type")}
             for message in service.heard if message.get("command") in LISTS for one in message.get("payload") or []
             if one.get("cookerId")]
    if not found:
        raise ExperimentError("Anova answered and knows no appliance of this account. Next: pair it in the Anova Oven app "
                              "and switch it on")
    return found


def _pick(devices: list, wanted: Optional[str]) -> dict:
    hits = [one for one in devices if not wanted or wanted.lower() in (one["id"].lower(), one["name"].lower())]
    if len(hits) != 1:
        known = ", ".join(f"{one['name']} ({one['id']})" for one in devices)
        raise ExperimentError(f"{f'No single appliance is called {wanted}' if wanted else 'There are several'}. "
                              f"Next: name one of these: {known}")
    return hits[0]


def _state(service: _Service, device: dict, seconds: float, since: int = 0) -> Optional[dict]:
    """What the appliance reports about itself, as Anova sends it. Anova documents that it comes, not its fields."""
    told = service.wait(lambda one: re.match("EVENT_.*STATE", str(one.get("command"))) and device["id"] in json.dumps(one),
                        seconds, since)
    return told and {"received_at": datetime.now().astimezone().isoformat(timespec="seconds"), "told": told.get("payload")}


def _send(service: _Service, device: dict, command: str, payload: dict) -> dict:
    request_id, service.sent = str(uuid4()), True
    service.socket.send(json.dumps({"command": command, "requestId": request_id, "payload": payload}))
    answer = service.wait(lambda one: one.get("requestId") == request_id, WAIT["answer"])
    if answer is None:
        raise ExperimentError(f"Anova did not answer within {WAIT['answer']} seconds, and {device['name']} may still do it. "
                              "Next: co anova status, and co anova stop if it should not heat")
    said = answer.get("payload")
    if not isinstance(said, dict) or said.get("status") != "ok":
        raise ExperimentError(f"Anova did not accept this for {device['name']}: {json.dumps(said)[:300]}. "
                              "Next: co anova status")
    # Only a state that comes after the answer counts: older ones may still have been waiting in the connection.
    return {"device": device["name"], "accepted": True, "state": _state(service, device, WAIT["state"], len(service.heard))}


def _celsius(text: str) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°?\s*([CF])", text.strip(), re.IGNORECASE)
    if not match:
        raise ExperimentError(f"{text} is not a temperature with its unit. Next: --temp 57C or --temp 135F")
    value = float(match[1])
    return round(value if match[2].upper() == "C" else (value - 32) * 5 / 9, 2)


def _seconds(text: str) -> int:
    match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", text.strip().lower().replace(" ", ""))
    seconds = int(match[1] or 0) * 3600 + int(match[2] or 0) * 60 if match else 0
    if not 60 <= seconds <= 360000:
        raise ExperimentError(f"{text} is not a time from 1m to 100h. Next: --time 2h, --time 45m or --time 1h30m")
    return seconds


def _oven_stage(device: dict, mode: str, celsius: float, seconds: int) -> dict:
    """One stage as in Anova's own examples. The first oven and the second want it arranged differently."""
    wet, new = mode == "sous-vide", device["type"] == "oven_v2"
    setpoint = {"celsius": celsius} if new else {"celsius": celsius, "fahrenheit": round(celsius * 9 / 5 + 32, 2)}
    bulb = "wet" if wet else "dry"
    cook = {"type": "cook", "fan": {"speed": 100 if wet else 75},
            "heatingElements": {"top": {"on": False}, "bottom": {"on": not wet}, "rear": {"on": True}},
            "temperatureBulbs": {"mode": bulb, bulb: {"setpoint": setpoint}},
            "timer": {"initial": seconds, "startType": "when-preheated"}}
    if wet:
        cook["steamGenerators"] = {"mode": "relative-humidity", "relativeHumidity": {"setpoint": 100}}
    named = {"id": str(uuid4()), "title": "", "description": "", "rackPosition": 3}
    if not new:
        return {**named, **cook, "stepType": "stage", "userActionRequired": False, "vent": {"open": False},
                "stageTransitionType": "automatic"}
    done = {"conditions": {"and": {"nodes.timer.mode": {"=": "completed"}}}}
    return {**named, "do": {**cook, "exhaustVent": {"state": "closed"}}, "exit": done}


def _plan(device: dict, mode: Optional[str], celsius: float, seconds: int) -> tuple:
    """(command, payload), or an error when this appliance cannot do it."""
    oven = device["kind"] == "oven"
    if oven and mode not in ("sous-vide", "roast"):
        raise ExperimentError(f"{device['name']} is an oven, so say how it should cook. "
                              "Next: --mode sous-vide (steam, up to 100C) or --mode roast (dry, up to 250C)")
    if not oven and mode not in (None, "sous-vide"):
        raise ExperimentError(f"{device['name']} is a sous vide cooker. Next: leave --mode out")
    highest = 95 if not oven else 100 if mode == "sous-vide" else 250
    if not 25 <= celsius <= highest:
        raise ExperimentError(f"{celsius}C is outside 25C to {highest}C for {device['name']}. Next: check the unit in --temp")
    if not oven:
        return "CMD_APC_START", {"cookerId": device["id"], "type": device["type"], "targetTemperature": celsius,
                                 "unit": "C", "timer": seconds}
    cook = {"cookId": str(uuid4()), "stages": [_oven_stage(device, mode, celsius, seconds)]}
    if device["type"] == "oven_v2":
        cook.update(cookerId=device["id"], type="oven_v2", cookableId="", title="", originSource="api",
                    cookableType="manual")
    return "CMD_APO_START", {"id": device["id"], "type": "CMD_APO_START", "payload": cook}


@anova_app.command("devices", epilog="Example: co anova devices")
def anova_devices():
    """List your Anova appliances with their IDs and kinds. Read-only."""
    with _anova() as service:
        emit(_devices(service))


@anova_app.command("status", epilog="Example: co anova status")
def anova_status(device: Optional[str] = DEVICE):
    """Read what one appliance reports now: temperature, mode and timer, with the time the report came. Read-only."""
    with _anova() as service:
        chosen = _pick(_devices(service), device)
        state = _state(service, chosen, WAIT["state"])
    if not state:
        raise ExperimentError(f"{chosen['name']} sent nothing in {WAIT['state']} seconds. It may be off or without Wi-Fi, and "
                              "may still be hot. Next: look at the appliance itself")
    emit({"device": chosen["name"], **state})


@anova_app.command("set", epilog="Example: co anova set --temp 57C --time 2h  |  "
                                 "co anova set Oven --mode roast --temp 200C --time 45m --yes")
def anova_set(device: Optional[str] = DEVICE,
              temp: str = typer.Option(..., help="Temperature with its unit, from the recipe: 57C or 135F"),
              timer: str = typer.Option(..., "--time", help="Time until it rings: 2h, 45m or 1h30m"),
              mode: Optional[str] = typer.Option(None, help="Ovens only: sous-vide (steam) or roast (dry heat)"),
              yes: bool = typer.Option(False, help="Turn on the heat; otherwise preview")):
    """Heat to a temperature and ring when the time is up. The heat stays on after that. Starts it only with --yes; otherwise previews."""
    celsius, seconds = _celsius(temp), _seconds(timer)
    with _anova() as service:
        chosen = _pick(_devices(service), device)
        command, payload = _plan(chosen, mode, celsius, seconds)
        rings = (datetime.now().astimezone() + timedelta(seconds=seconds)).isoformat(timespec="minutes")
        plan = {"celsius": celsius, "minutes": seconds // 60, "rings_at_the_earliest": rings, "heat": "stays on until it is stopped"}
        if not yes:  # what it does now, because a running cook would be replaced
            plan["now"] = _state(service, chosen, WAIT["devices"])
        if mutation(yes, f"Heat with {chosen['name']}", plan, {"id": chosen["id"], "kind": chosen["kind"]}, HEAT):
            emit({**_send(service, chosen, command, payload), **plan, "next": "co anova stop, when the food is out"})


@anova_app.command("stop", epilog="Example: co anova stop")
def anova_stop(device: Optional[str] = DEVICE):
    """Turn off the heat of one appliance. Stops it at once, without --yes."""
    with _anova() as service:
        chosen = _pick(_devices(service), device)
        if chosen["kind"] == "oven":
            emit(_send(service, chosen, "CMD_APO_STOP", {"id": chosen["id"], "type": "CMD_APO_STOP"}))
        else:
            emit(_send(service, chosen, "CMD_APC_STOP", {"cookerId": chosen["id"], "type": chosen["type"]}))

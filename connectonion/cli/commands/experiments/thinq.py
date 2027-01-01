"""co thinq (#4339): LG appliances through LG's own ThinQ Connect service and its thinqconnect package."""

import asyncio
import json
import re
import sys
import uuid
from datetime import datetime
from typing import Literal, Optional

import typer

from ....environment import global_config_dir
from ....secret_store import put
from .api import ExperimentError, emit, group, key, mutation

ON, OFF = ("POWER_ON", "START"), {"POWER_ON": "POWER_OFF", "START": "STOP"}
TOKEN = "Make a token at connect-pat.lgthinq.com that allows every device function. Next: co env set THINQ_TOKEN <token> --secret"
ADVICE = {
    **dict.fromkeys(("INVALID_TOKEN", "INVALID_TOKEN_AGAIN", "NOT_FOUND_TOKEN", "NOT_ALLOWED_API"), TOKEN),
    "NOT_CONNECTED_DEVICE": "Check its power and Wi-Fi in the LG ThinQ app. Next: co thinq devices",
    "NOT_SUPPORTED_COUNTRY": "Use the country of your LG account. Next: co env set THINQ_COUNTRY AU",
    "EXCEEDED_API_CALLS": "LG limits how often you may ask. Next: co thinq devices, after a while",
    "COMMAND_NOT_SUPPORTED_IN_REMOTE_OFF": "Remote control is off. Somebody has to switch it on at the machine itself.",
}

thinq_app = group(
    "thinq", "LG washing machines, dryers, fridges, air conditioners and other ThinQ appliances: see, wait, set, start.",
    "pip install 'connectonion\\[thinq]'. Create a personal access token at connect-pat.lgthinq.com, save it as "
    "THINQ_TOKEN with co env set --secret, and THINQ_COUNTRY, such as AU, with co env set",
    "status washer", writes="Changes an appliance only with --yes.")
NOTE = ("This acts on a real appliance at once, with whatever is in it. An oven or a cooktop makes heat: "
        "somebody should be at home. co thinq status shows how it is now.")
DEVICE = typer.Argument(..., help="An appliance from co thinq devices: its name, such as living-room-ac, or its ID")
YES = typer.Option(False, "--yes", help="Do it; otherwise preview")


def _client_id() -> str:
    """One ID for this computer, made once: LG may block an account that makes many."""
    try:
        return key("THINQ_CLIENT_ID")
    except ExperimentError:
        put(global_config_dir(), "THINQ_CLIENT_ID", str(uuid.uuid4()))
        return key("THINQ_CLIENT_ID")


def _run(work):
    """work(api) with LG's client, and its failures in one line."""
    try:
        import aiohttp
        from thinqconnect import Country, ThinQApi, ThinQAPIException
    except ImportError:
        raise ExperimentError("LG's package is missing. Next: pip install 'connectonion[thinq]'") from None
    country, token = key("THINQ_COUNTRY").upper(), key("THINQ_TOKEN")
    if country not in Country.__members__:
        raise ExperimentError(f"LG does not list {country}. Next: co env set THINQ_COUNTRY <two letters>")

    async def session():
        async with aiohttp.ClientSession() as web:
            return await work(ThinQApi(web, token, country, _client_id()))

    try:
        return asyncio.run(session())
    except ThinQAPIException as error:
        raise ExperimentError(f"LG said {error.error_name}: {error.message}. "
                              f"{ADVICE.get(error.error_name, 'Next: co thinq devices')}") from None
    except (aiohttp.ClientError, TimeoutError):
        raise ExperimentError("LG gave no usable answer; a command may still have worked. Next: co thinq devices") from None


def _slug(name: str) -> str:
    return re.sub(r"[\W_]+", "-", name.lower()).strip("-")


async def _find(api, wanted: str) -> tuple:
    """(id, what LG says about it) of the one appliance with this ID or name."""
    found = {one["deviceId"]: one["deviceInfo"] for one in await api.async_get_device_list() or []}
    named = [one for one, info in found.items() if wanted == one or _slug(info.get("alias") or "") == _slug(wanted)]
    if len(named) != 1:
        names = ", ".join(f"{_slug(info.get('alias') or '?')} ({one})" for one, info in found.items())
        raise ExperimentError(f"{len(named) or 'No'} appliances are called {wanted}. There are: {names or 'none'}. Next: co thinq devices")
    return named[0], found[named[0]]


def _parts(said) -> list:
    """LG describes most appliances as one object, and a washing machine as a list of its drums."""
    return [part for part in (said if isinstance(said, list) else [said]) if isinstance(part, dict)]


def _short(state) -> list:
    """What a machine with a programme is doing, part by part."""
    short = []
    for part in _parts(state):
        timer, run = part.get("timer") or {}, part.get("runState") or {}
        if run.get("currentState"):
            short.append({"part": (part.get("location") or {}).get("locationName"), "now": run["currentState"],
                          "minutes_left": 60 * (timer.get("remainHour") or 0) + (timer.get("remainMinute") or 0),
                          "remote_control": (part.get("remoteControlEnable") or {}).get("remoteControlEnabled")})
    return short


@thinq_app.command("devices", epilog="Example: co thinq devices")
def devices():
    """List the appliances in the LG ThinQ app of the account that made your token: name, type, model and ID. Read-only."""
    emit([{"name": _slug(one["deviceInfo"].get("alias") or ""), "type": one["deviceInfo"].get("deviceType"),
           "model": one["deviceInfo"].get("modelName"), "id": one["deviceId"]}
          for one in _run(lambda api: api.async_get_device_list()) or []])


@thinq_app.command("status", epilog="Example: co thinq status washer")
def status(device: str = DEVICE):
    """Read one appliance: for a machine with a programme what it does and the minutes left, then everything LG reports. Read-only."""
    async def read(api):
        one, info = await _find(api, device)
        return info, await api.async_get_device_status(one)

    info, state = _run(read)
    emit({"device": info.get("alias"), "type": info.get("deviceType"), "programme": _short(state), "state": state})


def _push(payload: bytes) -> dict:
    """What LG pushed about an appliance, or {} for its other messages."""
    try:
        said = json.loads(payload)
    except ValueError:
        return {}
    said = said.get("push", said) if isinstance(said, dict) else {}  # LG's callback format has a wrapper around it
    return said if said.get("pushType") == "DEVICE_PUSH" else {}


async def _open_line(api, names: dict, heard: asyncio.Queue):
    """LG's message line, asked to tell about these appliances."""
    from thinqconnect import ThinQAPIException
    from thinqconnect.mqtt_client import ThinQMQTTClient

    def connected(connection, callback_data):
        if line.is_connected and not callback_data.session_present:  # back after a break, and LG forgot what we want
            connection.resubscribe_existing_topics()

    tell = asyncio.get_running_loop().call_soon_threadsafe  # LG's client calls back from a thread of its own
    line = await ThinQMQTTClient(api, _client_id(), lambda topic, payload, **more: tell(heard.put_nowait, payload),
                                 on_connection_success=connected)
    if await line.async_prepare_mqtt():
        await line.async_connect_mqtt()
    if not line.is_connected:  # LG's client logs why, and does not raise
        raise ExperimentError("No line to LG's message service. It needs outgoing port 443 or 8883. Next: co thinq listen")
    for one, name in names.items():
        try:
            await api.async_post_push_subscribe(one)
        except ThinQAPIException as error:
            if error.error_name != "ALREADY_SUBSCRIBED_PUSH":
                typer.echo(f"LG sends no messages about {name}: {error.error_name}", err=True)
    return line


async def _listen(api, device: Optional[str], once: bool) -> None:
    found = [await _find(api, device)] if device else [
        (one["deviceId"], one["deviceInfo"]) for one in await api.async_get_device_list() or []]
    names, heard = {one: info.get("alias") for one, info in found}, asyncio.Queue()
    line = await _open_line(api, names, heard)
    typer.echo(f"Listening to {', '.join(map(str, names.values())) or 'no appliance'}. Ctrl+C ends it.", err=True)
    try:
        while True:
            said = _push(await heard.get())
            if said.get("deviceId") in names:
                emit({"device": names[said["deviceId"]], "event": said.get("pushCode"),
                      "at": datetime.now().astimezone().isoformat(timespec="seconds")})
                sys.stdout.flush()  # the reader is often a pipe
                if once:
                    return
    finally:
        await line.async_disconnect()


@thinq_app.command("listen", epilog="Example: co thinq listen washer --once")
def listen(
    device: Optional[str] = typer.Argument(None, help="Only this appliance, by name or ID; every one by default"),
    once: bool = typer.Option(False, "--once", help="End after the first message, such as the end of a wash"),
):
    """Wait for LG's messages and print one JSON line for each, such as WASHING_IS_COMPLETE or an open door. Runs until you stop it, or until the first with --once. Changes no appliance. Read-only."""
    _run(lambda api: _listen(api, device, once))


async def _control(api, device: str, yes: bool, build) -> None:
    """Preview what build(profile) makes, or send it and read the appliance again."""
    one, info = await _find(api, device)
    body = build(_parts((await api.async_get_device_profile(one) or {}).get("property")))
    if not mutation(yes, "Control an LG appliance", body, {"device": info.get("alias"), "type": info.get("deviceType")}, NOTE):
        return
    place = (body.get("location") or {}).get("locationName")
    if any(part["remote_control"] is False and part["part"] == place
           for part in _short(await api.async_get_device_status(one))):
        raise ExperimentError(f"{ADVICE['COMMAND_NOT_SUPPORTED_IN_REMOTE_OFF']} Nothing was sent. Next: co thinq status {device}")
    await api.async_post_device_control(one, body)
    typer.echo("LG took the command.", err=True)  # so that a failure in the check below is not taken for its failure
    await asyncio.sleep(3)
    state = await api.async_get_device_status(one)
    emit({"device": info.get("alias"), "sent": body, "programme": _short(state), "state": state})


def _switch(parts: list, on: bool) -> dict:
    """The command that starts or stops this appliance, from what LG says that it accepts."""
    ways = []
    for part in parts:
        place = (part.get("location") or {}).get("locationName")
        offers = [(name, word) for word in ON for name, one in (part.get("operation") or {}).items()
                  if word in ((one.get("value") or {}).get("w") or [])]
        if offers:  # an air conditioner's power comes before its air cleaning
            name, word = offers[0]
            ways.append({**({"location": {"locationName": place}} if place else {}),
                         "operation": {name: word if on else OFF[word]}})
    if len(ways) != 1:  # two drums in one machine: starting the wrong one is worse than starting none
        raise ExperimentError(f"LG offers {len(ways) or 'no'} ways to start or stop this appliance, and this needs exactly "
                              "one. Use the LG ThinQ app. Next: co thinq devices")
    return ways[0]


@thinq_app.command("start", epilog="Example: co thinq start washer --yes")
def start(device: str = DEVICE, yes: bool = YES):
    """Start a machine's programme, or switch an air conditioner on. Starts it only with --yes, then reads it again; otherwise previews. Most machines need remote control switched on at the machine first."""
    _run(lambda api: _control(api, device, yes, lambda parts: _switch(parts, True)))


@thinq_app.command("stop", epilog="Example: co thinq stop living-room-ac --yes")
def stop(device: str = DEVICE, yes: bool = YES):
    """Stop a machine's programme, or switch an air conditioner off. Stops it only with --yes, then reads it again; otherwise previews."""
    _run(lambda api: _control(api, device, yes, lambda parts: _switch(parts, False)))


@thinq_app.command("set", epilog="Example: co thinq set living-room-ac --temperature 24 --yes")
def set_temperature(
    device: str = DEVICE,
    temperature: float = typer.Option(..., "--temperature", help="Degrees to aim for"),
    unit: Literal["C", "F"] = typer.Option("C", "--unit", help="Celsius or Fahrenheit"),
    yes: bool = YES,
):
    """Set the target temperature of an air conditioner. Changes it only with --yes, then reads it again; otherwise previews."""
    def build(parts):
        about = parts[0] if parts else {}
        name = "temperatureInUnits" if "temperatureInUnits" in about else "temperature"  # the first has an entry a unit
        limits = [one["targetTemperature"]["value"]["w"] for one in _parts(about.get(name))
                  if "w" in (one.get("targetTemperature") or {}).get("mode", []) and "locationName" not in one
                  and (name == "temperature" or one.get("unit") == unit)]
        if len(limits) != 1:
            raise ExperimentError(f"LG offers no single target temperature in {unit} here. Next: co thinq status {device}")
        if not limits[0]["min"] <= temperature <= limits[0]["max"]:
            raise ExperimentError(f"This appliance takes {limits[0]['min']} to {limits[0]['max']}. Next: co thinq status {device}")
        return {name: {"targetTemperature": int(temperature) if temperature.is_integer() else temperature, "unit": unit}}

    _run(lambda api: _control(api, device, yes, build))

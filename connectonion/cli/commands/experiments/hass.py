"""Home Assistant (#4197): read a home's devices, and call one service on one of them."""

import re
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, json_file, key, mutation, own_server, request

hass_app = group(
    "hass",
    "Home Assistant: read your home's devices and control one at a time.",
    "save HASS_URL (such as http://homeassistant.local:8123) with co env set, and HASS_TOKEN, a long-lived access "
    "token from your Home Assistant profile's Security page, with co env set --secret. Locks, alarms and garage "
    "doors go through the same call as lights, so check the device in the preview",
    "states --domain light",
)

# What a preview tells the agent, so it can judge whether to ask its user first.
NOTES = {
    "lock": "This is a real lock. Unlocking lets anyone in until it is locked again.",
    "alarm_control_panel": "This is a real alarm. Disarming leaves the home unwatched; arming can set off a siren.",
    "cover": "This moves a real door, gate, garage or blind. Someone may be in its way. cover.stop_cover stops it.",
}
NOTE = "This acts on a real device at once. Undo it with the opposite service; co hass state shows how it is now."
# Fields that would widen a call beyond the one device named on the command line.
TARGETS = {"entity_id", "device_id", "area_id", "floor_id", "label_id"}


def hass(path: str, **kwargs):
    """One Home Assistant request, with the failures a home setup meets explained."""
    address, token = own_server("HASS_URL"), key("HASS_TOKEN")
    try:
        return request(f"{address}/api/{path}", token=token, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise ExperimentError("Home Assistant is not answering at HASS_URL. Check that it is on and that this computer "
                              "is on the same network. Next: co env set HASS_URL <address>") from None
    except ExperimentError as error:
        if error.status == 401:
            raise ExperimentError("Home Assistant refused the token. Create a long-lived access token on your profile's "
                                  "Security page. Next: co env set HASS_TOKEN <token> --secret", status=401) from None
        if error.status != 404 and not 300 <= (error.status or 0) < 400:
            raise
        if "Entity not found" in str(error):
            raise
    except ValueError:  # a web page instead of JSON
        pass
    raise ExperimentError("HASS_URL answered, but not as Home Assistant. Use the address you open it at, without a "
                          "path. Next: co env set HASS_URL <address>")


def _name(value: str, what: str, example: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", value):
        raise ExperimentError(f"{value} is not a {what}. It looks like {example}. Next: co hass states")
    return value


def _state(entity: str):
    try:
        return hass(f"states/{entity}")
    except ExperimentError as error:
        if error.status == 404:  # the only 404 hass() lets through
            kind = entity.split(".")[0]
            raise ExperimentError(f"Home Assistant has no device {entity}. Next: co hass states --domain {kind}") from None
        raise


@hass_app.command("states", epilog="Example: co hass states --domain light")
def hass_states(domain: Optional[str] = typer.Option(None, help="Only one kind, such as light, climate or sensor")):
    """List every device with its ID, name and current state. For one device's full details, use co hass state. Read-only."""
    found = hass("states")
    emit([{"entity_id": one["entity_id"], "state": one["state"], "name": one["attributes"].get("friendly_name")}
          for one in found if not domain or one["entity_id"].startswith(f"{domain}.")])


@hass_app.command("state", epilog="Example: co hass state climate.bedroom")
def hass_state(entity: str = typer.Argument(..., help="Device ID from states, such as climate.bedroom")):
    """Read one device's state and all its attributes. Read-only."""
    emit(_state(_name(entity, "device ID", "light.study")))


@hass_app.command("call", epilog="Example: co hass call light.turn_off light.study --yes  |  "
                                 "co hass call climate.set_temperature climate.bedroom --input-file fields.json --yes")
def hass_call(
    service: str = typer.Argument(..., help="What to do, such as light.turn_off or climate.set_temperature"),
    entity: str = typer.Argument(..., help="The one device to do it to, from states"),
    input_file: Optional[str] = typer.Option(None, help='JSON file with extra fields for the service, such as {"temperature": 21}; - reads stdin'),
    yes: bool = typer.Option(False, help="Control the device; otherwise preview"),
):
    """Control one device, such as switching a light off. Changes it only with --yes, then prints its new state; otherwise previews. It can also unlock doors, disarm alarms and open garages."""
    _name(service, "service", "light.turn_off")
    _name(entity, "device ID", "light.study")
    fields = json_file(input_file) if input_file else {}
    if not isinstance(fields, dict) or TARGETS & fields.keys():
        raise ExperimentError("--input-file takes a JSON object of service fields. The device comes from the command, "
                              "one at a time. Next: co hass call --help")
    body = {**fields, "entity_id": entity}
    if not mutation(yes, f"Call Home Assistant {service}", body, note=NOTES.get(entity.split(".")[0], NOTE)):
        return
    _state(entity)  # Home Assistant answers 200 for a device it does not have
    try:
        changed = hass("services/" + service.replace(".", "/"), method="POST", body=body)
    except httpx.TimeoutException:
        raise ExperimentError("Home Assistant did not finish in time, and the call may still have worked. "
                              f"Next: co hass state {entity}") from None
    except ExperimentError as error:
        if error.status == 400:
            reason = str(error).split("\n")[0]
            raise ExperimentError(f"{reason}\nHome Assistant did not accept {service} with these fields. Its Developer "
                                  "tools > Actions page lists every service and its fields.", status=400) from None
        raise
    after = next((one for one in reversed(changed) if one["entity_id"] == entity), None)
    emit({"changed": after is not None, "state": after or _state(entity)})
    if after is None:
        typer.echo("Home Assistant accepted the call and reported no change: the device was already so, or is slow "
                   f"to report. Next: co hass state {entity}", err=True)

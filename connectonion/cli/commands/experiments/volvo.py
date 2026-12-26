"""co volvo (#4204): read a Volvo, start or stop its climate, and lock it, through Volvo's Connected Vehicle API."""

import base64
import hashlib
import json
import secrets
import time
from typing import Literal, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import typer

from ....environment import global_config_dir
from ....secret_store import put
from .api import (CONTACT, ExperimentError, cache_name, emit, forget_token, group, key, mutation, request, segment,
                  with_cached_token)

API = "https://api.volvocars.com"
SIGN_IN = "https://auth.volvocars.com/realms/volvocars/protocol/openid-connect"
CARS = "connected-vehicle/v2/vehicles"
# No unlock and no engine start: a sign-in without those scopes cannot do either, whoever holds its token.
SCOPES = ("openid conve:vehicle_relation conve:doors_status conve:lock_status conve:windows_status conve:warnings "
          "conve:diagnostics_workshop conve:diagnostics_engine_status conve:brake_status conve:tyre_status "
          "conve:fuel_status conve:trip_statistics conve:commands conve:command_accessibility "
          "conve:climatization_start_stop conve:lock energy:state:read")
WARNINGS = ("warnings", "diagnostics", "engine", "brakes", "tyres")
MAYBE = "The command may still have worked. Next: co volvo status"
REFUSED = {
    "UNABLE_TO_LOCK_DOOR_OPEN": "A door is open, so the car did not lock. co volvo status names it.",
    "VEHICLE_IN_SLEEP": "After a few days without a drive the car takes no commands until somebody starts it.",
    "NOT_ALLOWED_PRIVACY_ENABLED": "Privacy mode is on. Somebody has to turn it off in the car.",
    "NOT_ALLOWED_WRONG_USAGE_MODE": "The car takes no commands while somebody uses it.",
}
ADVICE = {
    401: "The VCC API key or the sign-in is wrong. Next: co env set VOLVO_API_KEY <key> --secret, or co volvo connect",
    403: "Your Volvo application or this sign-in lacks a permission; the guide lists them. Next: co volvo connect",
    429: "The limit is 100 requests a minute and 10,000 a day; one status takes 12. Next: co volvo status, a minute later",
    503: "The car is in use, asleep or out of reach. Next: co volvo status",
}

volvo_app = group(
    "volvo", "Volvo: battery or fuel, doors, windows and warnings; warm the car up, or lock it.",
    "at developer.volvocars.com, create and publish your own application, then save VOLVO_API_KEY (--secret), "
    "VOLVO_CLIENT_ID, VOLVO_CLIENT_SECRET (--secret) and VOLVO_REDIRECT_URI with co env set, and run co volvo connect. "
    "With several cars, save VOLVO_VIN too. Free, for cars in Europe, the Middle East, Africa and the Americas. "
    "Nothing here unlocks the car or starts its engine",
    "status", writes="Changes the car only with --yes.")
YES = typer.Option(False, "--yes", help="Do it; otherwise preview")


def _saved(name: str) -> Optional[str]:
    from ....environment import load_environment, setting

    load_environment()
    return setting(name)


def _json(url: str, **kwargs) -> dict:
    try:
        answer = request(url, **kwargs)
    except json.JSONDecodeError:
        answer = None  # a web page, not Volvo's API
    if not isinstance(answer, dict):
        raise ExperimentError("Volvo answered with something other than its JSON. Next: co volvo status, in a few minutes")
    return answer


def _token(form: dict, ended: str) -> dict:
    """Ask for tokens and save the next refresh token: Volvo accepts each one once."""
    try:
        answer = _json(f"{SIGN_IN}/token", method="POST", form=form,
                       auth=httpx.BasicAuth(key("VOLVO_CLIENT_ID"), key("VOLVO_CLIENT_SECRET")))
    except ExperimentError as error:
        said = {400: f"{ended} Next: co volvo connect", 401: "Volvo refused VOLVO_CLIENT_ID or VOLVO_CLIENT_SECRET. "
                "Next: co env set VOLVO_CLIENT_SECRET <secret> --secret"}.get(error.status)
        raise ExperimentError(said or str(error)) from None
    if not answer.get("refresh_token"):
        raise ExperimentError("Volvo returned no sign-in that can be renewed. Next: co volvo connect")
    put(global_config_dir(), "VOLVO_REFRESH_TOKEN", answer["refresh_token"])
    return answer


def _renew() -> dict:
    refresh = _saved("VOLVO_REFRESH_TOKEN")
    if not refresh:
        raise ExperimentError("Volvo is not connected. Next: co volvo connect")
    return _token({"grant_type": "refresh_token", "refresh_token": refresh},
                  "The Volvo sign-in has ended. It lasts an hour without use, or 90 days if Remember me was ticked.")


def _run(work, retry: bool = True):
    """work(token), with one token for all its requests."""
    return with_cached_token(cache_name("volvo", key("VOLVO_CLIENT_ID")), _renew, work, retry)


@volvo_app.command("connect", epilog="Example: co volvo connect  |  co volvo connect '<address>'")
def connect(address: Optional[str] = typer.Argument(
        None, help="The whole address your browser shows after you approve; omit to get the link")):
    """Print the link to sign in with your Volvo ID, then finish with the address you land on. Writes a sign-in that renews itself to the encrypted store."""
    client, back = key("VOLVO_CLIENT_ID"), key("VOLVO_REDIRECT_URI")
    if not address:
        verifier = secrets.token_urlsafe(64)
        put(global_config_dir(), "VOLVO_CODE_VERIFIER", verifier)
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode({"response_type": "code", "client_id": client, "redirect_uri": back, "scope": SCOPES,
                           "code_challenge": proof, "code_challenge_method": "S256"})
        print("Open this, tick Remember me (without it the sign-in ends after an hour of no use), approve, and copy "
              f"the whole address of the page you land on, even if that page is an error:\n{SIGN_IN}/auth?{query}\n"
              "Next: co volvo connect '<address>'")
        return
    code = parse_qs(urlparse(address).query).get("code")
    if not code:
        raise ExperimentError("That address has no code in it. Copy all of it, in quotes. Next: co volvo connect")
    _token({"grant_type": "authorization_code", "code": code[0], "redirect_uri": back,
            "code_verifier": _saved("VOLVO_CODE_VERIFIER") or ""}, "Volvo refused this address. Each works once, for a short time.")
    forget_token(cache_name("volvo", client))  # a token of the account that was connected before
    print("Volvo connected. Next: co volvo status")


def _ask(token: str, path: str, kind=dict, **kwargs):
    """One request, answered with what is inside Volvo's "data"."""
    try:
        answer = _json(f"{API}/{path}", token=token, headers={"vcc-api-key": key("VOLVO_API_KEY")}, **kwargs)
    except ExperimentError as error:
        said = f"{str(error).splitlines()[0]}\n{ADVICE[error.status]}" if error.status in ADVICE else str(error)
        raise ExperimentError(said, status=error.status) from None
    data = answer.get("data", answer) or kind()
    if not isinstance(data, kind):
        raise ExperimentError(f"Volvo's answer has an unknown shape. Write to {CONTACT}. Next: co volvo status")
    return data


def _car(token: str) -> str:
    """The path of the car in VOLVO_VIN, or of the only one on the account."""
    vin = _saved("VOLVO_VIN")
    cars = [vin.upper()] if vin else [car["vin"] for car in _ask(token, CARS, list)]
    if len(cars) != 1:
        raise ExperimentError(f"This Volvo ID has several cars: {', '.join(cars)}. Next: co env set VOLVO_VIN <vin>" if cars
                              else "This Volvo ID has no car. Use the one of the Volvo Cars app. Next: co volvo connect")
    return segment(cars[0])


def _value(fields: dict, name: str, unit: bool = False):
    """One reading, or None when the car did not send it, which Volvo marks in more than one way."""
    field = fields.get(name) or {}
    if field.get("status") == "ERROR" or field.get("value") in (None, "UNSPECIFIED"):
        return None
    return f"{field['value']} {field.get('unit') or ''}".strip() if unit else field["value"]


def _as_of(fields: dict) -> Optional[str]:
    """When the car last sent the oldest of these readings."""
    return min(filter(None, (one.get("timestamp") or one.get("updatedAt") for one in fields.values())), default=None)


def _summary(parts: dict) -> dict:
    energy, trips, body = parts["energy"], parts["statistics"], {**parts["doors"], **parts["windows"]}
    lock = _value(body, "centralLock")
    return {
        "battery_percent": _value(energy, "batteryChargeLevel"), "charging": _value(energy, "chargingStatus"),
        "battery_as_of": _as_of(energy), "fuel": _value(parts["fuel"], "fuelAmount", unit=True),
        "range": {"electricRange": _value(energy, "electricRange", unit=True),
                  **{name: _value(trips, name, unit=True) for name in trips if name.startswith("distanceToEmpty")}},
        "locked": None if lock is None else lock == "LOCKED",
        "not_closed": {name: _value(body, name) or "UNKNOWN" for name in body
                       if name != "centralLock" and _value(body, name) != "CLOSED"},
        "locked_and_closed_as_of": _as_of(body),
        "warnings": {f"{part}.{name}": value for part in WARNINGS for name in parts[part]
                     if (name.endswith("Warning") or part == "tyres")
                     and (value := _value(parts[part], name)) not in (None, "NO_WARNING")},
    }


@volvo_app.command("status", epilog="Example: co volvo status")
def status():
    """Read battery or fuel, range, lock, open doors and windows, and warnings, as the car last sent them; as_of says when. Read-only."""
    def read(token):
        car, parts, missing = _car(token), {}, []
        for part in ("doors", "windows", "fuel", "statistics", "command-accessibility", "energy", *WARNINGS):
            path = f"energy/v2/vehicles/{car}/state" if part == "energy" else f"{CARS}/{car}/{part}"
            try:
                parts[part] = _ask(token, path)
            except ExperimentError as error:
                if error.status not in (403, 404):  # this car, or this sign-in, does not have it
                    raise
                parts[part] = {}
                missing.append(f"{part}: HTTP {error.status}")
        return car, parts, missing

    car, parts, missing = _run(read)
    if not any(parts.values()):
        raise ExperimentError(f"Volvo reports nothing about {car}. Next: co env set VOLVO_VIN <vin>, or co volvo connect")
    ready = parts["command-accessibility"].get("availabilityStatus") or {}
    emit({"vin": car, **_summary(parts), "takes_commands": ready.get("value"),
          "why_not": ready.get("unavailableReason"), "not_reported": missing})


def _send(token: str, car: str, command: str) -> str:
    try:
        answer = _ask(token, f"{CARS}/{car}/commands/{command}", method="POST", body={}, timeout=90)
    except (httpx.HTTPError, ExperimentError) as error:
        if getattr(error, "status", None) not in (None, 500, 502, 504):  # refused before it reached the car
            raise
        raise ExperimentError(f"Volvo gave no clear answer. {MAYBE}") from None
    said = str(answer.get("invokeStatus")).replace("CAR_IN_SLEEP_MODE", "VEHICLE_IN_SLEEP")
    if said in REFUSED:
        raise ExperimentError(f"Not done: {said}. {REFUSED[said]} Next: co volvo status")
    if said not in ("COMPLETED", "SUCCESS", "DELIVERED", "SENT", "WAITING", "RUNNING"):
        raise ExperimentError(f"Volvo said {said}: {answer.get('message') or 'no reason given'}. {MAYBE}")
    return said


def _command(command: str) -> dict:
    """Check that this car offers the command, and send it once."""
    def offered(token):
        car = _car(token)
        return car, [one["command"] for one in _ask(token, f"{CARS}/{car}/commands", list)]

    car, commands = _run(offered)
    if command.upper().replace("-", "_") not in commands:
        raise ExperimentError(f"This car does not offer {command}, only {', '.join(commands).lower() or 'nothing'}. Next: co volvo status")
    return {"vin": car, "command": command, "volvo_said": _run(lambda token: _send(token, car, command), retry=False)}


@volvo_app.command("climate", epilog="Example: co volvo climate start --yes")
def climate(action: Literal["start", "stop"] = typer.Argument(..., help="start or stop"), yes: bool = YES):
    """Start or stop warming up or cooling the car, at the temperature set in it. Changes the car only with --yes; otherwise previews. Undo a start with co volvo climate stop."""
    note = ("This uses the car's battery or fuel. Some models heat by burning fuel: never in a closed garage."
            if action == "start" else "A person, a child or a pet may be in the car, relying on it.")
    if mutation(yes, f"{action.capitalize()} the climate", {"car": _saved("VOLVO_VIN") or "your only car"}, note=note):
        emit({**_command(f"climatization-{action}"), "note": "Volvo's API does not say whether the climate runs, so this "
              "cannot be read back. The Volvo Cars app shows it."})


@volvo_app.command("lock", epilog="Example: co volvo lock --yes")
def lock(yes: bool = YES):
    """Lock the car. Changes the car only with --yes, then reads the lock back; otherwise previews. Nothing here unlocks it: use the key or the Volvo Cars app."""
    if not mutation(yes, "Lock the car", {"car": _saved("VOLVO_VIN") or "your only car"},
                    note="Nothing here can unlock it again. Check that no one is inside."):
        return
    done = _command("lock")
    time.sleep(5)
    try:
        central = _run(lambda token: _ask(token, f"{CARS}/{done['vin']}/doors")).get("centralLock") or {}
    except (httpx.HTTPError, ExperimentError):
        raise ExperimentError(f"Volvo took the command ({done['volvo_said']}); reading the lock back failed. Next: co volvo status") from None
    emit({**done, "locked": central.get("value") == "LOCKED", "as_of": central.get("timestamp")})
    if central.get("value") != "LOCKED":
        typer.echo("The car took the command and does not show it locked yet. Next: co volvo status", err=True)

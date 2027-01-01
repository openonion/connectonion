"""co bmw (#4205): what your own BMW or MINI last reported, through BMW CarData. Read-only: CarData takes no commands.

BMW answers 50 requests a day for each account, so an answer is kept on this computer and asked for again only on
--refresh.
"""

import base64
import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import Optional

import typer

from ....environment import global_config_dir
from ....secret_store import put
from .api import (ExperimentError, _save_token_cache, cache_name, emit, forget_token, group, key, request, segment,
                  with_cached_token)

API = "https://api-cardata.bmwgroup.com/customers"
SIGN_IN = "https://customer.bmwgroup.com/gcdm/oauth"
CONTAINER = "co bmw 1"  # a new name when READINGS changes: BMW cannot change a container
# BMW's names, from its telematics data catalogue. One name that the catalogue lacks makes BMW refuse them all.
READINGS = {
    "battery": "vehicle.drivetrain.batteryManagement.header",
    "charge_target": "vehicle.powertrain.electric.battery.stateOfCharge.target",
    "charging": "vehicle.drivetrain.electricEngine.charging.status",
    "electric_range": "vehicle.drivetrain.electricEngine.kombiRemainingElectricRange",
    "fuel": "vehicle.drivetrain.fuelSystem.remainingFuel",
    "fuel_level": "vehicle.drivetrain.fuelSystem.level",
    "total_range": "vehicle.drivetrain.lastRemainingRange",
    "mileage": "vehicle.vehicle.travelledDistance",
    "next_service": "vehicle.status.serviceDistance.next",
    "next_inspection": "vehicle.status.serviceTime.inspectionDateLegal",
    "lock": "vehicle.cabin.door.lock.status",
    "front_left_door_open": "vehicle.cabin.door.row1.driver.isOpen",
    "front_right_door_open": "vehicle.cabin.door.row1.passenger.isOpen",
    "rear_left_door_open": "vehicle.cabin.door.row2.driver.isOpen",
    "rear_right_door_open": "vehicle.cabin.door.row2.passenger.isOpen",
    "boot_open": "vehicle.body.trunk.isOpen",
    "bonnet_open": "vehicle.body.hood.isOpen",
    "front_left_window": "vehicle.cabin.window.row1.driver.status",
    "front_right_window": "vehicle.cabin.window.row1.passenger.status",
    "rear_left_window": "vehicle.cabin.window.row2.driver.status",
    "rear_right_window": "vehicle.cabin.window.row2.passenger.status",
    "sunroof": "vehicle.cabin.sunroof.status",
}
# BMW's own words for an error, and what to do about it.
GONE = "The list of readings kept at BMW was deleted. The next refresh makes a new one. Next: co bmw status --refresh"
ADVICE = {
    "No permission for specified containerId": GONE, "Container already set for deletion": GONE,
    "API rate limit reached": "Today's 50 requests are used up, by every tool on this BMW account together. It starts "
                              "again at 00:00 UTC. The last saved answer, next: co bmw status",
    "Token-scope is not CarData": "Subscribe your client ID to CarData API in the BMW or MINI portal, and then sign in "
                                  "again. Next: co bmw connect",
    "No permission for specified VIN": "BMW gives data only to the car's main user, for a car with an active SIM card "
                                       "in a supported country. Next: co bmw cars --refresh",
    "Maximum number of containers reached": "BMW keeps 10 lists of readings for an account, and this needs one. Delete "
                                            "one with the tool that made it. Next: co bmw status --refresh",
}

bmw_app = group(
    "bmw", "BMW and MINI: battery or fuel, range, mileage, doors and next service, as your own car last reported them.",
    "in the My BMW or MINI portal, open BMW CarData, create a client ID and subscribe it to CarData API; save it with "
    "co env set BMW_CLIENT_ID <id>, then run co bmw connect. For cars in the European Economic Area, the UK and "
    "Switzerland, MINI only in the EU. BMW answers 50 requests a day, so co keeps the last answer",
    "status", writes="Read-only: it cannot lock, start or warm up the car.")
REFRESH = typer.Option(False, "--refresh", help="Ask BMW again, which uses one of the day's 50 requests")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _kept() -> dict:
    """What BMW said before, on this computer, for this client ID."""
    try:
        kept = json.loads((global_config_dir() / "bmw.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    return kept if kept.get("account") == cache_name("bmw", key("BMW_CLIENT_ID")) else {}


def _keep(kept: dict, **more) -> dict:
    kept = {**kept, "account": cache_name("bmw", key("BMW_CLIENT_ID")), **more}
    _save_token_cache(global_config_dir() / "bmw.json", kept)  # only this user can read it
    return kept


def _sign_in(path: str, form: dict) -> dict:
    return request(f"{SIGN_IN}/{path}", method="POST", form={"client_id": key("BMW_CLIENT_ID"), **form})


def _renew() -> dict:
    try:
        answer = _sign_in("token", {"grant_type": "refresh_token", "refresh_token": key("BMW_REFRESH_TOKEN")})
    except ExperimentError as error:
        if error.status is None:
            raise ExperimentError("BMW is not connected. Next: co bmw connect") from None
        if error.status in (400, 401, 403):
            raise ExperimentError("The BMW sign-in has ended: it lasts two weeks without a request. "
                                  "Next: co bmw connect") from None
        raise
    put(global_config_dir(), "BMW_REFRESH_TOKEN", answer["refresh_token"])
    return answer


def _ask(path: str, **kwargs):
    """One of the day's 50 requests."""
    def send(token):
        return request(f"{API}/{path}", token=token, headers={"x-version": "v1"}, **kwargs)

    try:
        return with_cached_token(cache_name("bmw", key("BMW_CLIENT_ID")), _renew, send, retry=True)
    except json.JSONDecodeError:
        raise ExperimentError("BMW answered with something other than its JSON. Next: co bmw status, for the saved "
                              "answer") from None
    except ExperimentError as error:
        said = next((words for words in ADVICE if words in str(error)), None)
        if not said:
            raise
        raise ExperimentError(f"BMW said: {said}. {ADVICE[said]}", status=error.status) from None


@bmw_app.command("connect", epilog="Example: co bmw connect  |  co bmw connect --finish")
def connect(finish: bool = typer.Option(False, "--finish", help="After approving on BMW's page, save the sign-in")):
    """Print a link to approve on BMW's page, then save the sign-in with --finish. Writes it to the encrypted store; it renews itself."""
    if not finish:
        verifier = secrets.token_urlsafe(64)
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        try:
            code = _sign_in("device/code", {
                "response_type": "device_code", "scope": "authenticate_user openid cardata:api:read",
                "code_challenge": proof, "code_challenge_method": "S256"})
        except ExperimentError as error:
            if error.status not in (400, 401, 403):
                raise
            raise ExperimentError("BMW refused BMW_CLIENT_ID. Check it in the portal, and that it is subscribed to CarData "
                                  "API there. Next: co env set BMW_CLIENT_ID <id>") from None
        put(global_config_dir(), "BMW_DEVICE_CODE", f"{verifier} {code['device_code']}")
        print(f"Open {code['verification_uri']}?user_code={code['user_code']} and approve with your BMW or MINI "
              f"account. The code is {code['user_code']}, good for {code['expires_in'] // 60} minutes.\n"
              "Next: co bmw connect --finish")
        return
    try:
        verifier, device = key("BMW_DEVICE_CODE").split(" ", 1)
        answer = _sign_in("token", {"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                    "device_code": device, "code_verifier": verifier})
    except ExperimentError as error:
        if "not yet completed" in str(error):
            raise ExperimentError("Nobody has approved yet. Approve on BMW's page. Next: co bmw connect --finish") from None
        if error.status not in (None, 400, 401, 403):
            raise
        raise ExperimentError("BMW did not sign you in: there is no code, it is too old, or the approval was declined. "
                              "Next: co bmw connect") from None
    put(global_config_dir(), "BMW_REFRESH_TOKEN", answer["refresh_token"])
    forget_token(cache_name("bmw", key("BMW_CLIENT_ID")))
    print("BMW connected. Next: co bmw status")


def _cars(kept: dict, refresh: bool) -> dict:
    if refresh or "cars" not in kept:
        found = _ask("vehicles/mappings")
        kept = _keep(kept, cars=found if isinstance(found, list) else [found], cars_asked=_now().isoformat())
    return kept


@bmw_app.command("cars", epilog="Example: co bmw cars")
def cars(refresh: bool = REFRESH):
    """List the cars on your BMW or MINI account, from the saved answer when there is one. Read-only. BMW gives data only for those where you are the PRIMARY user."""
    kept = _cars(_kept(), refresh)
    emit({"cars": [{"vin": car.get("vin"), "you_are": car.get("mappingType")} for car in kept["cars"]],
          "asked_bmw": kept["cars_asked"]})


def _vin(kept: dict) -> str:
    """The car in BMW_VIN, or the only one that this account is the main user of."""
    from ....environment import setting

    chosen = setting("BMW_VIN")
    if chosen:
        return chosen.upper()
    mine = [car["vin"] for car in kept["cars"] if car.get("mappingType") == "PRIMARY"]
    if len(mine) == 1:
        return mine[0]
    raise ExperimentError(f"This account is the main user of {len(mine)} cars{': ' if mine else ''}{', '.join(mine)}. "
                          + ("Next: co env set BMW_VIN <vin>" if mine else "BMW gives data only to the main user. "
                             "Next: co bmw cars --refresh"))


def _container(kept: dict) -> dict:
    """BMW wants the readings listed in a container first. Find ours, or create it."""
    if "container" in kept:
        return kept
    ours = [one["containerId"] for one in _ask("containers").get("containers") or []
            if one.get("name") == CONTAINER and one.get("state") == "ACTIVE"]
    made = ours or [_ask("containers", method="POST", body={
        "name": CONTAINER, "purpose": "co bmw status", "technicalDescriptors": list(READINGS.values())})["containerId"]]
    return _keep(kept, container=made[0])


@bmw_app.command("status", epilog="Example: co bmw status  |  co bmw status --refresh")
def status(refresh: bool = REFRESH):
    """Read battery or fuel, range, mileage, lock, doors, windows and next service. Prints the saved answer and its age; asks BMW only on --refresh or the first time. Read-only."""
    kept = _cars(_kept(), False)
    vin = _vin(kept)
    if refresh or vin not in kept.get("answers", {}):
        kept = _container(kept)
        try:
            found = _ask(f"vehicles/{segment(vin)}/telematicData", params={"containerId": kept["container"]})
        except ExperimentError as error:
            if GONE in str(error):
                kept.pop("container")
                _keep(kept)
            raise
        answers = {**kept.get("answers", {}), vin: {"asked": _now().isoformat(), "data": found.get("telematicData") or {}}}
        kept = _keep(kept, answers=answers)
    answer = kept["answers"][vin]
    said = {name: answer["data"].get(technical) or {} for name, technical in READINGS.items()}
    known = {name: one for name, one in said.items() if one.get("value") not in (None, "", "INVALID", "-NA-", "UNKNOWN")}
    age = round((_now() - datetime.fromisoformat(answer["asked"])).total_seconds() / 60)
    emit({"vin": vin, "asked_bmw": answer["asked"], "minutes_ago": age,
          **{name: {"value": one["value"], **({"unit": one["unit"]} if one.get("unit") else {}),
                    "as_of": one.get("timestamp")} for name, one in known.items()},
          "not_reported": [name for name in said if name not in known]})
    if not known:
        typer.echo("BMW has none of these readings for this car. The car sends them while it is used.", err=True)
    elif age > 5:
        typer.echo(f"This is BMW's answer from {age} minutes ago. For a new one, next: co bmw status --refresh", err=True)

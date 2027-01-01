"""Samsung and other SmartThings appliances, through SmartThings' own command line, version 3 (#4340).

smartthings owns the sign-in and the API; each command here is one or a few calls to it.
Fields follow Samsung's published capability reference.
"""

import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

smartthings_app = group(
    "smartthings",
    "Samsung SmartThings: what an appliance is doing, wait until a wash is over, set a temperature.",
    "SmartThings' own command line: brew install smartthingscommunity/smartthings/smartthings, or "
    "npm install -g @smartthings/cli (Node 24.22.1+); then smartthings devices once, which opens Samsung's sign-in in a "
    "browser. Price: Samsung says this command line is free; its plan for apps, such as Home "
    "Assistant's integration, costs 4.99 US dollars a month and is sold in nine countries only",
    "wait washer",
)

DEVICE = typer.Argument(..., help="Name or id from co smartthings devices, e.g. washer")
SECONDS = 45
SIGN_IN = "Next: smartthings devices (sign in with the Samsung account in the browser it opens, then repeat this)"
PROGRAMMES = tuple(f"{one}OperatingState" for one in ("washer", "dryer", "dishwasher", "oven"))
RUNNING = {"run", "running", "pause", "paused"}
OVER = {"finish", "finished", "wrinklePrevent"}  # The last one tumbles finished laundry now and then.
SETPOINT = "thermostatCoolingSetpoint"


class Unreachable(ExperimentError):
    """This call brought nothing; the same call may work in a minute."""


def _smartthings(*args: str) -> str:
    program = shutil.which("smartthings")
    if not program:
        raise ExperimentError("SmartThings' command line is not installed. Next: npm install -g @smartthings/cli "
                              "(Node 24.22.1+), or brew install smartthingscommunity/smartthings/smartthings")
    try:
        done = subprocess.run([program, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=SECONDS,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as late:
        said = late.stderr or b""
        if "Logging In" in (said if isinstance(said, str) else said.decode("utf-8", "replace")):
            raise ExperimentError(f"SmartThings is not signed in on this computer. {SIGN_IN}") from None
        raise Unreachable(f"No answer from SmartThings in {SECONDS} seconds. Next: smartthings devices") from None
    if done.returncode:
        raise _refusal(done.stderr or done.stdout)
    return done.stdout


def _refusal(said: str) -> ExperimentError:
    """SmartThings' own reason in one line, with the step that fits it."""
    status = re.search(r"failed with status (\d+)", said)
    reason = re.search(r'"message": "([^"]+)"', said)
    line = f"SmartThings refused: {status[1]} {reason[1] if reason else ''}".strip() if status else (
        "SmartThings' command line stopped: " + (said.strip().splitlines() or ["no reason given"])[0][:200])
    code = status[1] if status else ""
    if code in ("401", "403", "402"):
        step = ("Next: smartthings logout, then smartthings devices to sign in again. If it stays, see what Samsung asks "
                "a paid plan for: https://developer.smartthings.com/smartthingsapi")
        return ExperimentError(f"{line}. {step}")
    if code == "429" or code.startswith("5") or not status:
        return Unreachable(f"{line}. Next: wait a minute, then smartthings devices")
    return ExperimentError(f"{line}. Next: co smartthings devices")


def _read(*args: str):
    said = _smartthings(*args, "--json")
    try:
        return json.loads(said)
    except ValueError:
        raise Unreachable("SmartThings' command line printed something other than JSON. "
                          "Next: smartthings --version (3 or later is needed)") from None


def _slug(name: str) -> str:
    return re.sub(r"[\W_]+", "-", name.lower()).strip("-")


def _devices() -> list:
    found = _read("devices", "--health")
    return [{"name": _slug(one.get("label") or one.get("name") or ""), "id": one["deviceId"],
             "kind": next((kind.get("name") for part in one.get("components") or [] for kind in part.get("categories") or []), None),
             "online": (one.get("healthState") or {}).get("state")}
            for one in (found if isinstance(found, list) else [])
            if isinstance(one, dict) and re.fullmatch(r"[0-9a-fA-F-]{32,36}", str(one.get("deviceId")))]


def _find(wanted: str) -> dict:
    found = _devices()
    named = [one for one in found if wanted == one["id"] or _slug(wanted) == one["name"]]
    if len(named) != 1:
        names = ", ".join(f"{one['name']} ({one['id']})" for one in found) or "none"
        raise ExperimentError(f"{len(named) or 'No'} devices are called {wanted}. There are: {names}. Next: co smartthings devices")
    return named[0]


def _state(device: dict) -> dict:
    """{part: {capability: {attribute: {"value": .., "unit": ..}}}}, without what the device never reported."""
    said = _read("devices:status", device["id"])
    parts = said.get("components") if isinstance(said, dict) else None
    if not isinstance(parts, dict):
        raise Unreachable("SmartThings answered without a state. Next: co smartthings devices")
    known = {}
    for part, capabilities in parts.items():
        for capability, attributes in (capabilities.items() if isinstance(capabilities, dict) else ()):
            for name, one in (attributes.items() if isinstance(attributes, dict) else ()):
                if isinstance(one, dict) and one.get("value") is not None:
                    known.setdefault(part, {}).setdefault(capability, {})[name] = one
    return known


def _minutes_left(completion) -> Optional[int]:
    try:
        end = datetime.fromisoformat(str(completion).replace("Z", "+00:00"))
        return max(0, round((end - datetime.now(timezone.utc)).total_seconds() / 60))
    except (ValueError, TypeError):
        return None


def _programmes(state: dict) -> list:
    """Every washer, dryer, dishwasher and oven programme in this machine, and whether it is still going."""
    found = []
    for part, capabilities in state.items():
        for name in PROGRAMMES:
            said = {key: one["value"] for key, one in capabilities.get(name, {}).items()}
            if "machineState" not in said:
                continue
            step = said.get(name.replace("OperatingState", "JobState"))
            going = said["machineState"] in RUNNING and step not in OVER
            found.append({"part": part, "machine": said["machineState"], "step": step, "running": going,
                          "minutes_left": _minutes_left(said.get("completionTime")) if going else None})
    return found


@smartthings_app.command("devices", epilog="Example: co smartthings devices")
def devices():
    """List the devices in your SmartThings account: name, id, kind, and whether each is online. Read-only."""
    emit(_devices())


@smartthings_app.command("status", epilog="Example: co smartthings status washer")
def status(device: str = DEVICE, all: bool = typer.Option(False, "--all", help="Also Samsung's own extra fields")):
    """Read one device: a programme's step and the minutes left, then the standard fields with their units. Read-only."""
    one = _find(device)
    state = _state(one)
    kept, hidden = {}, 0
    for part, capabilities in state.items():
        for name, attributes in capabilities.items():
            if "." in name and not all:  # samsungce.*, custom.*: a washer has dozens, and no published reference
                hidden += 1
                continue
            for key, said in attributes.items():
                kept.setdefault(part, {})[f"{name}.{key}"] = f"{said['value']} {said['unit']}" if said.get("unit") else said["value"]
    more = {"left_out": f"{hidden} groups of Samsung's own fields; --all shows them"} if hidden else {}
    emit({**one, "programme": _programmes(state), "state": kept, **more})


@smartthings_app.command("wait", epilog="Example: co smartthings wait washer")
def wait(device: str = DEVICE, minutes: int = typer.Option(360, min=1, max=1440, help="Longest wait before giving up")):
    """Runs until the programme of a washer, dryer, dishwasher or oven is over. Read-only: asks every 4 minutes, near the end every minute."""
    one = _find(device)
    begun, until, missed = _programmes(_state(one)), time.monotonic() + minutes * 60, 0
    if not any(part["running"] for part in begun):
        now = ", ".join(f"{part['machine']} ({part['step']})" for part in begun) or "it reports no programme"
        raise ExperimentError(f"{one['name']} is not running: {now}. Next: start it, then co smartthings wait {one['name']}")
    now = begun
    while any(part["running"] for part in now):
        left = max((part["minutes_left"] or 0 for part in now if part["running"]), default=0)
        if time.monotonic() >= until:
            raise ExperimentError(f"{one['name']} still runs after {minutes} minutes, about {left} left. "
                                  f"Next: co smartthings wait {one['name']}")
        time.sleep(min(240 if left > 5 else 60, max(1, until - time.monotonic())))
        try:
            now, missed = _programmes(_state(one)) or now, 0
        except Unreachable:  # one lost answer does not end a two-hour wait
            missed += 1
            if missed == 5:
                raise
    emit({**one, "over": True, "programme": now})


def _setpoint(one: dict, part: Optional[str]) -> tuple:
    """(part, its target temperature now, unit, lowest, highest) of the one part that has a target."""
    parts = {name: said[SETPOINT] for name, said in _state(one).items()
             if "coolingSetpoint" in said.get(SETPOINT, {}) and part in (None, name) and re.fullmatch(r"[\w-]+", name)}
    if not parts:
        raise ExperimentError(f"{one['name']} has no target temperature{f' for {part}' if part else ''}. "
                              f"Next: co smartthings status {one['name']}")
    if len(parts) > 1:
        raise ExperimentError(f"{one['name']} has several: {', '.join(parts)}. Next: add --part {next(iter(parts))}")
    (part, said), = parts.items()
    allowed = said.get("coolingSetpointRange", {}).get("value")
    allowed = allowed if isinstance(allowed, dict) else {}
    now = said["coolingSetpoint"]  # -460 to 10000 is what Samsung's reference allows when the device names no range
    return part, now["value"], now.get("unit") or "", allowed.get("minimum", -460), allowed.get("maximum", 10000)


@smartthings_app.command("set", epilog="Example: co smartthings set bedroom-ac --temperature 24 --yes")
def set_temperature(
    device: str = DEVICE,
    temperature: float = typer.Option(..., help="Target temperature, in the unit the device uses"),
    part: Optional[str] = typer.Option(None, help="Which part of a fridge, e.g. cooler or freezer"),
    yes: bool = typer.Option(False, help="Change it; otherwise preview"),
):
    """Changes the target temperature of an air conditioner or a fridge. Previews first; acts only with --yes."""
    one = _find(device)
    part, now, unit, lowest, highest = _setpoint(one, part)
    if not lowest <= temperature <= highest:
        raise ExperimentError(f"{one['name']} takes {lowest} to {highest} {unit}, and is at {now}. "
                              f"Next: co smartthings set {one['name']} --part {part} --temperature {now}")
    wanted = int(temperature) if temperature == int(temperature) else temperature
    if mutation(yes, "Set the target temperature", {"from": f"{now} {unit}", "to": f"{wanted} {unit}"}, {**one, "part": part},
                f"Changes the target at once and switches nothing on. To go back: --temperature {now}"):
        try:
            _smartthings("devices:commands", one["id"], f"{part}:{SETPOINT}:setCoolingSetpoint({wanted})")
        except Unreachable:
            pass  # it may have arrived all the same: the device knows
        emit(_confirmed(one, part, wanted, unit))


def _confirmed(one: dict, part: str, wanted, unit: str) -> dict:
    """SmartThings says yes before the device does, so ask the device."""
    now = None
    for _ in range(4):
        time.sleep(3)
        try:
            now = _state(one)[part][SETPOINT]["coolingSetpoint"]["value"]
        except (ExperimentError, KeyError):  # whatever it is, the command is already out
            continue
        if now == wanted:
            return {**one, "part": part, "temperature": f"{now} {unit}", "confirmed": True}
    return {**one, "part": part, "temperature": f"{now} {unit}" if now is not None else None, "confirmed": False,
            "note": f"The device has not shown {wanted}, so it may not have changed. "
                    f"Next: co smartthings status {one['name']}"}

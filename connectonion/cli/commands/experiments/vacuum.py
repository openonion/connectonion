"""Robot vacuums (#4355): start, pause, stop and dock one, through Ecovacs's own service or Home Assistant."""

import shlex
import time
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, own_server, request
from .hass import hass

vacuum_app = group(
    "vacuum",
    "Robot vacuum: see what it is doing, start it, pause it, stop it, send it to its dock.",
    "an Ecovacs robot needs ECOVACS_AK, the access key you make at open.ecovacs.com, saved with co env set --secret "
    "(mainland China: make it at open.ecovacs.cn, and also co env set ECOVACS_PORTAL_URL https://open.ecovacs.cn). A "
    "robot of any make in Home Assistant needs HASS_URL and HASS_TOKEN, as for co hass",
    "status",
    writes="Read-only, except start, pause, stop and dock. start and dock preview until --yes. pause and stop act at once.",
)

PORTAL = "https://open.ecovacs.com"
# Per action: Ecovacs's command, Home Assistant's service and the feature bit it needs, and the states that show it worked.
ACTIONS = {
    "start": ({"cmd": "Clean", "data": {"act": "s", "type": "auto", "workMode": 0}}, "start", 8192, {"cleaning"}),
    "pause": ({"cmd": "Clean", "data": {"act": "p"}}, "pause", 4, {"paused"}),
    "stop": ({"cmd": "Clean", "data": {"act": "h"}}, "stop", 8, {"idle", "docked"}),
    "dock": ({"cmd": "Charge", "data": {"act": "go"}}, "return_to_base", 16, {"returning", "docked"}),
}
# Ecovacs has another command where the robot is already on its way: go on after a pause, or halt the drive to the dock.
FROM_HERE = {("start", "paused"): {"cmd": "Clean", "data": {"act": "r"}},
             ("stop", "returning"): {"cmd": "Charge", "data": {"act": "stopGo"}}}
# https://github.com/ecovacs-ai/ecovacs-skills-deebot-control/blob/main/references/api.md
ERRNO = {4504: "it refused the access key", 5009: "this model does not know the command", 10000: "its battery is low",
         10004: "it is offline or switched off", 10005: "it is stuck, lifted or has no dustbin",
         10006: "it reports a fault inside"}
NOTE = ("It sets off through the whole home at once and is loud. It goes on by itself when this computer is off, until "
        "it has finished. co vacuum stop ends it, co vacuum dock sends it back.")
ROBOT = typer.Argument(None, help="Robot from co vacuum list; not needed when there is only one")
CHECKS, PAUSE = 6, 2.0  # seconds a robot may take to report what it was told


def _setting(name: str) -> Optional[str]:
    from ....environment import load_environment, setting

    load_environment()
    return setting(name)


def _ecovacs(path: str, **kwargs):
    """One answer from Ecovacs's gateway, which reports most failures inside an HTTP 200."""
    address = own_server("ECOVACS_PORTAL_URL") if _setting("ECOVACS_PORTAL_URL") else PORTAL
    try:
        answer = request(f"{address}/robot/skill/{path}", **kwargs)
    except httpx.ConnectError:
        raise ExperimentError("Ecovacs is not answering, and nothing was sent. A robot that is cleaning goes on; the "
                              "button on it stops it too. Next: co vacuum list") from None
    except ValueError as error:
        if isinstance(error, ExperimentError):
            raise
        answer = None
    if not isinstance(answer, dict) or "code" not in answer:
        raise ExperimentError(f"{address} answered, but not as Ecovacs's service. "
                              f"Next: co env set ECOVACS_PORTAL_URL {PORTAL}")
    if answer["code"] != 0:
        raise ExperimentError(f"Ecovacs refused: {answer.get('msg')} (code {answer['code']}). The key must come from the "
                              "portal of your account's region, open.ecovacs.com or open.ecovacs.cn. "
                              "Next: co vacuum --help")
    return answer.get("data")


def _tell(robot: dict, command: dict) -> dict:
    """Send one command to an Ecovacs robot and return what the robot itself answered."""
    body = {"ak": key("ECOVACS_AK"), "nickName": robot["robot"], "ctl": command}
    told = _ecovacs("ctl", method="POST", body=body, timeout=45)
    while inner := next((told[name] for name in ("ctl", "data", "resp", "body")
                         if isinstance(told, dict) and isinstance(told.get(name), dict)), None):
        told = inner  # what the robot said sits one to three levels deep
    told = told if isinstance(told, dict) else {}
    code = told.get("errno") or told.get("code")
    if told.get("ret") == "fail" or code:
        why = ERRNO.get(code) or told.get("error") or "no reason given"
        raise ExperimentError(f"{robot['robot']} did not do it: {why} (errno {code}). Next: co vacuum status")
    return told


def _ecovacs_state(told: dict) -> str:
    """One word for either shape that Ecovacs documents: cleanSt and chargeSt, or robotState and stationState."""
    clean, charge = told.get("cleanSt"), told.get("chargeSt")
    if clean is None:
        robot, station = (told.get(name) or {} for name in ("robotState", "stationState"))
        paused = robot.get("state") == "cleaning" and told.get("paused")
        going = robot.get("state") == "idle" and station.get("state") == "goCharging"
        return "paused" if paused else "returning" if going else robot.get("state") or "unknown"
    if clean == "h":
        return {"g": "returning", "sc": "docked", "wc": "docked", "charging": "docked"}.get(charge, "idle")
    return {"s": "cleaning", "p": "paused"}.get(clean, clean)


def _in_ecovacs() -> list:
    rows = _ecovacs("deviceList", params={"ak": key("ECOVACS_AK")}) or []
    names = [[one[field] for field in ("nick", "deviceName", "name") if one.get(field)] for one in rows]
    return [{"robot": name[0], "name": name[-1], "through": "ecovacs",
             "state": {0: "offline", 1: "online"}.get(one.get("status"), "unknown")} for one, name in zip(rows, names) if name]


def _in_hass() -> list:
    """"features" says what Home Assistant lets each robot do."""
    return [{"robot": one["entity_id"], "name": one["attributes"].get("friendly_name") or one["entity_id"],
             "through": "hass", "state": one["state"], "features": one["attributes"].get("supported_features", 0)}
            for one in hass("states") if one["entity_id"].startswith("vacuum.")]


def _robots() -> list:
    """Every robot of the services that are set up. One service being down must not hide the other's robots."""
    found, problems = [], []
    for name, read in (("ECOVACS_AK", _in_ecovacs), ("HASS_URL", _in_hass)):
        if _setting(name):
            try:
                found += read()
            except (ExperimentError, httpx.HTTPError) as error:
                problems.append(error)
    if not found:
        raise problems[0] if problems else ExperimentError(
            "No robot vacuum found. Next: co env set ECOVACS_AK <key> --secret for an Ecovacs robot, HASS_URL and "
            "HASS_TOKEN for one in Home Assistant (co hass --help), or add the robot in its maker's app")
    for problem in problems:
        typer.echo(f"Shown without one service: {problem}", err=True)
    return found


def _pick(wanted: Optional[str]) -> dict:
    robots = _robots()
    hits = [one for one in robots if not wanted or wanted.lower() in (one["robot"].lower(), one["name"].lower())]
    if len(hits) != 1:
        known = ", ".join(one["robot"] for one in robots)
        raise ExperimentError(f"{f'No single robot is called {wanted}' if wanted else 'There are several robots'}. "
                              f"Next: name one of these: {known}")
    robot = hits[0]
    alike = [one["robot"] for one in robots if one is not robot and one["through"] == "ecovacs"
             and any(robot["robot"].lower() in one[field].lower() for field in ("robot", "name"))]
    if robot["through"] == "ecovacs" and alike:
        raise ExperimentError(f"Ecovacs looks for part of a name, so {robot['robot']} could also move {alike[0]}. "
                              f"Next: give {robot['robot']} a name of its own in the Ecovacs app")
    return robot


def _status(robot: dict) -> dict:
    seen = {"robot": robot["robot"], "through": robot["through"]}
    if robot["through"] == "ecovacs":
        told = _tell(robot, {"cmd": "GetWorkState", "data": {}})
        return {**seen, "state": _ecovacs_state(told), "told": told}
    told = hass(f"states/{robot['robot']}")
    return {**seen, "state": told["state"], "told": told["attributes"]}


@vacuum_app.command("list", epilog="Example: co vacuum list")
def vacuum_list():
    """List your robot vacuums, the service each is reached through, and its state. Read-only."""
    emit([{name: value for name, value in one.items() if name != "features"} for one in _robots()])


@vacuum_app.command("status", epilog="Example: co vacuum status")
def vacuum_status(robot: Optional[str] = ROBOT):
    """Read what one robot is doing: cleaning, paused, returning, docked or idle, with everything it reports. Read-only."""
    emit(_status(_pick(robot)))


def _act(action: str, wanted: Optional[str], yes: bool, note: str = "") -> None:
    """Do one action, then wait until the robot itself reports it."""
    robot = _pick(wanted)
    command, service, feature, expected = ACTIONS[action]
    now = _look(robot) if yes else _status(robot)["state"]
    if robot["through"] == "hass" and now in ("unavailable", "unknown"):  # Home Assistant would say 200 and do nothing
        raise ExperimentError(f"{robot['robot']} is not connected ({now}), so it would not hear this. Next: switch it on")
    if now in expected or (action == "pause" and now in ("idle", "docked")):  # nothing is driving
        return emit({"robot": robot["robot"], "state": now, "changed": False})
    if robot["through"] == "hass" and not robot["features"] & feature:
        raise ExperimentError(f"{robot['robot']} has no {action} in Home Assistant. Next: use the maker's app")
    order = FROM_HERE.get((action, now), command) if robot["through"] == "ecovacs" else {"entity_id": robot["robot"]}
    if not mutation(yes, f"{action} {robot['robot']}", order, {"name": robot["name"], "state": now}, note):
        return
    try:
        if robot["through"] == "ecovacs":
            _tell(robot, order)
        else:
            hass(f"services/vacuum/{service}", method="POST", body=order)
    except httpx.TimeoutException:
        raise ExperimentError(f"No answer in time. {robot['robot']} may still {action}. Next: co vacuum status") from None
    emit(_confirm(robot, action, expected))


def _look(robot: dict) -> Optional[str]:
    """The state, or None: a failed look must not hold up a stop, nor read as a failed order."""
    try:
        return _status(robot)["state"]
    except (ExperimentError, httpx.HTTPError):
        return None


def _confirm(robot: dict, action: str, expected: set) -> dict:
    for _ in range(CHECKS):
        state = _look(robot)
        if state in expected:
            return {"robot": robot["robot"], "state": state, "changed": True}
        time.sleep(PAUSE)
    return {"robot": robot["robot"], "state": state, "changed": None,
            "next": f"co vacuum status {shlex.quote(robot['robot'])}",
            "note": f"The order to {action} was accepted, and the robot does not report it yet. Look again before repeating it."}


@vacuum_app.command("start", epilog="Example: co vacuum start --yes  |  co vacuum start \"Kitchen robot\" --yes")
def vacuum_start(robot: Optional[str] = ROBOT, yes: bool = typer.Option(False, help="Start it; otherwise preview")):
    """Clean the whole home, or go on after a pause. Starts it only with --yes; otherwise previews."""
    _act("start", robot, yes, NOTE)


@vacuum_app.command("dock", epilog="Example: co vacuum dock --yes")
def vacuum_dock(robot: Optional[str] = ROBOT, yes: bool = typer.Option(False, help="Send it; otherwise preview")):
    """End the cleaning and send the robot to its charger. Sends it only with --yes; otherwise previews."""
    _act("dock", robot, yes, "It drives back by itself. co vacuum stop halts it where it is.")


@vacuum_app.command("pause", epilog="Example: co vacuum pause")
def vacuum_pause(robot: Optional[str] = ROBOT):
    """Halt the robot where it is; co vacuum start --yes goes on from there. Changes it at once, without --yes."""
    _act("pause", robot, True)


@vacuum_app.command("stop", epilog="Example: co vacuum stop")
def vacuum_stop(robot: Optional[str] = ROBOT):
    """End the cleaning where the robot is; this run cannot be resumed. Stops it at once, without --yes."""
    _act("stop", robot, True)

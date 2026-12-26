"""co farmbot (#4325): look after a vegetable bed with FarmBot, the open source gardening robot.

Plants and photos come from its web app. Orders go through its message broker, in FarmBot's own CeleryScript.
"""

import base64
import json
import queue
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl, urlparse

import typer

from .api import (ExperimentError, cache_name, cached_token, emit, forget_token, group, key, mutation, own_server, request,
                  with_cached_token)

STOP = "co farmbot stop halts it at once and turns the water off."
farmbot_app = group(
    "farmbot",
    "look after a vegetable bed with a FarmBot robot: see its plants, take a photo, water, move and stop.",
    "pip install paho-mqtt, then co env set FARMBOT_EMAIL <email> and co env set FARMBOT_PASSWORD "
    "<password> --secret, your login for my.farm.bot. For a server of your own, co env set FARMBOT_URL <address>",
    "plants  |  co farmbot water 42 --seconds 5",
    writes="Moves the robot and starts water only with --yes; photo, stop and unlock work at once.",
)


def _address() -> str:
    from ....environment import load_environment, setting

    load_environment()
    return own_server("FARMBOT_URL") if setting("FARMBOT_URL") else "https://my.farm.bot"


def _login() -> tuple:
    """(cache entry, how to get a new token). FarmBot's tokens last 60 days, so one is kept."""
    address, email, password = _address(), key("FARMBOT_EMAIL"), key("FARMBOT_PASSWORD")

    def fetch():
        try:
            answer = request(f"{address}/api/tokens", method="POST", body={"user": {"email": email, "password": password}})
        except ExperimentError as error:
            if error.status not in (401, 422):
                raise
            raise ExperimentError("FarmBot did not accept FARMBOT_EMAIL and FARMBOT_PASSWORD. Next: co env set "
                                  "FARMBOT_PASSWORD <password> --secret") from None
        token = answer["token"]
        return {"access_token": token["encoded"], "expires_in": token["unencoded"]["exp"] - time.time()}

    return cache_name("farmbot", address + email), fetch


def farmbot(path: str):
    """Read from the web app."""
    return with_cached_token(*_login(), lambda token: request(f"{_address()}/api/{path}",
                                                              headers={"Authorization": token}), retry=True)


def _client(heard: queue.Queue, name: str, token: str) -> tuple:
    """(client, robot name). Everything that happens on the broker goes into heard."""
    try:
        from paho.mqtt import client as paho
    except ImportError:
        raise ExperimentError("One small package is missing. Next: pip install 'connectonion[farmbot]'") from None
    claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    broker, robot = urlparse(claims["mqtt_ws"]), claims["bot"]
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, transport="websockets")
    client.username_pw_set(robot, token)
    client.ws_set_options(path=broker.path)
    if broker.scheme == "wss":
        client.tls_set()
    elif not _address().startswith("http:"):
        raise ExperimentError("This server's broker is not encrypted and would get your login. Next: ask who runs it")
    client.on_connect = lambda *said: heard.put(("connected", said[3]))
    client.on_subscribe = lambda *_: heard.put(("listening", {}))
    client.on_message = lambda _, __, message: heard.put((message.topic.split("/")[-1], json.loads(message.payload)))
    client.connect(broker.hostname, broker.port or 443)
    client.loop_start()
    return client, robot


def _ask(*steps: dict, seconds: float = 15, answer: str = "from_device") -> dict:
    """Send one order and wait until the robot has done all its steps. Returns its answer."""
    heard, label, (name, fetch), client = queue.Queue(), uuid.uuid4().hex, _login(), None
    order = {"kind": "rpc_request", "args": {"label": label, "priority": 600}, "body": list(steps)}
    ends, topic, said = time.monotonic() + seconds, "", {}
    try:
        client, robot = _client(heard, name, cached_token(name, fetch))
        while topic != answer or (topic == "from_device" and said["args"].get("label") != label):
            topic, said = heard.get(timeout=max(0.1, ends - time.monotonic()))
            if topic == "connected" and said.is_failure:
                forget_token(name)
                raise ExperimentError("FarmBot's message broker refused the login. Next: run it again")
            if topic == "connected":
                client.subscribe([(f"bot/{robot}/from_device", 0), (f"bot/{robot}/status", 0)])
            if topic == "listening":
                client.publish(f"bot/{robot}/from_clients", json.dumps(order))
    except (queue.Empty, OSError) as error:
        why = "The message broker cannot be reached" if isinstance(error, OSError) else "The robot gave no answer in time"
        raise ExperimentError(f"{why}, so nobody knows whether it did the order. If it must stand still, press the red "
                              "button on the robot or cut its power. Next: co farmbot status") from None
    finally:
        if client:
            client.loop_stop()
            client.disconnect()
    if said.get("kind") == "rpc_error":
        reason = " ".join(str(one["args"].get("message")) for one in said.get("body") or [])[:300].rstrip(".")
        raise ExperimentError(f"The robot stopped at a step: {reason}. It did none of the steps after that. "
                              "Next: co farmbot status")
    return said


def _pump() -> dict:
    """The switch for the water, as the owner named it in the web app."""
    return next((one for one in farmbot("peripherals") if one.get("type") == "water" or "water" in one["label"].lower()), {})


def _now() -> dict:
    said = _ask(_step("read_status"), answer="status")
    about, pin = said["informational_settings"], said["pins"].get(str(_pump().get("pin")), {})
    return {"position": said["location_data"]["position"], "busy": about.get("busy"), "locked": about["locked"],
            "water_runs": bool(pin.get("value"))}


def _ready() -> dict:
    now = _now()
    if now["locked"]:
        raise ExperimentError("The robot is locked after an emergency stop. Is the bed clear? Next: co farmbot unlock")
    if now["water_runs"]:
        raise ExperimentError("Water is running, and the robot would carry it over the bed. Next: co farmbot status")
    return now


def _step(kind: str, *body: dict, **args) -> dict:
    return {"kind": kind, "args": args, **({"body": list(body)} if body else {})}


def _to(**axes) -> dict:
    """Go up to the safe height, across, and only then down, so that the tool does not drag through plants."""
    return _step("move", *(_step("axis_overwrite", axis=axis, axis_operand=value if isinstance(value, dict)
                                 else _step("numeric", number=value)) for axis, value in axes.items()), _step("safe_z"))


@farmbot_app.command("status", epilog="Example: co farmbot status")
def farmbot_status():
    """Print where the robot is in millimetres, and whether it is busy or locked. Read-only."""
    emit({"robot": farmbot("device")["name"], **_now()})


@farmbot_app.command("plants", epilog="Example: co farmbot plants")
def farmbot_plants():
    """List the plants in the bed: ID, name, place in millimetres, stage and days since planting. Read-only."""
    today, points = datetime.now(timezone.utc), farmbot("points")
    emit([{"id": one["id"], "name": one["name"], "x": one["x"], "y": one["y"], "stage": one.get("plant_stage"),
           "days": one.get("planted_at") and (today - datetime.fromisoformat(one["planted_at"])).days}
          for one in points if one["pointer_type"] == "Plant"])


@farmbot_app.command("photo", epilog="Example: co farmbot photo --output bed.jpg  |  co farmbot photo --last --output bed.jpg")
def farmbot_photo(
    output: Path = typer.Option(..., "--output", "-o", help="New .jpg file"),
    last: bool = typer.Option(False, "--last", help="Fetch the newest photo there is, without taking one"),
):
    """Creates a file with a photo from the robot's camera, taken where the robot is now. It does not move the robot."""
    path = output.expanduser().absolute()
    if path.suffix.lower() not in (".jpg", ".jpeg") or path.exists():
        raise ExperimentError("--output must be a new file that ends in .jpg. Next: co farmbot photo --help")
    before = max((one["id"] for one in farmbot("images")), default=0)
    if not last:
        _ask(_step("take_photo"), seconds=60)
    ends = time.monotonic() + (0 if last else 60)
    while not (ready := _photos(0 if last else before)) and time.monotonic() < ends:
        time.sleep(3)
    if not ready:
        raise ExperimentError("No photo is there yet. A new one can take a few minutes to arrive. "
                              "Next: co farmbot photo --last --output <file>")
    photo = max(ready, key=lambda one: one["id"])
    link = urlparse(photo["attachment_url"])
    path.write_bytes(request(link._replace(query="").geturl(), params=dict(parse_qsl(link.query)), whole=True).content)
    typer.echo(f"Taken {photo.get('created_at')} at {json.dumps(photo.get('meta'))}", err=True)
    # These exact words, alone, are how co ai knows to look at the picture.
    print(f"Screenshot saved to: {path}")


def _photos(after: int) -> list:
    return [one for one in farmbot("images") if one["id"] > after and one["attachment_processed_at"]]


@farmbot_app.command("water", epilog="Example: co farmbot water 42 --seconds 5  |  the same with --yes")
def farmbot_water(
    plant: int = typer.Argument(..., help="Plant ID from co farmbot plants"),
    seconds: int = typer.Option(..., min=1, max=60, help="How long the water runs"),
    yes: bool = typer.Option(False, "--yes", help="Move there and water; otherwise preview"),
):
    """Runs water over one plant for a set time, only with --yes; otherwise previews.

    The robot gets the whole order at once, so it turns the water off by itself, also when the connection breaks.
    """
    found = next((one for one in farmbot("points") if one["id"] == plant and one["pointer_type"] == "Plant"), None)
    if not found:
        raise ExperimentError(f"There is no plant {plant}. Next: co farmbot plants")
    if not (pump := _pump()):
        raise ExperimentError("FarmBot has no switch for water. Next: add a peripheral named Water in its web app")
    now, mounted = _ready(), farmbot("device")["mounted_tool_id"]
    tool = next((one for one in farmbot("tools") if one["id"] == mounted), {})
    body = {"plant": found["name"], "x": found["x"], "y": found["y"], "height": "FarmBot's safe height",
            "seconds": seconds, "about_ml": round(seconds * (tool.get("flow_rate_ml_per_s") or 0)) or None,
            "tool_on_the_robot": tool.get("name"), "robot_now": now}
    if mutation(yes, f"Water {found['name']}", body, {"plant": plant}, "The robot moves and water runs. Without a "
                f"watering nozzle on it, the water may miss the plant. {STOP}"):
        water = _step("named_pin", pin_type="Peripheral", pin_id=pump["id"])
        on, off = (_step("write_pin", pin_number=water, pin_mode=0, pin_value=value) for value in (1, 0))
        there = _to(x=found["x"], y=found["y"], z=_step("special_value", label="safe_height"))
        _ask(there, on, _step("wait", milliseconds=seconds * 1000), off, seconds=seconds + 180)
        emit({"watered": found["name"], "seconds": seconds})


@farmbot_app.command("move", epilog="Example: co farmbot move --x 300 --y 500  |  co farmbot move --z -100 --yes")
def farmbot_move(
    x: Optional[float] = typer.Option(None, help="Millimetres along the bed"),
    y: Optional[float] = typer.Option(None, help="Millimetres across the bed"),
    z: Optional[float] = typer.Option(None, help="Height in millimetres; 0 is the top, and most beds go down to about -300"),
    yes: bool = typer.Option(False, "--yes", help="Move the robot; otherwise preview"),
):
    """Starts the robot moving to a place, only with --yes; otherwise previews. An axis you leave out stays as it is."""
    axes = {axis: value for axis, value in (("x", x), ("y", y), ("z", z)) if value is not None}
    if not axes:
        raise ExperimentError("Say where to: --x, --y or --z. Next: co farmbot move --help")
    if mutation(yes, "Move the robot", {"to": axes, "robot_now": _ready()}, note="The robot goes up to its safe "
                f"height, across, then down to z. Nothing checks what is in the way. {STOP}"):
        _ask(_to(**axes), seconds=180)
        emit({"position": _now()["position"]})


@farmbot_app.command("stop", epilog="Example: co farmbot stop")
def farmbot_stop():
    """Stops the robot at once and turns its motors and water off. It stays locked until co farmbot unlock."""
    _ask(_step("emergency_lock"))
    emit({"stopped": True, "locked": True, "next": "co farmbot unlock"})


@farmbot_app.command("unlock", epilog="Example: co farmbot unlock")
def farmbot_unlock():
    """Changes the robot from locked to ready again. It does not go on with what it was doing."""
    _ask(_step("emergency_unlock"))
    emit({"locked": False})

"""A lamp that shows what the agent is doing (#4298): blue while it works, red while it waits for you, green when done.

The agent says so itself (GET /sessions?live=1), and Home Assistant holds the lamp, through the same connection as
`co hass`. Following runs beside the agent, so a lamp or a home that does not answer never holds up its work.
"""

import re
import signal
import sys
import time

import httpx
import typer

from .api import ExperimentError, emit, group, request
from .hass import _state, hass

light_app = group(
    "light",
    "a lamp in Home Assistant that shows what your agent is doing.",
    "connect Home Assistant as for co hass (HASS_URL and HASS_TOKEN), and find a color lamp with "
    "co hass states --domain light",
    "follow light.desk",
    writes="Changes one lamp at once, without --yes.",
)

COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255), "yellow": (255, 200, 0), "orange": (255, 100, 0),
          "purple": (150, 0, 255), "pink": (255, 60, 150), "cyan": (0, 220, 255), "white": (255, 255, 255)}
SHOWS_COLOR = {"hs", "xy", "rgb", "rgbw", "rgbww"}  # Home Assistant's names for lamps that are more than white
COLOR_HELP = "red, #ff8800, or either with a brightness in percent, such as red:40"
LAMP = typer.Argument(..., help="The lamp's ID from co hass states --domain light, such as light.desk")


def _color(text: str) -> dict:
    """What to send for one color. Names are checked here: Home Assistant answers an unknown one with white."""
    found = re.fullmatch(r"(#[0-9a-f]{6}|[a-z]+)(?::(\d{1,3}))?", text.lower())
    name, percent = found.groups() if found else ("", None)
    if not name.startswith("#") and name not in COLORS or not 1 <= int(percent or 100) <= 100:
        raise ExperimentError(f"{text} is not a color. Use one of {', '.join(COLORS)}, or #rrggbb, and :1 to :100 for the "
                              "brightness. Next: co light --help")
    rgb = COLORS.get(name) or tuple(int(name[i:i + 2], 16) for i in (1, 3, 5))
    return {"rgb_color": list(rgb), "brightness_pct": int(percent or 100)}


def _lamp(lamp: str, colors: bool = True) -> dict:
    """How a lamp is now. Stops unless it is a lamp that is there and, for a color, shows colors."""
    if not re.fullmatch(r"light\.[a-z0-9_]+", lamp):
        raise ExperimentError(f"{lamp} is not a lamp. It looks like light.desk. Next: co hass states --domain light")
    now = _state(lamp)
    if now["state"] == "unavailable":
        raise ExperimentError(f"Home Assistant cannot reach {lamp}. Check that it has power. Next: co hass state {lamp}")
    if colors and not SHOWS_COLOR & set(now["attributes"].get("supported_color_modes") or []):
        raise ExperimentError(f"{lamp} shows white only, not colors. Next: co hass states --domain light")
    return now


def _call(service: str, **body):
    return hass(f"services/{service}", method="POST", body=body)


class Agent:
    """The running agent, asked as its owner: with the key it runs on, or this computer's own."""

    def __init__(self, url: str):
        from ....address import load
        from ....environment import global_config_dir
        from ....project import project_co_dir

        self.url = url.rstrip("/")
        try:
            self.address = request(f"{self.url}/info", timeout=10)["address"]
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError):
            raise ExperimentError(f"No agent answers at {self.url}. Start it, for example with co ai, or give its address "
                                  "with --agent. Next: co light follow --help") from None
        found = [keys for keys in (load(project_co_dir()), load(global_config_dir())) if keys]
        self.keys = next((keys for keys in found if keys["address"] == self.address), found[-1] if found else None)
        if not self.keys:
            raise ExperimentError("This computer has no ConnectOnion key yet. Next: co init")
        self.doing()

    def doing(self):
        """waiting, working or done, whichever matters most over all its sessions; None when none is open."""
        from ....network.host.auth import sign_http_request

        headers = sign_http_request(self.keys, "GET", "/sessions", recipient_address=self.address, query="live=1")
        answer = request(f"{self.url}/sessions", params={"live": 1}, headers=headers, timeout=10)
        if "admin" not in answer:
            raise ExperimentError("This agent runs an older ConnectOnion that cannot say when it waits for you. "
                                  "Next: pip install -U connectonion, then restart it")
        if not answer["admin"]:
            raise ExperimentError(f"This computer's key is not an admin of the agent at {self.url}. Run this on the "
                                  "agent's own computer, in its project folder. Next: co light follow --help")
        sessions = answer["sessions"]
        if any(one["waiting"] for one in sessions):
            return "waiting"
        return "working" if any(one["status"] == "running" for one in sessions) else "done" if sessions else None


@light_app.command("follow", epilog="Example: co light follow light.desk --waiting yellow:100 --working blue:30")
def follow(
    lamp: str = LAMP,
    agent: str = typer.Option("http://localhost:8000", help="Where the agent runs, if not on this computer's port 8000"),
    working: str = typer.Option("blue", help=f"Color while a turn runs: {COLOR_HELP}"),
    waiting: str = typer.Option("red", help="Color while a question waits for you"),
    done: str = typer.Option("green", help="Color when every turn is done, until the session closes"),
):
    """Show on a lamp what the agent is doing. Changes the lamp until you stop this command; then the lamp goes back to how it was. It keeps running, so start it in the background. Stop it with Ctrl-C or kill."""
    colors = {"working": _color(working), "waiting": _color(waiting), "done": _color(done)}
    _lamp(lamp)
    watched = Agent(agent)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that kill, too, puts the lamp back
    shown, before, said = None, None, None
    try:
        while True:
            now, trouble = None, None
            try:
                now = watched.doing()
            except (ExperimentError, httpx.HTTPError) as error:
                trouble = f"The agent does not answer ({type(error).__name__}). The lamp goes back until it does."
            try:
                if shown is None and now:
                    before = _lamp(lamp)
                shown = _change(lamp, shown, now, colors, before)
            except (ExperimentError, httpx.HTTPError) as error:
                trouble = f"{error}\nThe agent goes on. Trying the lamp again until it answers."
            if trouble and trouble != said:
                typer.echo(trouble, err=True)
            said = trouble
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        _change(lamp, shown, None, colors, before)


def _change(lamp: str, shown, now, colors: dict, before: dict):
    """Bring the lamp from what it shows to what it should show, and return that. None is how it was before."""
    if now == shown:
        return shown
    if now:
        _call("light/turn_on", entity_id=lamp, **colors[now])
    else:
        _call("scene/apply", entities={lamp: {"state": before["state"], **before["attributes"]}})
    emit({"lamp": lamp, "shows": now or "what it showed before"})
    return now


@light_app.command("set", epilog="Example: co light set light.desk red  |  co light set light.desk #ff8800:40")
def set_color(lamp: str = LAMP, color: str = typer.Argument(..., help=COLOR_HELP)):
    """Switch one lamp on in one color. Changes it at once, and it stays so until something changes it."""
    body = _color(color)
    _lamp(lamp)
    _call("light/turn_on", entity_id=lamp, **body)
    emit({"lamp": lamp, "color": color})


@light_app.command("off", epilog="Example: co light off light.desk")
def off(lamp: str = LAMP):
    """Switch one lamp off. Changes it at once."""
    _lamp(lamp, colors=False)
    _call("light/turn_off", entity_id=lamp)
    emit({"lamp": lamp, "color": "off"})

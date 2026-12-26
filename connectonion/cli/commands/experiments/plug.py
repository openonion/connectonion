"""Smart plugs at home (#4387): switch one, and read what it uses. Shelly (second generation and later) and Tasmota,
over their own documented HTTP interfaces, with no cloud in between."""

import ipaddress
import json
import re
from concurrent.futures import ThreadPoolExecutor

import httpx
import typer

from .api import ExperimentError, emit, group, mutation, request

plug_app = group(
    "plug",
    "Smart plugs: switch one on or off, and see what it uses. Shelly and Tasmota, over your own network.",
    "find the plug's address on your router's page or in its app, then co plug name desk-lamp 192.168.1.40. If the "
    "plug has a password, co env set PLUG_PASSWORD <password> --secret (one for all plugs). Plugs of other makers "
    "work through Home Assistant and co hass",
    "off heater",
    writes="on and off change a plug only with --yes. name and forget write on this computer at once. The rest is Read-only.",
)

NAME = typer.Argument(..., help="The plug's name, as in co plug list")
YES = typer.Option(False, help="Switch the plug; otherwise preview")


def _file():
    from ....environment import global_config_dir

    return global_config_dir() / "plugs.json"


def _saved() -> dict:
    return json.loads(_file().read_text(encoding="utf-8")) if _file().exists() else {}


def _save(plugs: dict) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(plugs, ensure_ascii=False, indent=2), encoding="utf-8")


def _plug(name: str) -> dict:
    plugs = _saved()
    if name not in plugs:
        known = f"The saved ones are {', '.join(plugs)}." if plugs else "None is saved yet."
        raise ExperimentError(f"No plug is called {name}. {known} Next: co plug name {name} <address>")
    return {"name": name, **plugs[name]}


def _home_address(value: str) -> str:
    """A plug speaks plain http, so only addresses inside the home are used."""
    host = value.partition(":")[0]
    try:
        inside = not ipaddress.ip_address(host).is_global
    except ValueError:
        inside = "." not in host or host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))
    if not inside or not re.fullmatch(r"[\w.-]+(:\d+)?", value):
        raise ExperimentError(f"{value} is not an address on a home network. Next: co plug name <name> 192.168.1.40")
    return value


def _stranger(address: str, status: int = None) -> ExperimentError:
    return ExperimentError(f"Something answers at {address}, but not as a Shelly or Tasmota plug. Next: check the "
                           "address, or use Home Assistant and co hass --help", status=status)


def _ask(address: str, path: str, **params) -> dict:
    """One question to the plug. Shelly takes the password as a digest, Tasmota as fields of the address."""
    from ....environment import load_environment, setting

    load_environment()
    password, auth = setting("PLUG_PASSWORD"), None
    if password and path == "cm":
        params |= {"user": "admin", "password": password}
    elif password:
        auth = httpx.DigestAuth("admin", password)
    try:
        return request(f"http://{address}/{path}", params=params, auth=auth, timeout=5)
    except httpx.TransportError as error:
        raise ExperimentError(f"No answer from the plug at {address} ({type(error).__name__}): it has no power, is off "
                              "the Wi-Fi, or has a new address. Next: check it, then co plug list") from None
    except ExperimentError as error:
        if error.status == 401:
            raise ExperimentError(f"The plug at {address} wants its password, or refused the saved one. Next: "
                                  "co env set PLUG_PASSWORD <password> --secret", status=401) from None
        raise _stranger(address, error.status) from None
    except ValueError:  # a web page
        raise _stranger(address) from None


def _kind(address: str) -> str:
    try:
        info = _ask(address, "shelly")
    except ExperimentError as error:
        if error.status == 404:  # Tasmota has no such page
            return "tasmota"
        raise
    if info.get("gen", 1) < 2:
        raise ExperimentError("This is a first-generation Shelly, which speaks an older language that is not "
                              "supported. Next: add it to Home Assistant and use co hass --help")
    return "shelly"


def _read(plug: dict) -> dict:
    """What the plug says now. id is its hardware address, and outlets how many it switches."""
    if plug["kind"] == "shelly":
        said = _ask(plug["address"], "rpc/Shelly.GetStatus")
        if "sys" not in said:
            raise _stranger(plug["address"])
        outlets, meter = [name for name in said if name.startswith("switch:")], said.get("switch:0", {})
        total = meter.get("aenergy", {}).get("total")
        return {"id": said["sys"]["mac"], "outlets": len(outlets), "on": meter.get("output"),
                "watts": meter.get("apower"), "kwh_total": None if total is None else round(total / 1000, 3)}
    said = _ask(plug["address"], "cm", cmnd="Status 0")
    if "StatusSTS" not in said:
        raise _stranger(plug["address"])
    outlets = [name for name in said["StatusSTS"] if re.fullmatch(r"POWER\d*", name)]
    meter = said["StatusSNS"].get("ENERGY", {})
    # Status.Power is a number. The POWER words can be renamed by the owner, to AN and AUS for example.
    return {"id": said["StatusNET"]["Mac"], "outlets": len(outlets), "on": str(said["Status"]["Power"]) == "1",
            "watts": meter.get("Power"), "kwh_today": meter.get("Today"), "kwh_yesterday": meter.get("Yesterday"),
            "kwh_total": meter.get("Total")}


def _now(plug: dict) -> dict:
    """Read a saved plug, and make sure it is still the same one: a router can give its address to another."""
    now = _read(plug)
    if now["id"] != plug["id"]:
        raise ExperimentError(f"The plug at {plug['address']} is not {plug['name']}: the router has given that address to "
                              f"another one. Next: co plug name {plug['name']} <its new address>")
    return now


@plug_app.command("name", epilog="Example: co plug name heater 192.168.1.41 --heats")
def name_plug(
    name: str = typer.Argument(..., help="What is plugged in, such as heater or desk-lamp"),
    address: str = typer.Argument(..., help="The plug's address at home, such as 192.168.1.41"),
    heats: bool = typer.Option(False, "--heats", help="It makes heat: a heater, an iron, a kettle. The preview of on then says so"),
):
    """Give the plug at an address a name, after checking that it answers. Writes the name on this computer and changes nothing on the plug."""
    if not re.fullmatch(r"\w[\w-]{0,39}", name):
        raise ExperimentError(f"{name} is not a usable name: letters, digits and dashes. Next: co plug name desk-lamp {address}")
    plug = {"address": _home_address(address), "heats": heats}
    plug["kind"] = _kind(address)
    now = _read(plug)
    if now["outlets"] != 1:
        raise ExperimentError(f"The device at {address} has {now['outlets']} outlets, and only plugs with one are "
                              "supported. Next: add it to Home Assistant and use co hass --help")
    _save({**_saved(), name: {**plug, "id": now["id"]}})
    emit({"plug": name, "kind": plug["kind"], "heats": heats, "on": now["on"], "watts": now["watts"]})


@plug_app.command("forget", epilog="Example: co plug forget heater")
def forget(name: str = NAME):
    """Removes a name from this computer. The plug itself stays as it is."""
    plugs = _saved()
    _plug(name)
    _save({saved: plug for saved, plug in plugs.items() if saved != name})
    emit({"forgotten": name})


def _line(plug: dict) -> dict:
    line = {"plug": plug["name"], "address": plug["address"], "heats": plug["heats"]}
    try:
        now = _now(plug)
    except ExperimentError as error:
        return {**line, "on": None, "watts": None, "problem": str(error)}
    return {**line, "on": now["on"], "watts": now["watts"]}


@plug_app.command("list", epilog="Example: co plug list")
def list_plugs():
    """List the named plugs with their state and power now, the biggest user first. One that does not answer has a problem line. Read-only."""
    with ThreadPoolExecutor(8) as pool:
        lines = list(pool.map(_line, [_plug(name) for name in _saved()]))
    emit(sorted(lines, key=lambda line: -(line["watts"] or 0)))


@plug_app.command("usage", epilog="Example: co plug usage heater")
def usage(name: str = NAME):
    """Read one plug's power now and the energy it has counted, in kWh. Tasmota also knows today and yesterday. Read-only."""
    now = _now(_plug(name))
    if now["kwh_total"] is None:
        raise ExperimentError(f"{name} can switch, but has no meter. Next: co plug list")
    emit({"plug": name, **{key: value for key, value in now.items() if key == "watts" or key.startswith("kwh")},
          "note": "kwh_total counts from the last time the plug's counter was reset."})


def _switch(name: str, on: bool, yes: bool) -> None:
    plug, word = _plug(name), "on" if on else "off"
    before = _now(plug)
    note = "Whatever is plugged in loses power at once, without a shutdown."
    if on:
        note = "Whatever is plugged in may start by itself."
    if on and plug["heats"]:
        note = "This turns on HEAT. Make sure that someone is home and nothing lies on it."
    path, fields = "cm", {"cmnd": f"Power {word}"}
    if plug["kind"] == "shelly":
        path, fields = "rpc/Switch.Set", {"id": 0, "on": str(on).lower()}
    target = {"plug": name, "address": plug["address"], "on_now": before["on"], "watts_now": before["watts"]}
    if not mutation(yes, f"Switch {name} {word}", fields, target=target,
                    note=f"{note} Undo it with co plug {'off' if on else 'on'} {name} --yes."):
        return
    _ask(plug["address"], path, **fields)
    after = _now(plug)
    if after["on"] is not on:
        raise ExperimentError(f"The plug took the command, but says it is still {'off' if on else 'on'}. It may protect "
                              f"itself from heat or overload. Next: co plug usage {name}")
    emit({"plug": name, "on": after["on"], "was_on": before["on"]})


@plug_app.command("on", epilog="Example: co plug on desk-lamp --yes")
def on(name: str = NAME, yes: bool = YES):
    """Switch one plug on. Changes it only with --yes, then reads its state back from the plug; otherwise previews."""
    _switch(name, True, yes)


@plug_app.command("off", epilog="Example: co plug off heater --yes")
def off(name: str = NAME, yes: bool = YES):
    """Switch one plug off. Changes it only with --yes, then reads its state back from the plug; otherwise previews."""
    _switch(name, False, yes)

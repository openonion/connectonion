"""What is on this computer's own network (#4316): the devices that announce themselves, and the neighbours this
computer already talked to. It opens no connection and does not go through addresses."""

import ipaddress
import re
import subprocess
import sys
import time
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

import ifaddr
import typer

from .api import ExperimentError, emit, group
from .mdns import A, PTR, SRV, TXT, ask, near

lan_app = group(
    "lan",
    "Your home network: which printers, speakers, NAS and other devices are here, and their addresses.",
    "nothing to sign in to. pip install netaddr adds makers' names. Use it on your own network; in a cafe, "
    "hotel or office, leave other people's devices alone. It asks devices to announce themselves; it tries no ports "
    "and no passwords",
    "find printer",
    writes="Read-only.",
)

KINDS = {
    "_ipp": "printer", "_ipps": "printer", "_printer": "printer", "_pdl-datastream": "printer", "_uscan": "scanner",
    "_airplay": "speaker or TV (AirPlay)", "_raop": "speaker or TV (AirPlay)", "_sonos": "speaker (Sonos)",
    "_googlecast": "speaker or TV (Google Cast)", "_spotify-connect": "speaker (Spotify Connect)",
    "_smb": "shared files (NAS or computer)", "_afpovertcp": "shared files (NAS or computer)", "_rtsp": "camera",
    "_home-assistant": "Home Assistant", "_hap": "HomeKit accessory", "_matter": "Matter accessory",
    "_octoprint": "3D printer (OctoPrint)", "_ssh": "SSH login", "_http": "web page",
}
VPN = ("utun", "tun", "tap", "wg", "ppp", "tailscale", "zt")  # someone else's network, reached from here
PAUSE = 10  # seconds between two looks of watch
GONE = 3    # a device has left when it missed this many looks in a row
QUIET = "A device that announces nothing can be missing, so one that is not listed may still be on."


def _networks() -> dict:
    """This computer's address on each private network it is on, and that network."""
    here = {}
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if not ip.is_IPv4 or adapter.nice_name.lower().startswith(VPN):
                continue
            network = ipaddress.ip_interface(f"{ip.ip}/{ip.network_prefix}").network
            if network.is_private and not network.is_loopback and network.prefixlen <= 30:
                here[ip.ip] = network
    if not here:
        raise ExperimentError("This computer is on no private network, so there is nothing to look at. "
                              "Next: join your home Wi-Fi, then co lan devices")
    return here


def _neighbours(networks: dict) -> dict:
    """The hardware address of each device this computer has talked to lately, from its own list."""
    if sys.platform == "linux":
        listed = Path("/proc/net/arp").read_text(encoding="utf-8")
    else:
        listed = subprocess.run(["arp", "-a" if sys.platform == "win32" else "-an"], capture_output=True, text=True,
                                errors="replace", timeout=20).stdout
    found = {}
    for line in listed.splitlines():
        match = re.search(r"\b(\d+(?:\.\d+){3})\b.*?\b([0-9a-f]{1,2}(?:[:-][0-9a-f]{1,2}){5})\b", line, re.I)
        if match and near(match[1], networks):
            mac = ":".join(part.zfill(2) for part in re.split("[:-]", match[2].lower()))  # macOS writes 0 for 00
            if mac not in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
                found[match[1]] = mac
    return found


# -- What the answers mean -----------------------------------------------------------

def _maker(mac: str):
    """Who made the network chip, from the public list of address prefixes."""
    if int(mac[:2], 16) & 2:
        return "hidden (private address)"  # phones do this on purpose; virtual machines too
    try:
        from netaddr import EUI, NotRegisteredError
    except ImportError:
        return None
    try:
        return EUI(mac).oui.registration().org
    except NotRegisteredError:
        return "unknown"


def _services(records: set, networks: dict) -> list:
    """Each announced service, with its address on a network this computer is on."""
    found, texts = [], {name: dict(value) for name, kind, value in records if kind == TXT}
    for name, kind, value in sorted(records, key=repr):
        if kind != SRV or len(name) < 4:
            continue
        port, host = value
        at = [address for owner, one, address in records if (owner, one) == (host, A) and near(address, networks)]
        text = texts.get(name, {})
        label = name[0].split("@")[-1] if name[1] == "_raop" else name[0]  # AirPlay sound writes ADDRESS@Name
        found.append({"service": KINDS.get(name[1], name[1]), "name": text.get("fn") or label,
                      "address": min(at, default=None), "port": port, "host": ".".join(host),
                      "model": text.get("ty") or text.get("md") or text.get("model"), "type": ".".join(name[1:3])})
    return found


def _look() -> tuple:
    """(devices, services) on this computer's private networks now."""
    networks = _networks()
    questions = {(kind, "_tcp", "local") for kind in KINDS}
    questions |= {(*reversed(address.split(".")), "in-addr", "arpa") for address in _neighbours(networks)}
    records = ask(networks, {(name, PTR) for name in questions})
    services, macs = _services(records, networks), _neighbours(networks)
    # Asked by address, so a device that offers no service can still tell its name.
    hosts = {".".join(reversed(name[:4])): ".".join(value) for name, kind, value in records
             if kind == PTR and name[4:] == ("in-addr", "arpa")}
    devices = []
    for address in sorted({one["address"] for one in services if one["address"]} | macs.keys(),
                          key=ipaddress.ip_address):
        offers, mac = [one for one in services if one["address"] == address], macs.get(address)
        host = offers[0]["host"] if offers else hosts.get(address)
        devices.append({
            "address": address, "name": offers[0]["name"] if offers else host, "host": host, "mac": mac,
            "maker": _maker(mac) if mac else None, "services": sorted({one["service"] for one in offers}),
            "seen": "now" if host else "earlier", **({"this_computer": True} if address in networks else {})})
    return devices, services


# -- Commands ------------------------------------------------------------------------

@lan_app.command("devices", epilog="Example: co lan devices")
def lan_devices():
    """List each device with its name, maker and address. seen "now" means it just answered; "earlier" means it is only in this computer's list of devices it talked to, and may be off. Read-only."""
    note = QUIET + " A phone can change its hardware address and look like a new one."
    if not find_spec("netaddr"):
        note += " Makers are not looked up. Next: pip install netaddr"
    emit({"devices": _look()[0], "note": note})


@lan_app.command("services", epilog="Example: co lan services")
def lan_services():
    """List what devices offer, such as printing, shared files and Home Assistant, each with address and port. Read-only."""
    emit({"services": _look()[1], "note": QUIET})


@lan_app.command("find", epilog='Example: co lan find printer  |  co lan find "living room"')
def lan_find(words: str = typer.Argument(..., help="A kind such as printer, or part of a name, maker or model")):
    """Print the address of the one device that matches, ready for another command; stderr says what it is. Read-only."""
    devices, services = _look()
    matches = {}
    for one in services + devices:
        said = " ".join(str(one.get(key)) for key in ("service", "name", "host", "model", "maker", "type"))
        if one["address"] and words.lower() in said.lower():
            matches.setdefault(one["address"], one)
    if not matches:
        raise ExperimentError(f"No device here announces {words}. {QUIET} Next: co lan devices")
    if len(matches) > 1:
        names = ", ".join(f"{one['name']} ({address})" for address, one in matches.items())
        raise ExperimentError(f"{len(matches)} devices match {words}: {names}. Next: co lan find with one of the names")
    [(address, one)] = matches.items()
    print(address)
    typer.echo(", ".join(f"{key}: {one[key]}" for key in ("name", "service", "port", "maker") if one.get(key)), err=True)


@lan_app.command("watch", epilog="Example: co lan watch --minutes 30")
def lan_watch(minutes: float = typer.Option(10, min=0.1, max=1440, help="Stop after this long")):
    """Print one JSON line when a device appears, and one when a device stops answering. The first line counts the devices that answer already. A quiet device that leaves is not noticed. Read-only."""
    end, known, missed = time.monotonic() + minutes * 60, None, {}
    while time.monotonic() < end:
        devices = {one["address"]: one for one in _look()[0]}
        answering = {address for address in devices if devices[address]["seen"] == "now"}
        if known is None:
            _event("watching", answering=len(answering))
            known, missed = devices, dict.fromkeys(devices.keys() - answering, GONE)  # listed, but maybe switched off
        back = {address for address in answering if missed.get(address, 0) >= GONE}
        for address in back | (devices.keys() - known.keys()):
            _event("appeared", **devices[address])
        missed = {address: 0 if address in answering else missed[address] + 1 for address in missed.keys() | answering}
        for address in [one for one, looks in missed.items() if looks == GONE]:
            _event("left", **known[address])
        known = {**devices, **known, **{address: devices[address] for address in answering}}  # the gone keep their name
        time.sleep(PAUSE)


def _event(event: str, **device) -> None:
    emit({"event": event, "time": datetime.now().astimezone().isoformat(timespec="seconds"), **device})
    sys.stdout.flush()

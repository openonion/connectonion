"""The home router (#4343): who is online, and which step is slow. UniFi through its official local API; ASUS and
OpenWrt over SSH, by reading the files every Linux router has. Nothing is changed on the router."""

import ipaddress
import json
import re
import shutil
import subprocess
import sys
from typing import Optional
from urllib.parse import urlparse

import typer

from . import unifi
from .api import ExperimentError, emit, group, key, own_server

router_app = group(
    "router",
    "Home router: who is online, and why the internet is slow. UniFi, ASUS and OpenWrt.",
    "for ASUS or OpenWrt, allow SSH from the LAN only, add your public key on the router's page, run ssh once "
    "yourself, then co env set ROUTER_SSH root@192.168.1.1. For UniFi, create an API key in Network > Settings > "
    "Integrations, then co env set UNIFI_URL https://192.168.1.1 and co env set UNIFI_API_KEY <key> --secret. Only a "
    "router that is yours to look after",
    "check",
    writes="Read-only.",
)

TO = typer.Option("1.1.1.1", help="An address on the internet that answers ping")
PROVIDER = typer.Option(None, help="unifi, asus or openwrt. By default the one that is set up")
FILES = ("/proc/uptime /proc/loadavg /proc/sys/kernel/hostname /proc/net/route /proc/net/arp /proc/net/dev "
         "/tmp/dhcp.leases /var/lib/misc/dnsmasq.leases")  # OpenWrt keeps its leases in the first, ASUS in the second
SNAPSHOT = (f"for f in {FILES}; do echo \"== $f\"; cat $f 2>/dev/null; echo; done; "
            "for w in $(ubus list 'hostapd.*' 2>/dev/null); do echo \"== $w\"; ubus call $w get_clients; done; "
            "echo '== sshd'; nvram get sshd_enable 2>/dev/null; echo")
HERE, LINE = "this computer to the router (Wi-Fi or cable)", "the router to the internet (the line)"
FULL = "the line is full"
NOTES = {
    HERE: "Move closer to the router or use a cable, then run this again.",
    LINE: "If the traffic is near the speed you pay for, the line is full. If not, the problem is at the provider.",
    FULL: "Pause the busiest device, a download or an upload, then run this again.",
    None: "The delays are fine right now. Trouble can come and go, so run this while it happens. If the traffic is near "
          "the speed you pay for, the line is full all the same: --line-mbps lets this command judge that.",
}


def _ipv4(text: str) -> Optional[ipaddress.IPv4Address]:
    try:
        return ipaddress.IPv4Address(text)
    except ValueError:
        return None


def _ssh_target() -> tuple:
    value = key("ROUTER_SSH")
    user, _, host = value.rpartition("@")
    if not re.fullmatch(r"\w[\w.-]*", user) or not _ipv4(host) or not _ipv4(host).is_private:
        raise ExperimentError("ROUTER_SSH must be a user and the router's address on your own network. Never open SSH "
                              "to the internet for this. Next: co env set ROUTER_SSH root@192.168.1.1")
    return value, host


def _ssh(command: str) -> str:
    """Run one command on the router with the user's own ssh and key. It never asks for a password."""
    target, _ = _ssh_target()
    if not shutil.which("ssh"):
        raise ExperimentError("The ssh program is missing. Next: install OpenSSH's client, then co router status")
    try:
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", target, command],
                              capture_output=True, text=True, errors="replace", timeout=60)
    except subprocess.TimeoutExpired:
        raise ExperimentError("The router stopped answering. Next: co router check") from None
    if done.returncode != 255:  # 255 is ssh's own failure; anything else is the last command's
        return done.stdout
    said = done.stderr.strip().rstrip(".").splitlines()[-1] if done.stderr.strip() else "no reason given"
    step = "check that the router's page allows SSH from the LAN only, and that ROUTER_SSH is its address"
    if "Host key verification failed" in said:
        step = f"run ssh {target} yourself once, and accept its key if it is your router"
    elif "Permission denied" in said:
        step = "add your public key (~/.ssh/id_ed25519.pub) to the SSH settings on the router's page"
    raise ExperimentError(f"No SSH to the router: {said}. Next: {step}")


def _snapshot(text: str) -> dict:
    """{section: its lines} from what SNAPSHOT printed."""
    parts = re.split(r"^== (.+)$", text, flags=re.M)
    files = {name: body.strip() for name, body in zip(parts[1::2], parts[2::2])}
    if not files.get("/proc/uptime"):
        raise ExperimentError("Something answers SSH at ROUTER_SSH, but not as a Linux router such as ASUS or OpenWrt. "
                              "Next: co env set ROUTER_SSH root@<the router's address>")
    return files


def _wan(files: dict) -> Optional[str]:
    """The interface that leads to the internet: the one with the default route."""
    rows = [line.split() for line in files["/proc/net/route"].splitlines()[1:]]
    return next((row[0] for row in rows if row[1] == "00000000"), None)


def _bytes(files: dict) -> tuple:
    """(received, sent) on the interface that leads to the internet; zeros when there is none, as when the line is down."""
    for line in files["/proc/net/dev"].splitlines():
        name, _, counts = line.partition(":")
        if name.strip() == _wan(files):
            return int(counts.split()[0]), int(counts.split()[8])
    return 0, 0


def _ssh_clients(files: dict) -> list:
    leases = (files["/tmp/dhcp.leases"] + "\n" + files["/var/lib/misc/dnsmasq.leases"]).splitlines()
    names = {lease.split()[1].lower(): lease.split()[3] for lease in leases if len(lease.split()) > 3}
    radios = [json.loads(body)["clients"] for name, body in files.items() if name.startswith("hostapd.")]
    wifi = {mac.lower(): one for radio in radios for mac, one in radio.items()}
    clients = []
    for line in files["/proc/net/arp"].splitlines()[1:]:
        address, _, flags, mac, _, interface = line.split()
        if flags == "0x0" or interface == _wan(files):
            continue
        radio, name = wifi.get(mac, {}), names.get(mac, "*")
        clients.append({
            "address": address, "name": None if name == "*" else name, "mac": mac,
            "connection": "wifi" if radio else "wired, or another access point" if radios else None,
            "signal_dbm": radio.get("signal"), "downloaded_bytes": radio.get("bytes", {}).get("tx"),
            "uploaded_bytes": radio.get("bytes", {}).get("rx")})
    return clients


def _delays(text: str, sent: int) -> dict:
    """Loss and delay from what ping prints. On every system the line of an answer names its TTL and its time."""
    answers = [re.search(r"[=<]\s?([\d.]+)\s?ms", line) for line in text.splitlines() if "ttl" in line.lower()]
    times = [float(one[1]) for one in answers if one]
    return {"lost_pct": round(100 * (sent - len(times)) / sent), "worst_ms": max(times, default=None),
            "average_ms": round(sum(times) / len(times), 1) if times else None}


def _ping(address: str) -> dict:
    if not shutil.which("ping"):
        raise ExperimentError("The ping program is missing. Next: install it, then co router check")
    count = ["-n", "20"] if sys.platform == "win32" else ["-c", "20", "-i", "0.2"]
    done = subprocess.run(["ping", *count, address], capture_output=True, text=True, errors="replace", timeout=120)
    return _delays(done.stdout, 20)


def _bad(step: dict, slow_ms: int) -> bool:
    return step["lost_pct"] >= 10 or step["average_ms"] > slow_ms


def _traffic(before: dict, after: dict) -> dict:
    """How fast the line was used between two snapshots, and the Wi-Fi device that used the most."""
    seconds = float(after["/proc/uptime"].split()[0]) - float(before["/proc/uptime"].split()[0])
    down, up = (round((late - early) * 8 / seconds / 1e6, 2) for early, late in zip(_bytes(before), _bytes(after)))
    first, last = ({one["name"] or one["address"]: (one["downloaded_bytes"] or 0) + (one["uploaded_bytes"] or 0)
                    for one in _ssh_clients(files) if one["connection"] == "wifi"} for files in (before, after))
    moved = {name: last[name] - first[name] for name in last.keys() & first.keys() if last[name] > first[name]}
    return {"down_mbps": down, "up_mbps": up, "busiest_wifi_device": max(moved, key=moved.get, default=None)}


def _is_unifi(provider: Optional[str]) -> bool:
    from ....environment import load_environment, setting

    if provider not in (None, "unifi", "asus", "openwrt"):
        raise ExperimentError("--provider is unifi, asus or openwrt. Next: co router status --help")
    load_environment()
    return provider == "unifi" or (provider is None and bool(setting("UNIFI_URL")))


def _target(to: str) -> str:
    if not _ipv4(to):  # it becomes part of a command on the router
        raise ExperimentError(f"--to {to} is not an address such as 1.1.1.1. Next: co router check")
    return to


@router_app.command("status", epilog="Example: co router status  |  co router status --provider unifi")
def router_status(to: str = TO, provider: Optional[str] = PROVIDER):
    """Say how long the router is up, how loaded it is, and whether it reaches the internet. For UniFi, list each device with its state. Read-only."""
    if _is_unifi(provider):
        emit({"devices": unifi.devices(), "note": "UniFi does not say whether the internet works. Next: co router check"})
        return
    files = _snapshot(_ssh(f"{SNAPSHOT}; echo '== ping'; ping -c 3 {_target(to)}"))
    answer = {"name": files["/proc/sys/kernel/hostname"], "up_seconds": round(float(files["/proc/uptime"].split()[0])),
              "load_1min": float(files["/proc/loadavg"].split()[0]), "internet": _delays(files["ping"], 3)["lost_pct"] < 100}
    if files["sshd"] == "1":
        answer["warning"] = ("SSH is open to the internet (LAN & WAN). Next: on the router's page, set Administration > "
                             "System > Enable SSH to LAN only")
    emit(answer)


@router_app.command("clients", epilog="Example: co router clients  |  co router clients --provider asus")
def router_clients(provider: Optional[str] = PROVIDER):
    """List who is connected: name, address, Wi-Fi or wired, and traffic where the router tells it. It never shows which sites someone visits. Read-only."""
    if not _is_unifi(provider):
        emit({"clients": _ssh_clients(_snapshot(_ssh(SNAPSHOT))),
              "note": "A device that left a few minutes ago can still be listed. null means the router does not tell."})
        return
    found = [{"site": site.get("name"), **one} for site in unifi.pages("sites")
             for one in unifi.pages(f"sites/{site['id']}/clients")]
    emit({"clients": found, "note": "UniFi's official API does not give the traffic of a device."})


@router_app.command("check", epilog="Example: co router check  |  co router check --to 223.5.5.5")
def router_check(to: str = TO, provider: Optional[str] = PROVIDER,
                 line_mbps: Optional[float] = typer.Option(None, min=0.1, help="The download speed you pay for, in Mbit/s")):
    """Measure each step for about ten seconds and name the slow one: this computer to the router, or the router to the internet. With --line-mbps it also says when the line is full. It sends small pings only. Read-only."""
    to, is_unifi = _target(to), _is_unifi(provider)
    here = _ping(urlparse(own_server("UNIFI_URL")).hostname if is_unifi else _ssh_target()[1])
    answer = {"slow_step": HERE, "this_computer_to_router": here}
    if here["lost_pct"] == 100:
        emit({**answer, "note": "The router did not answer at all. Is it on, and is this computer on its network?"})
        return
    if is_unifi:
        line = _ping(to)
        uplink = next((one["uplink"] for one in unifi.devices() if unifi.is_gateway(one)), None)
        traffic = {"down_mbps": uplink["rxRateBps"] / 1e6, "up_mbps": uplink["txRateBps"] / 1e6} if uplink else None
    else:
        before, pinged, after = _ssh(f"{SNAPSHOT}; echo '####'; ping -c 10 {to}; echo '####'; {SNAPSHOT}").split("####")
        line, traffic = _delays(pinged, 10), _traffic(_snapshot(before), _snapshot(after))
    full = line_mbps and traffic and traffic["down_mbps"] >= 0.8 * line_mbps
    answer["slow_step"] = HERE if _bad(here, 30) else FULL if full else LINE if _bad(line, 150) else None
    note = NOTES[answer["slow_step"]]
    if line_mbps and not traffic:
        note = "The router did not tell its traffic, so --line-mbps could not be judged. " + note
    emit({**answer, "router_to_internet": line, "traffic": traffic, "note": note})

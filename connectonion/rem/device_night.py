"""Owner-selected device checks, independent of model turns and upgrade outcomes."""

from datetime import datetime
import json
from pathlib import Path
import subprocess
from threading import Timer

from .auto_upgrade import DailyUpgradeScheduler, read_upgrade_config
from .files import RemError, read_json, write_json


class DeviceNight(DailyUpgradeScheduler):
    label = "ai.openonion.co-devices"
    description = "REM nightly device discovery and mutual verification"
    subcommand = ["rem", "--json", "devices", "nightly", "run", "--scheduled"]

    def schedule(self):
        hour, minute = map(int, read_upgrade_config()["time"].split(":"))
        hour, minute = divmod((hour * 60 + minute + 15) % 1440, 60)
        return self.install(hour=hour, minute=minute)


def _path(name):
    return Path.home() / ".co" / f"device-{name}.json"


def settings():
    return read_json(_path("night"), {"gmail": False, "peers": {}, "enabled": False})


def enable(local, route=None, *, outlook=False):
    config = settings()
    if config.get("local", local) != local:
        raise RemError("Local identity changed. Disable nightly checks before enrolling again.")
    if route is None:
        config["outlook" if outlook else "gmail"] = True
    else:
        config["peers"][route["peer"]] = route
    job = DeviceNight().schedule()
    config.update(local=local, enabled=True, time=job["time"])
    write_json(_path("night"), config)
    return job["time"]


def disable():
    write_json(_path("night"), {"enabled": False, "gmail": False, "peers": {}})
    DeviceNight().uninstall()
    return {"enabled": False}


def status():
    return {"config": settings(), "job": DeviceNight().describe(), "last": read_json(_path("last"), {})}


def _check(args):
    # A broken provider or an offline peer must not take down other checks.
    cmd = [*DeviceNight()._co_cmd(), "rem", "--json", "devices", *args]
    with subprocess.Popen(cmd, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as process:
        deadline = Timer(120, process.kill)
        deadline.daemon = True
        deadline.start()
        output, _ = process.communicate()
        deadline.cancel()
    if process.returncode:
        reason = "check failed"
        if process.returncode == -9:
            reason = "timed out"
        elif "fresh signed cards" in output:
            reason = "missing or expired device cards"
        elif "revoked" in output:
            reason = "device revoked"
        elif "Gmail" in output:
            reason = "Gmail unavailable"
        elif "Missing or oversized device reply" in output:
            reason = "no valid peer reply"
        return {"ok": False, "reason": reason}
    return json.loads(output)


def _scan(check, outlook=False):
    result = check(["scan", "--outlook"] if outlook else ["scan"])
    if not result["ok"]:
        return result
    data = result["data"]
    return {"ok": True, "published": data["published"], "discovered": len(data["devices"]),
            "awaiting_approval": sum(bool(row["question"]) for row in data["devices"]),
            "ignored": data["ignored"], "deferred": data["deferred"]}


def _verify(route, check):
    args = ["verify", route["peer"], "--ssh", route["ssh"], "--remote-co", route["remote_co"]]
    if route["ssh_only"]:
        args.append("--ssh-only")
    if route.get("outlook"):
        args.append("--outlook")
    result = check(args)
    if not result["ok"]:
        return {"peer": route["peer"], **result}
    return {"peer": route["peer"], "ok": True, "sealed_ping": result["data"]["sealed_ping"],
            "same_google_account": result["data"]["same_google_account"],
            "same_microsoft_account": result["data"].get("same_microsoft_account")}


def run(local, *, scheduled=False, check=_check):
    config = settings()
    if not config["enabled"]:
        raise RemError("No nightly checks enabled. Use scan --nightly or verify --nightly.")
    result = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "scheduled": scheduled}
    if config["local"] != local:
        result.update(ok=False, reason="Local identity changed. Re-enroll before checking devices.")
    else:
        gmail = _scan(check) if config["gmail"] else None
        outlook = _scan(check, True) if config.get("outlook") else None
        peers = [_verify(route, check) for route in config["peers"].values()]
        ok = (gmail is None or gmail["ok"]) and (outlook is None or outlook["ok"]) and all(row["ok"] for row in peers)
        result.update(ok=ok, gmail=gmail, outlook=outlook, peers=peers)
    write_json(_path("last"), result)
    return result

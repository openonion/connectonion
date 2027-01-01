"""co dji (#4222): devices, routes, flights and photos from DJI FlightHub 2, through DJI's OpenAPI 2.0. It only reads.

The API can also start flights and steer them. Nothing here does.
"""

import ipaddress
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import typer

from .api import ExperimentError, emit, group, key, own_server, request

ADDRESSES = "https://api-openapi.dji.com, https://es-flight-api-us.djigate.com or https://es-flight-api-cn.djigate.com"
KEY_PLACE = "FlightHub 2 > My Organization > Organization Settings > OpenAPI (in older versions FlightHub Sync) > Organization Key"
URLS_LAST = 600  # seconds; DJI signs the photo addresses for 15 minutes

dji_app = group(
    "dji", "DJI FlightHub 2: devices, routes, flights and photos.",
    "DJI_FLIGHTHUB_KEY and DJI_FLIGHTHUB_URL, see docs/cli/dji.md", "projects",
    writes="Read-only in FlightHub 2: no command starts, stops or steers a flight. photos can save files on this computer. "
           "For DJI's enterprise drones and docks in its public cloud; a Mini or an Air is not in FlightHub 2.")
PROJECT = typer.Option(..., "--project", help="Project ID, from co dji projects")


def _setting(name: str, missing: str) -> str:
    from ....environment import load_environment, setting

    load_environment()
    if not setting(name):
        raise ExperimentError(f"{name} is missing. {missing}")
    return own_server(name) if name.endswith("URL") else key(name)


def _server() -> str:
    return _setting("DJI_FLIGHTHUB_URL", f"DJI names these: {ADDRESSES}. Ask DJI which one holds your organization. "
                                         "Next: co env set DJI_FLIGHTHUB_URL <address>")


def _get(path: str, project: str = None, **params) -> tuple:
    """(rows, how many there are in all). DJI answers HTTP 200 with a code of its own when it refuses, and null for no rows."""
    token = _setting("DJI_FLIGHTHUB_KEY", f"Copy it in {KEY_PLACE}. Next: co env set DJI_FLIGHTHUB_KEY <key> --secret")
    headers = {"X-User-Token": token, "X-Language": "en", **({"X-Project-Uuid": _id(project)} if project else {})}
    try:
        answer = request(f"{_server()}/openapi/v2.0/{path}", headers=headers, params=params)
    except httpx.HTTPError as error:
        raise ExperimentError(f"FlightHub 2 did not answer ({type(error).__name__}). Next: check DJI_FLIGHTHUB_URL")
    except ExperimentError as error:
        if error.status not in (401, 403):
            raise
        raise ExperimentError(f"FlightHub 2 refused the key or this project (HTTP {error.status}). Next: check the project with "
                              f"co dji projects, or copy the key again: {KEY_PLACE}")
    if not isinstance(answer, dict) or answer.get("code") != 0 or not isinstance(answer.get("data"), dict):
        answer = answer if isinstance(answer, dict) else {}
        if answer.get("code") == 219021:
            raise ExperimentError("FlightHub 2 has no recordings to list for this flight: the ID is wrong, or somebody flew it by "
                                  "hand. Next: co dji flights, and take one of kind automated; the others are in FlightHub 2")
        raise ExperimentError(f"FlightHub 2 answered: {answer.get('message') or 'nothing it documents'} "
                              f"(code {answer.get('code')}). Next: check the IDs with co dji projects and co dji flights")
    rows = answer["data"].get("list") or []
    return rows, (answer["data"].get("pagination") or {}).get("total") or len(rows)


def _id(value: str) -> str:
    if not re.fullmatch(r"[0-9A-Za-z-]{8,64}", value):
        raise ExperimentError(f"{value} is not an ID. Next: co dji projects, or co dji flights --project <ID>")
    return value


def _moment(text: str) -> int:
    """7d, or a day such as 2026-12-01 in this computer's time zone, as Unix seconds."""
    try:
        if re.fullmatch(r"[1-9]\d{0,3}d", text):
            return int((datetime.now(timezone.utc) - timedelta(days=int(text[:-1]))).timestamp())
        return int(datetime.strptime(text, "%Y-%m-%d").astimezone().timestamp())
    except (ValueError, OverflowError, OSError):
        raise ExperimentError(f"{text} is not a time. Next: write 7d for seven days, or a day such as 2026-12-01")


@dji_app.command("projects", epilog="Example: co dji projects")
def projects():
    """List the organization's projects with their IDs. Read-only."""
    emit({"projects": [{"id": one["uuid"], "name": one.get("name"), "about": one.get("introduction")}
                       for one in _get("project", usage="simple")[0]]})


def _devices(project: str) -> list:
    """DJI groups a dock with its drone. One row for each here, with the number that DJI filters flights by."""
    return [{"serial": one["sn"], "name": one.get("callsign"), "model": (one.get("device_model") or {}).get("name"),
             "kind": (one.get("device_model") or {}).get("class"), "online": one.get("device_online_status")}
            for pair in _get("project/device", project)[0] for one in map(pair.get, ("gateway", "dock", "drone")) if one]


@dji_app.command("devices", epilog="Example: co dji devices --project 93df839d-ae74-4f04-842e-2f1f81c89a66")
def devices(project: str = PROJECT):
    """List a project's docks and drones, and whether each is online. Read-only."""
    emit({"devices": _devices(project)})


@dji_app.command("routes", epilog="Example: co dji routes --project 93df839d-ae74-4f04-842e-2f1f81c89a66")
def routes(project: str = PROJECT):
    """List a project's flight routes, the last changed first. Read-only."""
    rows = sorted(_get("wayline", project)[0], key=lambda one: one.get("update_time") or 0, reverse=True)
    emit({"routes": [{"id": one["id"], "name": one.get("name"), "kinds": one.get("template_types"), "bytes": one.get("size")} for one in rows]})


@dji_app.command("flights", epilog="Example: co dji flights --project 93df839d-ae74-4f04-842e-2f1f81c89a66 --since 7d")
def flights(
    project: str = PROJECT,
    since: str = typer.Option("7d", help="7d for the last seven days, or a first day such as 2026-12-01"),
    until: str = typer.Option(None, help="Last day, such as 2026-12-07; otherwise now"),
    device: str = typer.Option(None, help="Serial number of one dock or drone; otherwise all of the project's"),
):
    """List flights with status, times, waypoints done, photos and what went wrong. Read-only."""
    first, last = _moment(since), _moment(until) + 86_399 if until else int(time.time())
    if first >= last:
        raise ExperimentError("--since is after --until. Next: swap them")
    serials = [_id(device)] if device else sorted({one["serial"] for one in _devices(project)})
    # Without a serial number DJI answers with an empty list, as if nothing had flown.
    found, total = _get("flight-task/list", project, sn=",".join(serials), begin_at=first, end_at=last) if serials else ([], 0)
    emit({"flights": [{
        "id": one["uuid"], "name": one.get("name"), "status": one.get("status"), "device": one.get("sn"),
        "route": one.get("wayline_uuid"), "kind": one.get("flight_type"), "planned": one.get("begin_at"), "started": one.get("run_at"),
        "ended": one.get("completed_at"), "waypoints": f"{one.get('current_waypoint_index')} of {one.get('total_waypoints')}",
        "photos": one.get("media_upload_status"), "problems": [bad.get("message") for bad in one.get("exceptions") or []],
    } for one in found], "in_all": total, **({"note": "FlightHub 2 sends 100 at most. Next: fewer days, or one --device"}
                                                   if total > len(found) else {})})


def _media(flight: str, project: str) -> dict:
    """File name to size, kind and address. Two files of one name keep both, the second with its ID."""
    files = {}
    for one in _get(f"flight-task/{_id(flight)}/media", project)[0]:
        stem, suffix = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(one.get("name"))), "." + str(one.get("suffix")).lstrip(".")
        name = stem if stem.lower().endswith(suffix.lower()) else stem + suffix
        files[f"{one['uuid']}_{name}" if name in files else name] = one
    return files


def _fetch(url: str, target: Path, size: int) -> None:
    """Save one file whole or not at all. The address is signed, so the organization key does not go with it."""
    parsed, own = urlparse(url or ""), urlparse(_server()).hostname
    try:
        outside = ipaddress.ip_address(parsed.hostname or "").is_global
    except ValueError:
        outside = "." in (parsed.hostname or "")
    if parsed.hostname != own and not (outside and parsed.scheme == "https"):
        raise ExperimentError("FlightHub 2 gave an address inside this network or without https. Next: download it in FlightHub 2")
    part, got = target.with_name(target.name + ".part"), 0
    try:
        with httpx.stream("GET", url, timeout=60) as answer, part.open("wb") as file:
            answer.raise_for_status()
            for piece in answer.iter_bytes():
                got += len(piece)
                if got > size:
                    break
                file.write(piece)
        if got != size:
            raise ExperimentError(f"{target.name} did not arrive whole. Next: the same command again, it goes on from here")
        part.rename(target)
    except httpx.HTTPError as error:
        raise ExperimentError(f"{target.name} stopped ({type(error).__name__}). Next: the same command again, it goes on from here")
    finally:
        part.unlink(missing_ok=True)


@dji_app.command("photos", epilog="Example: co dji photos 1f0c6c3a-5d0e-4c0f-9f5e-0a4c2b1d7e88 "
                                  "--project 93df839d-ae74-4f04-842e-2f1f81c89a66 --out site-a")
def photos(
    flight: str = typer.Argument(..., help="Flight ID, from co dji flights"),
    project: str = PROJECT,
    out: Path = typer.Option(None, help="Folder to save them in; otherwise they are only listed"),
    videos: bool = typer.Option(False, "--videos", help="Take the videos too; they can be large"),
):
    """List what a flight along a route recorded. Writes the photos to a folder with --out, and skips those already there."""
    files, asked = _media(flight, project), time.monotonic()
    wanted = [name for name, one in files.items() if one.get("file_type") in ("image", *(["video"] if videos else []))]
    kinds = {kind: sum(one.get("file_type") == kind for one in files.values()) for kind in {one.get("file_type") for one in files.values()}}
    if not out:
        emit({"found": kinds, "files": [{"name": name, "bytes": files[name].get("size"), "taken": files[name].get("create_at")}
                                        for name in wanted]})
        return
    folder, saved, there = out.expanduser(), [], []
    folder.mkdir(parents=True, exist_ok=True)
    for name in wanted:
        target, size = folder / name, files[name].get("size") or 0
        if target.exists() and target.stat().st_size == size:
            there.append(name)
            continue
        if target.exists():
            raise ExperimentError(f"{target} is another file of that name. Next: another folder with --out")
        if time.monotonic() - asked > URLS_LAST:
            files, asked = {**files, **_media(flight, project)}, time.monotonic()
        _fetch(files[name].get("original_url"), target, size)
        saved.append(name)
    emit({"folder": str(folder), "saved": saved, "already_there": len(there), "found": kinds})

"""Garmin Connect (#4289): a person's own activities, sleep and heart rate, through Garmin's Personal API.

The paths are those of Garmin's own client, github.com/garmin/connect-personal-api-python.
"""

import base64
import json
import sys
import time
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, cache_name, emit, group, key, request, with_cached_token

API = "https://personal.connectapi.garmin.com"
KEYS = "https://connect.garmin.com/app/settings/personalApiToken"
PRIVATE = "What this prints goes to the model your agent uses; Garmin leaves that choice to you."
BIGGEST = 200 * 1024 * 1024  # an activity file is a few MB at most

garmin_app = group(
    "garmin",
    "Garmin Connect: your own activities, sleep and heart rate.",
    f"make a key at {KEYS} (it lasts 30 days to one year), then co env set GARMIN_PERSONAL_API_KEY <key> --secret. "
    f"This is health data. {PRIVATE} Garmin allows personal, non-commercial use only",
    "activities --since 2026-12-01",
    writes="Read-only at Garmin; activity --output writes one file where you say. No copy is kept.",
)


def _day(value: Optional[str], name: str) -> Optional[str]:
    try:
        return date.fromisoformat(value).isoformat() if value else None
    except ValueError:
        raise typer.BadParameter(f"{name} is a day such as 2026-12-24.") from None


def _days(first: str, last: Optional[str], names: tuple) -> dict:
    start = _day(first, names[0])
    end = _day(last, names[1]) or start
    if start > end:
        raise typer.BadParameter(f"{names[0]} must be on or before {names[1]}.")
    return {"startDate": start, "endDate": end}


def _new_token(secret: str) -> dict:
    """Trade the key for a token. Garmin lets it live 24 hours, or less when the key itself ends sooner."""
    try:
        token = request(f"{API}/personalapitoken-service/personal-api/personal-api-key/token", method="POST",
                        headers={"Authorization": f"ApiKey {secret}"}, raw=True).strip()
    except ExperimentError as error:
        if error.status not in (400, 401, 403):
            raise
        raise ExperimentError(f"Garmin refused the key: it has ended, was deleted, or was copied wrongly. "
                              f"Next: make a new one at {KEYS}, then co env set GARMIN_PERSONAL_API_KEY <key> --secret") from None
    try:
        middle = token.split(".")[1]
        left = json.loads(base64.urlsafe_b64decode(middle + "=" * (-len(middle) % 4)))["exp"] - time.time()
    except (IndexError, KeyError, TypeError, ValueError):
        raise ExperimentError("Garmin answered the key with something that is no token. Next: run it again later") from None
    if left < 23 * 3600:
        print(f"Your Garmin key ends in {max(0, round(left / 3600))} hours. Make a new one at {KEYS}", file=sys.stderr)
    return {"access_token": token, "expires_in": left}


def garmin(path: str, accept: str = "application/json", **kwargs):
    secret = key("GARMIN_PERSONAL_API_KEY")
    try:
        return with_cached_token(cache_name("garmin", secret), lambda: _new_token(secret),
                                 lambda token: request(API + path, token=token, headers={"Accept": accept}, **kwargs), retry=True)
    except json.JSONDecodeError:
        raise ExperimentError("Garmin sent a page instead of data, as sites do during repairs. Next: run it again later") from None


def _show(answer) -> None:
    if isinstance(answer, dict) and answer.get("status") == 204 or answer in ([], {}):
        print("Garmin has nothing for these days. A day appears after the watch has synced.", file=sys.stderr)
        answer = []
    emit(answer)


def _number(value: str) -> str:
    if not value.isascii() or not value.isdigit():
        raise typer.BadParameter("An activity ID is a number, from co garmin activities.")
    return value


@garmin_app.command("activities", epilog="Example: co garmin activities --since 2026-12-01 --type running")
def activities(
    since: Optional[str] = typer.Option(None, help="First day, YYYY-MM-DD"),
    until: Optional[str] = typer.Option(None, help="Last day, YYYY-MM-DD"),
    kind: Optional[str] = typer.Option(None, "--type", help="Garmin's activity type, such as running or cycling"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=100, help="Activities to return"),
    start: int = typer.Option(0, min=0, help="Activities to skip, for the next page"),
):
    """List your runs, rides and other activities, with their IDs. Read-only."""
    found = garmin("/activitylist-service/activities/search/activities", params={
        "start": start, "limit": limit, "startDate": _day(since, "--since"), "endDate": _day(until, "--until"),
        "activityType": kind})
    _show(found)
    if isinstance(found, list) and len(found) == limit:
        print(f"There may be more. Next: the same command with --start {start + limit}", file=sys.stderr)


@garmin_app.command("activity", epilog="Example: co garmin activity 123456789 --output run.fit")
def activity(
    activity_id: str = typer.Argument(..., help="Activity ID from activities"),
    output: Optional[Path] = typer.Option(None, help="Save the original recording here instead, for example run.fit"),
    force: bool = typer.Option(False, "--force", help="Replace a file that is already there"),
):
    """Read one activity in detail, or with --output download its original file. Writes only that file."""
    number = _number(activity_id)
    if not output:
        _show(garmin(f"/activity-service/activity/{number}"))
        return
    target = output.expanduser()
    if target.exists() and not force:
        raise ExperimentError(f"{target} is already there. Next: choose another name, or add --force")
    if not target.parent.is_dir():
        raise ExperimentError(f"The folder {target.parent} does not exist. Next: create it, or choose another")
    answer = garmin(f"/download-service/files/activity/{number}", whole=True, timeout=120,
                    accept="application/zip, application/x-zip-compressed, application/octet-stream")
    name, content = _recording(answer.content, target.suffix.lower())
    target.write_bytes(content)
    emit({"saved": str(target), "original": name, "bytes": len(content)})


def _recording(packed: bytes, wanted: str) -> tuple:
    """Garmin sends the recording inside a ZIP; return its name and content, or the ZIP when .zip was asked for."""
    if wanted == ".zip":
        return "the whole ZIP", packed
    try:
        with zipfile.ZipFile(BytesIO(packed)) as archive:
            files = [item for item in archive.infolist() if not item.is_dir()]
            if len(files) != 1 or not files[0].filename.lower().endswith(wanted or "."):
                names = ", ".join(item.filename for item in files) or "nothing"
                raise ExperimentError(f"The original holds {names}, which does not fit that name. "
                                      "Next: use the same ending, or save it as .zip")
            if files[0].file_size > BIGGEST:
                raise ExperimentError("The recording is over 200 MB. Next: save it as .zip")
            return files[0].filename, archive.read(files[0])
    except zipfile.BadZipFile:
        raise ExperimentError("Garmin's answer is not a ZIP file. Next: run it again, or save it as .zip to look at it") from None


SINCE = typer.Option(..., help="First day, YYYY-MM-DD")
DAY = typer.Option(..., help="The day, YYYY-MM-DD")


@garmin_app.command("sleep", epilog="Example: co garmin sleep --since 2026-12-01 --until 2026-12-07")
def sleep(since: str = SINCE, until: Optional[str] = typer.Option(None, help="Last day; today when left out")):
    """Read one sleep summary for each night. Read-only."""
    _show(garmin("/sleep-service/sleep/dailySleepSummariesByDate",
                 params=_days(since, until or date.today().isoformat(), ("--since", "--until"))))


@garmin_app.command("health", epilog="Example: co garmin health --day 2026-12-24")
def health(day: str = DAY, until: Optional[str] = typer.Option(None, help="Last day, to read several")):
    """Read the summary of a day: what Garmin counted, such as steps and heart rate. Read-only."""
    _show(garmin("/usersummary-service/v2/dailysummaries", params=_days(day, until, ("--day", "--until"))))


@garmin_app.command("heart", epilog="Example: co garmin heart --day 2026-12-24")
def heart(day: str = DAY):
    """Read your heart rate through one day. The answer is long; health has the short one. Read-only."""
    _show(garmin("/wellness-service/wellness/dailyHeartRate", params={"date": _day(day, "--day")}))

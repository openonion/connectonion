"""School (#4292): what is due, from the private calendar link that Canvas and Moodle give each student."""

import ipaddress
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import typer

from .api import ExperimentError, emit, group, request

school_app = group(
    "school",
    "What is due at school, from Canvas or Moodle.",
    "copy your calendar link (Canvas: Calendar > Calendar Feed; Moodle: Calendar > Import or export calendars > Export, "
    "with Recent and next 60 days, then Get calendar URL) and run co school add with it. No key and no approval from "
    "the school is needed. Whoever has the link can read the calendar, so co keeps it encrypted and never prints it",
    "due --days 7",
    writes="Read-only at the school: it cannot hand anything in and does not know what was handed in. add Writes the "
           "link to co's encrypted settings.",
)

SETTING = "SCHOOL_CALENDAR"
# What a Moodle link leaves out. The student chose this when making the link, and it is in the link itself.
SHORT_LINKS = {"weeknow": "this week", "weeknext": "next week", "monthnow": "this month", "monthnext": "next month"}
FOREIGN = "This calendar was not written by Canvas or Moodle, and only theirs can be read here. Next: co school --help"
AGAIN = "Next: copy the link from the school's calendar page again, then co school add \"<link>\" --replace, with its --child label"

Child = typer.Option(None, help="Label of the calendar, such as a child's name; needed for the second calendar and on")


def _setting_name(child: Optional[str]) -> str:
    if child is None:
        return SETTING
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,30}", child):
        raise ExperimentError(f"{child} cannot be a label. Use English letters and digits, such as mia. "
                              "Next: co school add --help")
    return f"{SETTING}_{child.upper()}"


def _saved(child: Optional[str] = None) -> dict:
    """{label or None: link}: every saved calendar, or the one asked for."""
    from ....environment import global_config_dir, load_environment, setting
    from ....secret_store import stored_names

    load_environment()
    known = {name.upper() for name in [*stored_names(global_config_dir()), *os.environ]}
    names = sorted(name for name in known if name == SETTING or name.startswith(f"{SETTING}_"))
    links = {name.removeprefix(SETTING).lstrip("_").lower() or None: setting(name) for name in names}
    if not links:
        raise ExperimentError('No school calendar is saved. Next: co school add "<calendar link from Canvas or Moodle>"')
    if child is None:
        return links
    if child.lower() not in links:
        raise ExperimentError(f"No calendar is saved for {child}. Saved: {', '.join(name or '(no label)' for name in links)}. "
                              f'Next: co school add "<link>" --child {child}')
    return {child.lower(): links[child.lower()]}


def _public(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))


def _fetch(link: str) -> str:
    """The calendar file. Errors never repeat the link: it works like a password."""
    parts = urlsplit(re.sub("^webcal:", "https:", link.strip()))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ExperimentError(f"That is not a web link. {AGAIN}")
    if parts.scheme == "http" and _public(parts.hostname):
        raise ExperimentError("That link is not encrypted, and it works like a password. Next: use the same link with https://")
    try:
        text = request(parts._replace(query="").geturl(), params=dict(parse_qsl(parts.query)), raw=True, timeout=60)
    except httpx.TransportError as error:
        raise ExperimentError(f"{parts.hostname} is not answering ({type(error).__name__}). Next: try again later") from None
    except ExperimentError as error:
        raise ExperimentError(f"{parts.hostname} did not give the calendar (HTTP {error.status}). {AGAIN}") from None
    if not text.startswith("BEGIN:VCALENDAR"):  # Moodle answers a link that was reset with 200 and a sentence
        raise ExperimentError(f"{parts.hostname} answered, but not with a calendar. The link may have been reset, or be the "
                              f"address of a page. {AGAIN}")
    return text


def _when(value: str):
    """A UTC time, or a date. Canvas and Moodle write nothing else, so anything else is another calendar."""
    if re.fullmatch(r"\d{8}T\d{6}Z", value):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d").date()
    raise ExperimentError(FOREIGN)


def _events(text: str) -> list:
    """Each event as {NAME: value}. Long lines are folded: the next one starts with a space or a tab."""
    found = []
    for line in re.sub(r"\r?\n[ \t]", "", text).split("\n"):
        name, _, value = line.rstrip("\r").partition(":")
        name = name.split(";")[0]
        if (name, value) == ("BEGIN", "VEVENT"):
            found.append({})
        elif name == "RRULE":
            raise ExperimentError(FOREIGN)  # Canvas and Moodle write every date out.
        elif found:
            found[-1][name] = re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value)
    return found


def _item(event: dict, child: Optional[str], zone) -> dict:
    """One event for the agent. Its span, for choosing and sorting, stays under "_"."""
    start = _when(event["DTSTART"])
    title, course = event.get("SUMMARY", "").strip(), event.get("CATEGORIES")
    if not course and (code := re.fullmatch(r"(.+) \[(.+?)\]", title, re.S)):  # Canvas puts the course there
        title, course = code.groups()
    item = {"id": event["UID"], "title": title, "course": course, **({"child": child} if child else {})}
    if type(start) is date:
        item["when"] = start.isoformat()
        homework = event["UID"].startswith(("event-assignment", "event-sub-assignment"))
        item["time"] = "23:59, in the course's time zone" if homework else "all day"
        last = first = datetime.combine(start, time(23, 59)).replace(tzinfo=zone).astimezone(zone)
    else:
        first, last = start.astimezone(zone), _when(event.get("DTEND", event["DTSTART"])).astimezone(zone)
        item["when"] = first.isoformat(timespec="minutes")
        if last > first:
            item["ends"] = last.isoformat(timespec="minutes")
    if event.get("LOCATION"):
        item["place"] = event["LOCATION"]
    return {**item, "_": (first, last)}


def _zone(name: Optional[str]):
    try:
        return ZoneInfo(name) if name else None  # None is this computer's own time zone
    except (ZoneInfoNotFoundError, ValueError):
        raise ExperimentError(f"{name} is not a time zone. It looks like Australia/Sydney. Next: co school due --help")


def _notes(links: dict) -> list:
    notes = ["The calendar does not say what was handed in already."]
    for child, link in links.items():
        held = SHORT_LINKS.get(dict(parse_qsl(urlsplit(link).query)).get("preset_time"))
        if held:
            notes.append(f"The Moodle link{f' for {child}' if child else ''} holds only {held}, whatever --days says. For "
                         "more, export with Recent and next 60 days in Moodle and save that link with co school add --replace.")
    return notes


@school_app.command("add", epilog='Example: co school add "https://school.example/feeds/calendars/user_x.ics"  |  '
                                  'co school add "<link>" --child mia')
def add(
    link: str = typer.Argument(..., help="Calendar link from Canvas or Moodle, in quotes"),
    child: Optional[str] = Child,
    replace: bool = typer.Option(False, "--replace", help="Take the place of the link saved under the same label"),
):
    """Reads the calendar once to check the link, then Writes the link to co's encrypted settings on this computer."""
    from ....environment import global_config_dir
    from ....secret_store import SecretStoreError, put, stored_names

    name = _setting_name(child)
    if name.lower() in stored_names(global_config_dir()) and not replace:
        raise ExperimentError(f"A calendar is saved under {child or 'no label'} already. Next: add --child <label> to keep "
                              "both, or --replace")
    items = [_item(event, child, None) for event in _events(_fetch(link))]
    try:
        put(global_config_dir(), name, link.strip())
    except SecretStoreError as error:
        raise ExperimentError(str(error)) from None
    emit({"saved": name, "items": len(items), "notes": _notes({child: link}), "next": "co school due --days 7"})


@school_app.command("remove", epilog="Example: co school remove --child mia")
def remove(child: Optional[str] = Child):
    """Removes a saved link from this computer. The link itself keeps working until it is reset at the school."""
    from ....environment import global_config_dir
    from ....secret_store import drop

    if not drop(global_config_dir(), _setting_name(child)):
        raise ExperimentError(f"No calendar is saved under {child or 'no label'}. Next: co school due")
    emit({"removed": _setting_name(child)})


@school_app.command("due", epilog="Example: co school due --days 7  |  co school due --course COMP9900  |  co school due --child mia")
def due(
    days: int = typer.Option(7, min=1, max=365, help="How many days ahead, today not counted"),
    course: Optional[str] = typer.Option(None, help="Only courses whose short name contains this"),
    child: Optional[str] = Child,
    tz: Optional[str] = typer.Option(None, help="Time zone such as Australia/Sydney; without it, this computer's"),
):
    """List what is due from now on, soonest first: assignments, quizzes opening and closing, exams and classes. An item with "ends" lasts until then. Read-only."""
    zone, links = _zone(tz), _saved(child)
    now = datetime.now(timezone.utc).astimezone(zone)
    until = (now + timedelta(days=days)).date()
    items = [_item(event, label, zone) for label, link in links.items() for event in _events(_fetch(link))]
    items = [item for item in items if item["_"][1] >= now and item["_"][0].date() <= until
             and (not course or course.lower() in (item["course"] or "").lower())]
    items.sort(key=lambda item: item["_"])
    emit({"now": now.isoformat(timespec="minutes"), "until": until.isoformat(),
          "items": [{name: value for name, value in item.items() if name != "_"} for item in items], "notes": _notes(links)})


@school_app.command("show", epilog="Example: co school show event-assignment-101")
def show(
    item: str = typer.Argument(..., help="ID from due"),
    child: Optional[str] = Child,
    tz: Optional[str] = typer.Option(None, help="Time zone such as Australia/Sydney; without it, this computer's"),
):
    """Read one item with the teacher's text and the link to it. Read-only."""
    zone = _zone(tz)
    for label, link in _saved(child).items():
        for event in _events(_fetch(link)):
            if event["UID"] == item:
                about = _item(event, label, zone)
                del about["_"]
                emit({**about, "text": event.get("DESCRIPTION", "").strip(), "link": event.get("URL")})
                return
    raise ExperimentError(f"No item {item} in the calendar now. Next: co school due --days 60")

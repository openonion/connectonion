"""Calendars that speak CalDAV (#4318): iCloud, Fastmail, Nextcloud, and servers at schools and companies.

The protocol is spoken here with httpx. The Python caldav library depends on urllib3-future, which takes the place of
the urllib3 that requests uses, for all of co. icalendar and recurring-ical-events read the events themselves.
"""

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as Record
from typing import Optional
from urllib.parse import unquote, urljoin, urlparse
from xml.etree import ElementTree
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, own_server

caldav_app = group(
    "caldav",
    "Calendars that are not Google or Outlook: iCloud, Fastmail, Nextcloud, or a CalDAV server at work or school.",
    "pip install 'connectonion\\[caldav]', then co env set CALDAV_URL <icloud, fastmail or the server's https address>, "
    "co env set CALDAV_USERNAME <name or email>, and co env set CALDAV_PASSWORD <app password> --secret",
    "list --days 7",
)

KNOWN = {"icloud": "https://caldav.icloud.com/", "fastmail": "https://caldav.fastmail.com/dav/"}
READ_ONLY = ("feishu.cn", "larksuite.com")  # their CalDAV copies events to a phone, and takes none back
DAY = timedelta(days=1)
NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav"}
ASK = '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>{}</d:prop></d:propfind>'
FIND = ('<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><c:calendar-data/></d:prop>'
        '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT"><c:time-range start="{}" end="{}"/>'
        '</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>')
CALENDAR = typer.Option(None, help="One calendar, by its name in co caldav calendars")
ZONE = typer.Option(None, "--tz", help="Time zone such as Europe/Berlin; without it, this computer's")
EVENT = typer.Argument(..., help="Event ID from co caldav list")
VERSION = typer.Option(None, help="Go on only if the event is still this version, from co caldav read or a preview")
FIXED = "can only be read through CalDAV, so nothing was sent. Next: change it in the calendar's own app"
WHEN = "2027-01-08T10:00 in the --tz zone, or 2027-01-08 for a whole day"


def _ics():
    try:
        import icalendar
        import recurring_ical_events
    except ImportError:
        raise ExperimentError("Reading events needs two small packages. Next: pip install 'connectonion[caldav]'") from None
    return icalendar, recurring_ical_events


def _zone(name: Optional[str]):
    from ....rem.config import local_timezone

    try:
        return ZoneInfo(name or local_timezone() or "UTC")
    except (ValueError, ZoneInfoNotFoundError):
        raise ExperimentError(f"{name} is not a time zone. Next: use a name such as Europe/Berlin or UTC") from None


def _server() -> str:
    return KNOWN.get(key("CALDAV_URL").strip().lower()) or own_server("CALDAV_URL")


def _send(method: str, url: str, body="", **headers):
    """One CalDAV request. Redirects are followed here, because httpx would turn some of them into GET."""
    login, write = (key("CALDAV_USERNAME"), key("CALDAV_PASSWORD")), method in ("PUT", "DELETE")
    headers["Content-Type"] = "text/calendar; charset=utf-8" if write else "application/xml; charset=utf-8"
    home = urlparse(_server())
    for _ in range(5):
        to = urlparse(url)  # a redirect, or an address inside an answer, can lead away from the server
        if to.scheme != "https" and (to.scheme, to.hostname) != (home.scheme, home.hostname):
            raise ExperimentError("The server pointed to an unencrypted http address, so nothing was sent there. "
                                  "Next: co env set CALDAV_URL <the full https address>")
        try:
            response = httpx.request(method, url, content=body, headers=headers, auth=login, timeout=30)
        except httpx.TransportError as error:
            after = "It may still have been done. Next: co caldav list" if write else "Next: co env set CALDAV_URL <address>"
            raise ExperimentError(f"No answer from {urlparse(url).hostname}: {error}. {after}") from None
        if not response.has_redirect_location:
            break
        url = urljoin(url, response.headers["location"])
    if response.status_code == 401:
        raise ExperimentError("The calendar server refused the login. iCloud, Fastmail and accounts with two-step sign-in "
                              "need an app password. Next: co env set CALDAV_PASSWORD <app password> --secret")
    if response.status_code == 412:
        raise ExperimentError("Somebody just changed the event, so nothing was written. Next: co caldav read <event ID>")
    if write and not response.is_success:
        raise ExperimentError(f"The server refused the change (HTTP {response.status_code}). Next: co caldav calendars")
    return response


def _found(method: str, url: str, body: str, depth: str) -> list:
    """(address, what the server says about it) for each thing it lists, or nothing if it is no CalDAV address."""
    response = _send(method, url, body, Depth=depth)
    if response.status_code != 207:
        if method == "REPORT":
            raise ExperimentError(f"The server did not list the events (HTTP {response.status_code}). Next: try again later")
        return []
    return [(urljoin(str(response.url), one.findtext("d:href", "", NS).strip()), one)
            for one in ElementTree.fromstring(response.content).findall("d:response", NS)]


def _link(url: str, name: str) -> Optional[str]:
    for at, one in _found("PROPFIND", url, ASK.format(f"<{name}/>"), "0"):
        link = one.findtext(f".//{name}/d:href", "", NS).strip()
        return urljoin(at, link) if link else None


def _calendars(name: Optional[str] = None) -> list:
    """The address leads to the user's own page, that to the folder their calendars are in."""
    server = _server()
    user = _link(server, "d:current-user-principal") or _link(urljoin(server, "/.well-known/caldav"), "d:current-user-principal")
    home = user and _link(user, "c:calendar-home-set")
    if not home:
        raise ExperimentError(f"{server} answered, but not as a calendar server. Nextcloud's address ends in "
                              "/remote.php/dav. Next: co env set CALDAV_URL <address>")
    wanted = "<d:displayname/><d:resourcetype/><d:current-user-privilege-set/><c:supported-calendar-component-set/>"
    calendars = []
    for url, one in _found("PROPFIND", home, ASK.format(wanted), "1"):
        kinds = [kind.get("name") for kind in one.iterfind(".//c:supported-calendar-component-set/c:comp", NS)]
        if one.find(".//d:resourcetype/c:calendar", NS) is None or (kinds and "VEVENT" not in kinds):
            continue
        rights = {right.tag.split("}")[1] for right in one.iterfind(".//d:current-user-privilege-set/d:privilege/*", NS)}
        writable = not rights or bool(rights & {"all", "write", "write-content"})
        calendars.append(Record(url=url.rstrip("/") + "/", writable=writable and not urlparse(url).hostname.endswith(READ_ONLY),
                                name=one.findtext(".//d:displayname", "", NS) or unquote(url.rstrip("/").split("/")[-1])))
    calendars = [one for one in calendars if not name or one.name.casefold() == name.casefold()]
    if not calendars:
        raise ExperimentError(f"This account has no calendar{' called ' + name if name else ''}. Next: co caldav calendars")
    return calendars


def _iso(value, zone) -> str:
    if not isinstance(value, datetime):
        return value.isoformat()
    return (value.astimezone(zone) if value.tzinfo else value.replace(tzinfo=zone)).isoformat(timespec="minutes")


def _event(item, zone) -> dict:
    whole = not isinstance(item.start, datetime)
    end = {"last_day": _iso(max(item.start, item.end - DAY), zone)} if whole else {"end": _iso(item.end, zone)}
    more = {"location": item.get("LOCATION"), "status": item.get("STATUS")}
    return {"title": str(item.get("SUMMARY", "")), "start": _iso(item.start, zone), **end,
            **{name: str(value) for name, value in more.items() if value and value != "CONFIRMED"}}


def _show(calendar: Optional[str], start: datetime, end: datetime) -> None:
    """Every event that touches start to end. Repeats are worked out here, since servers differ in how they do it."""
    (icalendar, recurring), zone, rows, unreadable = _ics(), start.tzinfo, [], []
    # One day wider on both sides, because whole days have no time zone.
    asked = [f"{moment.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}" for moment in (start - DAY, end + DAY)]
    for one in _calendars(calendar):
        for url, answer in _found("REPORT", one.url, FIND.format(*asked), "1"):
            path = urlparse(url).path
            try:
                data = icalendar.Calendar.from_ical(answer.findtext(".//c:calendar-data", "", NS))
                repeats = {"repeats": True} if any("RRULE" in event for event in data.walk("VEVENT")) else {}
                rows += [{"id": path, "calendar": one.name, **_event(item, zone), **repeats}
                         for item in recurring.of(data).between(start, end)]
            except (ValueError, KeyError):  # one damaged event is named, and does not hide the others
                unreadable.append(path)
    rows.sort(key=lambda row: row["start"])
    emit({"from": _iso(start, zone), "to": _iso(end, zone), "timezone": str(zone), "events": rows,
          **({"unreadable": unreadable} if unreadable else {})})


@caldav_app.command("calendars", epilog="Example: co caldav calendars")
def caldav_calendars():
    """List the account's calendars by name, and whether each can be changed. Read-only."""
    emit([{"name": one.name, "writable": one.writable} for one in _calendars()])


@caldav_app.command("today", epilog="Example: co caldav today --tz Europe/Berlin")
def caldav_today(calendar: Optional[str] = CALENDAR, tz: Optional[str] = ZONE):
    """List today's events, from midnight to midnight. Read-only."""
    midnight = datetime.now(_zone(tz)).replace(hour=0, minute=0, second=0, microsecond=0)
    _show(calendar, midnight, midnight + DAY)


@caldav_app.command("list", epilog="Example: co caldav list --days 7  |  co caldav list --calendar Family")
def caldav_list(days: int = typer.Option(7, min=1, max=366, help="How many days ahead to look, starting now"),
                calendar: Optional[str] = CALENDAR, tz: Optional[str] = ZONE):
    """List events from now on, earliest first, with each date of a repeating event on its own line. Read-only."""
    now = datetime.now(_zone(tz))
    _show(calendar, now, now + timedelta(days=days))


def _open(event_id: str, zone, version: Optional[str] = None, write: bool = False) -> Record:
    """One event's file. The ID must name a file directly inside a calendar, so it can never name a whole calendar."""
    icalendar, _ = _ics()
    folder, _, name = unquote(event_id).rpartition("/")
    calendar = next((one for one in _calendars() if unquote(urlparse(one.url).path) == folder + "/"), None)
    if not calendar or not name.strip(".") or "?" in name or "#" in name:
        raise ExperimentError(f"{event_id} is not an event in this account. Next: co caldav list")
    if write and not calendar.writable:
        raise ExperimentError(f"{calendar.name} {FIXED}")
    url = urljoin(calendar.url, event_id)
    response = _send("GET", url, **{"Accept-Encoding": "identity"})  # a compressed answer can carry another version
    if response.status_code != 200:
        raise ExperimentError(f"There is no event {event_id} (HTTP {response.status_code}). Next: co caldav list")
    now = response.headers.get("etag", "").strip('"')
    if write and (not now or version not in (None, now)):
        raise ExperimentError(f"The event is not that version any more. Next: co caldav read {event_id}")
    data = icalendar.Calendar.from_ical(response.content)
    event = min(data.walk("VEVENT"), key=lambda one: "RECURRENCE-ID" in one, default=None)  # the series, not a moved date
    if event is None:
        raise ExperimentError(f"{event_id} is a task or a note, not an event. Next: co caldav list")
    people = event.get("ATTENDEE", [])
    people = [str(one).removeprefix("mailto:") for one in (people if isinstance(people, list) else [people])]
    more = {"description": event.get("DESCRIPTION"), "organizer": event.get("ORGANIZER", "").removeprefix("mailto:"),
            "people": people, "repeats": "RRULE" in event and f"{event['RRULE'].to_ical().decode()}, and start is its first date"}
    details = {"id": event_id, "calendar": calendar.name, **_event(event, zone), **{name: one for name, one in more.items() if one}}
    return Record(url=url, version=now, details=details)


@caldav_app.command("read", epilog="Example: co caldav read /remote.php/dav/calendars/sam/personal/4f1c.ics")
def caldav_read(event_id: str = EVENT, tz: Optional[str] = ZONE):
    """Read one event in full: description, people, how it repeats, and its version. Read-only."""
    found = _open(event_id, _zone(tz))
    emit({**found.details, "version": found.version})


def _span(start: str, end: str, zone) -> tuple:
    """Two times, or two days with the second one moved on: the standard counts the day after the last."""
    try:
        first, last = (date.fromisoformat(one) if len(one) == 10 else datetime.fromisoformat(one) for one in (start, end))
    except ValueError as error:
        raise ExperimentError(f"{error}. Next: write {WHEN}") from None
    if len(start) == 10 and len(end) == 10 and last >= first:
        return first, last + DAY
    if len(start) > 10 and len(end) > 10:
        first, last = (one if one.tzinfo else one.replace(tzinfo=zone) for one in (first, last))
        if last > first:
            return first.astimezone(zone), last.astimezone(zone)
    raise ExperimentError(f"Start and end must be two times or two days, the end after the start. Next: write {WHEN}")


@caldav_app.command("create", epilog='Example: co caldav create "Dentist" 2027-01-08T10:00 2027-01-08T11:00 --yes')
def caldav_create(
    title: str = typer.Argument(..., help="Event title"),
    start: str = typer.Argument(..., help=WHEN),
    end: str = typer.Argument(..., help="End in the same form; for whole days, the last day"),
    location: Optional[str] = typer.Option(None, help="Where it is"),
    calendar: Optional[str] = CALENDAR, tz: Optional[str] = ZONE,
    yes: bool = typer.Option(False, help="Create the event; otherwise preview")):
    """Create one event. Creates it only with --yes; otherwise previews. It invites nobody."""
    (icalendar, _), zone = _ics(), _zone(tz)
    (first, last), choices = _span(start, end, zone), _calendars(calendar)
    fit = [one for one in choices if one.writable]
    if not fit:
        raise ExperimentError(f"{choices[0].name} {FIXED}")
    if len(fit) > 1:
        raise ExperimentError(f"Several calendars fit. Next: add --calendar with one of {', '.join(one.name for one in fit)}")
    data, event = icalendar.Calendar({"VERSION": "2.0", "PRODID": "-//OpenOnion//co caldav//EN"}), icalendar.Event()
    for name, value in (("uid", str(uuid.uuid4())), ("dtstamp", datetime.now(timezone.utc)), ("summary", title),
                        ("dtstart", first), ("dtend", last), *([("location", location)] if location else [])):
        event.add(name, value)
    data.add_component(event)
    data.add_missing_timezones()
    if mutation(yes, "Create an event", _event(event, zone), {"calendar": fit[0].name},
                note="It appears on every device that shows this calendar. Undo it with co caldav delete."):
        url = f"{fit[0].url}{event['UID']}.ics"
        _send("PUT", url, data.to_ical(), **{"If-None-Match": "*"})
        emit({"created": urlparse(url).path})


@caldav_app.command("delete", epilog="Example: co caldav delete /remote.php/dav/calendars/sam/personal/4f1c.ics --yes")
def caldav_delete(event_id: str = EVENT, version: Optional[str] = VERSION,
                  yes: bool = typer.Option(False, help="Delete the event; otherwise preview")):
    """Delete one event, or every date of a repeating one. Deletes it only with --yes; otherwise previews."""
    found = _open(event_id, _zone(None), version, write=True)
    note = "It cannot be brought back from here." + (" It repeats, and every date goes." if "repeats" in found.details else "")
    if "people" in found.details:
        note += f" The calendar's server may email its people: {', '.join(found.details['people'])}."
    note += f" To delete only what you see here, add --version {found.version}"
    if mutation(yes, "Delete an event", found.details, note=note):
        _send("DELETE", found.url, **{"If-Match": f'"{found.version}"'})
        emit({"deleted": event_id})

"""One event file, two event sites: Luma's API and Eventbrite's API v3 (#4265)."""

import html
import json
from collections import Counter
from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import httpx
import typer
import yaml

from .api import ExperimentError, emit, group, key, mutation, request, segment, text_file

luma_app = group(
    "luma",
    "Luma: create an event and see who is coming.",
    "save LUMA_API_KEY with co env set --secret. The calendar needs a Luma Plus subscription; its key is at "
    "luma.com/calendar/manage/api-keys and belongs to that one calendar",
    "create --input-file event.yaml",
    writes="Creates and publishes only with --yes.",
)
eventbrite_app = group(
    "eventbrite",
    "Eventbrite: create an event and see who is coming.",
    "save EVENTBRITE_TOKEN with co env set --secret: the private token at eventbrite.com/platform/api-keys",
    "create --input-file event.yaml",
    writes="Creates and publishes only with --yes.",
)

LUMA = "https://public-api.luma.com/v1"
EVENTBRITE = "https://www.eventbriteapi.com/v3"
FIELDS = {"title", "start", "end", "timezone", "place", "link", "text", "capacity", "currency"}
MAX_PAGES = 40

File = typer.Option(..., "--input-file", help="The event as YAML: title, start, end, timezone, text, and place or link. "
                    "Eventbrite also needs capacity and currency. - reads stdin")
Yes = typer.Option(False, "--yes", help="Do it. Without it, only a preview is printed")
Event = typer.Argument(..., help="Event ID, printed by create")


def _wrong(what: str) -> ExperimentError:
    return ExperimentError(f"The event file: {what}. Next: change the file and run the same command again")


def _time(event: dict, name: str, zone: ZoneInfo) -> datetime:
    value = event[name]
    try:
        value = value if isinstance(value, (datetime, date)) else datetime.fromisoformat(str(value))
    except ValueError:
        raise _wrong(f"{name} is not a date and time; write it as 2027-02-10 18:30")
    if not isinstance(value, datetime) or value.tzinfo:
        raise _wrong(f"{name} must be a local date and time such as 2027-02-10 18:30; timezone says where")
    local = value.replace(tzinfo=zone)
    if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != value:
        raise _wrong(f"{name} {value} does not exist in {zone.key}: the clocks go forward over it")
    return local


def _read(path: str) -> dict:
    """The checked event, with start and end as times in its zone."""
    try:
        event = yaml.safe_load(text_file(path))
    except yaml.YAMLError as error:
        raise _wrong(f"it is not valid YAML ({' '.join(str(error).split())})")
    if not isinstance(event, dict):
        raise _wrong("it must be lines such as title: Agents meetup")
    if unknown := set(event) - FIELDS:
        raise _wrong(f"unknown {', '.join(map(str, unknown))}; the fields are {', '.join(sorted(FIELDS))}")
    if missing := [name for name in ("title", "start", "end", "timezone", "text") if not event.get(name)]:
        raise _wrong(f"{', '.join(missing)} missing")
    if bool(event.get("place")) == bool(event.get("link")) \
            or not str(event.get("link") or "https://").startswith("https://"):
        raise _wrong("give either place for an event in a room, or link for an online one, starting with https://")
    if event.get("capacity") is not None and (type(event["capacity"]) is not int or event["capacity"] < 1):
        raise _wrong("capacity must be a whole number above 0")
    try:
        zone = ZoneInfo(str(event["timezone"]))
    except (KeyError, ValueError, OSError):
        raise _wrong(f"{event['timezone']} is no time zone; write one such as Australia/Sydney")
    event["start"], event["end"] = _time(event, "start", zone), _time(event, "end", zone)
    if event["end"] <= event["start"]:
        raise _wrong("end must be after start")
    if event["start"] <= datetime.now(timezone.utc):
        raise _wrong(f"start {event['start']:%Y-%m-%d %H:%M} has passed")
    return event


def _when(start: datetime, end: datetime) -> str:
    last = f"{end:%H:%M}" if start.date() == end.date() else f"{end:%A %d %B %Y, %H:%M}"
    return f"{start:%A %d %B %Y, %H:%M} to {last} ({start.tzinfo.key}, UTC{start.isoformat()[-6:]})"


def _page(event: dict) -> dict:
    """What a guest will read."""
    return {"title": event["title"], "when": _when(event["start"], event["end"]),
            "where": event.get("place") or f"online: {event['link']}", "text": event["text"],
            "tickets": f"free, {event['capacity']} places" if event.get("capacity") else "free, no limit"}


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _call(url: str, need: str = None, **kwargs) -> dict:
    """One request; need is the field that the next step uses."""
    try:
        answer = request(url, **kwargs)
    except json.JSONDecodeError:
        answer = None
    if not isinstance(answer, dict) or (need and need not in answer):
        raise ExperimentError("The site's answer is not what its API promises, so what it did is unknown. Next: look on "
                              "its website before you repeat the command")
    return answer


def _print_everyone(fetch) -> None:
    """Every guest from fetch(cursor) -> (guests, next cursor), counted by status."""
    guests, cursor = [], None
    for _ in range(MAX_PAGES):
        page, cursor = fetch(cursor)
        guests += page
        if not cursor:
            break
    emit({"count": dict(Counter(guest["status"] for guest in guests)), "guests": guests,
          **({"note": f"Only the first {len(guests)} are here; the site has more."} if cursor else {})})


def _luma(path: str, need: str = None, **kwargs) -> dict:
    return _call(f"{LUMA}/{path}", need, headers={"x-luma-api-key": key("LUMA_API_KEY")}, **kwargs)


@luma_app.command("create", epilog="Example: co luma create --input-file event.yaml --yes")
def luma_create(file: str = File, yes: bool = Yes):
    """Create an event that opens only with its link; co luma publish lists it. Creates it with --yes."""
    event = _read(file)
    note = "Anyone with the link can open the page and register. Nobody is invited. Running it twice makes two events."
    if not mutation(yes, "Create an unlisted Luma event", _page(event), note=note):
        return
    where = {"meeting_url": event["link"]} if event.get("link") else {
        "geo_address_json": {"type": "manual", "address": str(event["place"])}}
    limit = {"max_capacity": event["capacity"]} if event.get("capacity") else {}
    made = _luma("events/create", "id", method="POST", body={
        "name": str(event["title"]), "description_md": str(event["text"]), "timezone": str(event["timezone"]),
        "start_at": _utc(event["start"]), "end_at": _utc(event["end"]), "visibility": "private", **where, **limit})
    emit({"id": made["id"], "listed": False, "next": f"co luma publish {made['id']}",
          "note": "Luma tells nobody about new guests of an event made with a team calendar's key, because it has no "
                  "host. Add a host on luma.com, or read them with co luma guests."})


@luma_app.command("publish", epilog="Example: co luma publish evt-abc123 --yes")
def luma_publish(event_id: str = Event, yes: bool = Yes):
    """List the event on its Luma calendar page for everyone. Publishes it with --yes."""
    event = _luma("events/get", params={"event_id": event_id})
    shown = {name: event.get(name) for name in ("name", "start_at", "timezone", "url", "visibility")}
    if mutation(yes, "List this event publicly on Luma", shown, note="Strangers can find it and register from now on."):
        _luma("events/update", method="POST", body={"event_id": event_id, "visibility": "public"})
        emit({"id": event_id, "listed": True, "url": event.get("url")})


@luma_app.command("guests", epilog="Example: co luma guests evt-abc123")
def luma_guests(event_id: str = Event):
    """List who registered, was invited or declined, with a count for each. Read-only."""
    def fetch(cursor):
        answer = _luma("events/guests/list", "entries", params={"event_id": event_id, "pagination_cursor": cursor})
        page = [{"name": one.get("user_name"), "email": one.get("user_email"), "status": one.get("approval_status"),
                 "registered_at": one.get("registered_at"),
                 "checked_in": any(ticket.get("checked_in_at") for ticket in one.get("event_tickets") or [])}
                for one in answer["entries"]]
        return page, answer.get("next_cursor") if answer.get("has_more") else None

    _print_everyone(fetch)


def _eventbrite(path: str, need: str = None, **kwargs) -> dict:
    return _call(f"{EVENTBRITE}/{path}/", need, token=key("EVENTBRITE_TOKEN"), **kwargs)


def _organization(chosen: Optional[str]) -> str:
    if chosen:
        return segment(chosen)
    found = _eventbrite("users/me/organizations", "organizations")["organizations"]
    if len(found) == 1:
        return segment(found[0]["id"])
    names = ", ".join(f"{one['id']} ({one.get('name')})" for one in found) or "none"
    raise ExperimentError(f"This token sees these organizations: {names}. Next: add --organization <id>")


def _draft(event: dict, owner: str) -> dict:
    place = {"online_event": True}
    if event.get("place"):
        venue = {"name": str(event["place"]), "address": {"address_1": str(event["place"])}}
        place = {"venue_id": _eventbrite(f"{owner}/venues", "id", method="POST", body={"venue": venue})["id"]}
    text = "".join(f"<p>{html.escape(part)}</p>" for part in str(event["text"]).split("\n\n") if part.strip())
    clock = {name: {"utc": _utc(event[name]), "timezone": str(event["timezone"])} for name in ("start", "end")}
    return _eventbrite(f"{owner}/events", "id", method="POST", body={"event": {
        "name": {"html": html.escape(str(event["title"]))}, "description": {"html": text},
        "currency": str(event["currency"]), **clock, **place}})


@eventbrite_app.command("create", epilog="Example: co eventbrite create --input-file event.yaml --yes")
def eventbrite_create(
    file: str = File, yes: bool = Yes,
    organization: Optional[str] = typer.Option(None, help="Organization ID, when the token sees more than one"),
):
    """Create a draft with one free ticket; only you see it until co eventbrite publish. Creates it with --yes."""
    event = _read(file)
    if not event.get("capacity") or not event.get("currency"):
        raise _wrong("Eventbrite wants a capacity and a currency, for a free event too, such as currency: AUD")
    if not mutation(yes, "Create an Eventbrite draft", _page(event), note="Only the account sees a draft. Running it "
                    "twice makes two. A draft can be deleted on eventbrite.com."):
        return
    made = _draft(event, f"organizations/{_organization(organization)}")
    try:
        _eventbrite(f"events/{segment(made['id'])}/ticket_classes", method="POST", body={"ticket_class": {
            "name": "Free", "free": True, "quantity_total": event["capacity"]}})
    except (ExperimentError, httpx.HTTPError) as error:
        raise ExperimentError(f"The draft {made['id']} exists, but adding its free ticket failed: {error}\nNext: add the "
                              f"ticket at {made.get('url')}, and do not create the event again")
    link = {"note": "The link is not on the page, where strangers could read it. Add it on eventbrite.com for people "
                    "with a ticket."} if event.get("link") else {}
    emit({**{name: made.get(name) for name in ("id", "status", "url")},
          "next": f"co eventbrite publish {made['id']}", **link})


@eventbrite_app.command("publish", epilog="Example: co eventbrite publish 1234567890 --yes")
def eventbrite_publish(event_id: str = Event, yes: bool = Yes):
    """Turn a draft into a public page with tickets. Publishes it with --yes."""
    event = _eventbrite(f"events/{segment(event_id)}")
    shown = {"name": (event.get("name") or {}).get("text"), "start": event.get("start"),
             "url": event.get("url"), "status": event.get("status")}
    if mutation(yes, "Publish this event on Eventbrite", shown, note="Strangers can find it and take tickets from now on. "
                "Eventbrite may refuse to unpublish it once somebody has a ticket."):
        _eventbrite(f"events/{segment(event_id)}/publish", method="POST")
        emit({"id": event_id, "published": True, "url": event.get("url")})


@eventbrite_app.command("guests", epilog="Example: co eventbrite guests 1234567890")
def eventbrite_guests(event_id: str = Event):
    """List who took a ticket, with a count for each status. Read-only."""
    def fetch(cursor):
        answer = _eventbrite(f"events/{segment(event_id)}/attendees", "attendees", params={"continuation": cursor})
        page = [{"name": (one.get("profile") or {}).get("name"), "email": (one.get("profile") or {}).get("email"),
                 "status": one.get("status"), "registered_at": one.get("created"), "checked_in": one.get("checked_in")}
                for one in answer["attendees"]]
        pages = answer.get("pagination") or {}
        return page, pages.get("continuation") if pages.get("has_more_items") else None

    _print_everyone(fetch)

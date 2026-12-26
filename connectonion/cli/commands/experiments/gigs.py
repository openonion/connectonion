"""Shows of the artists somebody likes (#4370), from Ticketmaster's Discovery API. It finds dates and never touches a ticket."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import typer

from .api import ExperimentError, emit, group, key, request

gigs_app = group(
    "gigs",
    "Gigs: new dates of the artists you like, and when their tickets go on sale.",
    "a free key from developer.ticketmaster.com, saved with co env set TICKETMASTER_API_KEY <key> --secret. It gives "
    "5,000 calls a day; one followed artist costs one call for each look",
    'follow "Jay Chou" --city Sydney',
    writes="Changes only its own list of artists. It never buys, holds or queues for a ticket, and Ticketmaster forbids "
           "software that does: give the user the link.",
)

API = "https://app.ticketmaster.com/discovery/v2"
PAGE = 200
CALLED_OFF = ("canceled", "postponed", "rescheduled")
CITY = typer.Option("", "--city", help="Part of the city's name; Sydney also finds Sydney Olympic Park")
COUNTRY = typer.Option(None, "--country", help="Two letters, such as AU")


def _state_file() -> Path:
    from ....environment import global_config_dir

    global_config_dir().mkdir(parents=True, exist_ok=True)
    return global_config_dir() / "gigs.json"


def _followed() -> dict:
    """{label: {id, name, city, country, seen: {event id: what was told about it}}}."""
    return json.loads(_state_file().read_text(encoding="utf-8")) if _state_file().exists() else {}


def _save(followed: dict) -> None:
    part = _state_file().with_suffix(".part")
    part.write_text(json.dumps(followed, ensure_ascii=False), encoding="utf-8")
    part.replace(_state_file())


def _ask(what: str, **params) -> tuple:
    """(the items, how many there are in all). A search without a result has no _embedded."""
    answer = request(f"{API}/{what}.json", params={"apikey": key("TICKETMASTER_API_KEY"), "size": PAGE, "locale": "*", **params})
    return answer.get("_embedded", {}).get(what, []), answer["page"]["totalElements"]


def _zone(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):  # no zone given, or one this computer does not know
        return None


def _sale(what: str, raw: dict, zone) -> dict:
    """When a sale opens, on the clock at the show and on this computer's clock. None while there is no time yet."""
    start = raw.get("startDateTime") or ""
    unset = raw.get("startTBD") or start < "2000"  # no time, or a year that can only be a placeholder
    opens = None if unset else datetime.fromisoformat(start.replace("Z", "+00:00"))
    return {"what": what, "opens_at_the_show": opens.astimezone(zone).isoformat() if opens and zone else None,
            "opens_here": opens and opens.astimezone().isoformat()}


def _show(raw: dict) -> dict:
    dates, sales, inside = raw.get("dates", {}), raw.get("sales", {}), raw.get("_embedded", {})
    venue, start = (inside.get("venues") or [{}])[0], dates.get("start", {})
    zone = dates.get("timezone") or venue.get("timezone")
    undecided = start.get("dateTBD") or start.get("dateTBA")
    return {
        "id": raw["id"],
        "name": raw["name"],
        "artists": [one.get("name") for one in inside.get("attractions", [])],
        "date": None if undecided else start.get("localDate"),
        "time": None if start.get("timeTBA") or start.get("noSpecificTime") else start.get("localTime"),
        "time_zone": zone,
        "venue": venue.get("name"),
        "city": venue.get("city", {}).get("name"),
        "country": venue.get("country", {}).get("countryCode"),
        "status": dates.get("status", {}).get("code"),
        "sales": [_sale("public sale", sales.get("public", {}), _zone(zone))]
        + [_sale(one.get("name") or "presale", one, _zone(zone)) for one in sales.get("presales", [])],
        "link": raw.get("url"),
    }


def _shows(city: str, country: str, **which) -> dict:
    """The shows in a city, and the other cities, so that an empty list explains itself."""
    raw, total = _ask("events", countryCode=country, sort="date,asc", **which)
    shows = [_show(one) for one in raw if not one.get("test")]
    here = [one for one in shows if (city or "").casefold() in (one["city"] or "").casefold()]
    away = sorted({one["city"] for one in shows if one["city"]} - {one["city"] for one in here})
    more = {"not_read": f"{total - len(raw)} later dates; name a --country"} if total > len(raw) else {}
    return {"shows": here, "other_cities": away[:30], **more}


def _told(show: dict) -> dict:
    """What is worth a second line when it changes. Tickets going on sale or running out is not."""
    opens = {sale["what"]: sale["opens_here"] and datetime.fromisoformat(sale["opens_here"]) for sale in show["sales"]}
    return {**{field: show[field] for field in ("date", "time", "venue")},
            "status": show["status"] if show["status"] in CALLED_OFF else None,
            "sales": {what: when and when.astimezone(timezone.utc).isoformat() for what, when in opens.items()}}


def _of(artist: dict) -> dict:
    return _shows(artist["city"], artist["country"], attractionId=artist["id"])


def _everyone() -> tuple:
    """The followed artists, their shows now, and whose dates were too many to read."""
    followed = _followed()
    if not followed:
        raise ExperimentError('No artist is followed yet. Next: co gigs follow "Jay Chou" --city Sydney')
    answers = {label: _of(artist) for label, artist in followed.items()}
    unread = {label: answer["not_read"] for label, answer in answers.items() if "not_read" in answer}
    return followed, {label: answer["shows"] for label, answer in answers.items()}, {"not_read": unread} if unread else {}


@gigs_app.command("search", epilog='Example: co gigs search "Jay Chou" --city Sydney')
def search(words: str = typer.Argument(..., help="An artist or a show"), city: str = CITY, country: str = COUNTRY):
    """Find shows by name, also those of tribute bands with the name in the title. Read-only."""
    emit(_shows(city, country, keyword=words))


@gigs_app.command("follow", epilog='Example: co gigs follow "Jay Chou" --city Sydney')
def follow(
    artist: str = typer.Argument(..., help="The artist's name as Ticketmaster writes it, or the id from an earlier answer"),
    city: str = CITY, country: str = COUNTRY,
):
    """Follow one artist, and print the shows there are now. co gigs new then tells of later ones. Changes a file on this computer."""
    found, _ = _ask("attractions", keyword=artist)
    exact = [one for one in found if artist.casefold() == one["name"].casefold()]
    if not exact:
        exact = [one for one in _ask("attractions", id=artist)[0] if one["id"] == artist]
    if len(exact) != 1:
        names = "; ".join(f"{one['name']} (id {one['id']})" for one in (exact or found)[:10])
        raise ExperimentError(f"{len(exact) or 'No'} artists are called exactly {artist}. Ticketmaster has: {names or 'nothing'}. "
                              "Next: co gigs follow with one of these ids")
    label = ", ".join(filter(None, [exact[0]["name"], city, country]))
    one = {"id": exact[0]["id"], "name": exact[0]["name"], "city": city, "country": country}
    answer, followed = _of(one), _followed()
    followed[label] = {**one, "seen": {show["id"]: _told(show) for show in answer["shows"]}}
    _save(followed)
    emit({"following": label, **answer, "all_followed": list(followed)})


@gigs_app.command("unfollow", epilog='Example: co gigs unfollow "Jay Chou, Sydney"')
def unfollow(label: str = typer.Argument(..., help="The artist as co gigs follow printed it under following")):
    """Stop following an artist. Changes a file on this computer."""
    followed = _followed()
    if not followed.pop(label, None):
        raise ExperimentError(f"{label} is not followed. Followed: {'; '.join(followed) or 'nobody'}. Next: co gigs unfollow --help")
    _save(followed)
    emit({"stopped": label, "all_followed": list(followed)})


@gigs_app.command("new", epilog="Example: co gigs new")
def new():
    """Print each show that is new or has changed since the last look, once. Run it once a day with co schedule. Changes a file on this computer."""
    followed, shows, unread = _everyone()
    told, today = [], date.today().isoformat()
    for label, artist in followed.items():
        for show in shows[label]:
            before, now = artist["seen"].get(show["id"]), _told(show)
            if before != now:
                was = {field: before[field] for field in before if before[field] != now[field]} if before else None
                told.append({"news": "changed" if before else "new", "following": label, **({"was": was} if was else {}), **show})
            artist["seen"][show["id"]] = now
        artist["seen"] = {one: was for one, was in artist["seen"].items() if (was["date"] or today) >= today}
    emit({"shows": told, "artists_looked_at": len(followed), **unread})
    _save(followed)


@gigs_app.command("upcoming", epilog="Example: co gigs upcoming --days 7")
def upcoming(days: int = typer.Option(7, min=1, max=365, help="How many days ahead")):
    """List the ticket sales that open soon for the artists you follow, and when to remind the user. Read-only."""
    now, opening = datetime.now(timezone.utc), []
    _, everyone, unread = _everyone()
    for label, shows in everyone.items():
        for show in shows:
            for sale in show.pop("sales"):
                opens = sale["opens_here"] and datetime.fromisoformat(sale["opens_here"])
                if opens and now < opens <= now + timedelta(days=days) and show["status"] not in CALLED_OFF:
                    opening.append({**sale, "remind_at": (opens - timedelta(minutes=10)).isoformat(), "following": label, **show})
    emit({"sales": sorted(opening, key=lambda one: datetime.fromisoformat(one["opens_here"])), "days": days, **unread,
          "next": "Check the show's date in the user's calendar and add a reminder at remind_at. The user buys, on the link."})

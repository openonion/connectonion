"""BambooHR (#4375): who is away, your own leave, and how far a new colleague's paperwork is.

Uses BambooHR's REST API with the person's own key, so it sees what they see. Each command asks for the few fields it
prints: never pay, bank details, ID numbers, health, home addresses, or the kind of leave that somebody else takes.
"""

import json
import re
from datetime import date, datetime, timedelta
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, request

bamboohr_app = group(
    "bamboohr",
    "BambooHR: who is away, your own leave, and a new colleague's paperwork.",
    "set BAMBOOHR_COMPANY (the first part of your BambooHR address: acme for acme.bamboohr.com) with co env set, and "
    "BAMBOOHR_API_KEY, made under API Keys in your BambooHR account menu, with co env set --secret. The key can do what "
    "you can do. What an agent reads goes to the model you chose, so check your company's rules on staff records",
    "away --next 14d",
)

NOTHING_SEEN = ("Nothing that you can see. BambooHR leaves out what your account may not see, without saying so, so "
                "this does not mean that nobody is away.")
WORDS = {"draft": "not sent yet", "completed": "finished", "cancelled": "cancelled"}


def _bamboo(path: str, **kwargs):
    company = key("BAMBOOHR_COMPANY").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]+", company):
        raise ExperimentError("BAMBOOHR_COMPANY is only the first part of the address, such as acme for "
                              "acme.bamboohr.com. Next: co env set BAMBOOHR_COMPANY <name>")
    try:
        return request(f"https://{company}.bamboohr.com/api/v1/{path}", auth=httpx.BasicAuth(key("BAMBOOHR_API_KEY"), "x"),
                       headers={"Accept": "application/json"}, **kwargs)
    except json.JSONDecodeError:
        raise ExperimentError("BambooHR answered with something other than JSON. Check the company name. Next: co env set "
                              "BAMBOOHR_COMPANY <name>") from None
    except ExperimentError as error:
        if error.status == 401:
            raise ExperimentError("BambooHR refused the key, or knows no company with this name. Next: co env set "
                                  "BAMBOOHR_API_KEY <key> --secret", status=401) from None
        if error.status == 403:
            raise ExperimentError("Your BambooHR account may not see or do this. Next: ask your BambooHR admin",
                                  status=403) from None
        raise


def _me() -> str:
    """The key owner's own ID. The balance does not take BambooHR's 0 for "me", and answers 404."""
    return str(_bamboo("employees/0", params={"fields": "displayName"})["id"])


def _balances(me: str, day: date) -> list:
    found = _bamboo(f"employees/{me}/time_off/calculator", params={"end": day.isoformat()})
    return [{"id": str(one.get("timeOffType")), "type": one.get("name"), "left": one.get("balance"), "units": one.get("units"),
             "used_this_year": one.get("usedYearToDate"),
             **({"note": "granted when needed, so 0 does not mean none"} if one.get("policyType") == "discretionary" else {})}
            for one in found]


@bamboohr_app.command("away", epilog="Example: co bamboohr away --next 14d")
def away(next_: str = typer.Option("14d", "--next", help="How many days to look ahead, today included: 1d to 90d")):
    """Show who is away and which company holidays are coming: names and dates, never the reason. Read-only."""
    days = re.fullmatch(r"(\d+)d?", next_)
    if not days or not 1 <= int(days[1]) <= 90:
        raise ExperimentError(f"--next {next_} is not between 1d and 90d. Next: co bamboohr away --next 14d")
    first, last = date.today(), date.today() + timedelta(days=int(days[1]) - 1)
    # Without filter=off BambooHR quietly uses the filter that this person last saved on its own Who's Out page.
    found = _bamboo("time_off/whos_out", params={"start": first.isoformat(), "end": last.isoformat(), "filter": "off"})
    kinds = {kind: [{"name": one.get("name"), "from": one.get("start"), "to": one.get("end")}
                    for one in found if one.get("type") == kind] for kind in ("timeOff", "holiday")}
    emit({"from": first.isoformat(), "to": last.isoformat(), "away": kinds["timeOff"], "holidays": kinds["holiday"],
          **({} if kinds["timeOff"] else {"note": NOTHING_SEEN})})


@bamboohr_app.command("balance", epilog="Example: co bamboohr balance --on 2027-01-22")
def balance(on: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], help="A later day; today when left out")):
    """Show how much leave you have left, for each kind. Only your own. Read-only."""
    day = on.date() if on else date.today()
    found = [{name: value for name, value in one.items() if name != "id"} for one in _balances(_me(), day)]
    emit({"on": day.isoformat(), "leave": found, **({} if found else {"note": "No leave that you can see."})})


def _workdays(first: date, last: date, units: str, hours: list) -> dict:
    """Each day of the leave with its amount, from the company's own working week and holidays."""
    normal = {one["name"][:3].lower(): float(one["amount"]) for one in hours}
    free = {date.fromisoformat(one["start"]) + timedelta(days=n)
            for one in _bamboo("time_off/whos_out", params={"start": first.isoformat(), "end": last.isoformat()})
            if one.get("type") == "holiday"
            for n in range((date.fromisoformat(one["end"]) - date.fromisoformat(one["start"])).days + 1)}
    names = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # strftime("%a") would follow the computer's language
    days = {}
    for n in range((last - first).days + 1):
        day = first + timedelta(days=n)
        amount = 0 if day in free else normal.get(names[day.weekday()], 0)
        days[day.isoformat()] = (1 if amount else 0) if units == "days" else amount
    return days


@bamboohr_app.command("request", epilog="Example: co bamboohr request --from 2027-01-18 --to 2027-01-22 --type Vacation")
def ask(
    from_: datetime = typer.Option(..., "--from", formats=["%Y-%m-%d"], help="First day away"),
    to: datetime = typer.Option(..., formats=["%Y-%m-%d"], help="Last day away"),
    kind: str = typer.Option(..., "--type", help="The kind of leave, by the name that balance prints"),
    yes: bool = typer.Option(False, help="Send it for approval; otherwise show the days and what would be left"),
):
    """Sends a leave request for yourself, with --yes, into your company's normal approval in BambooHR."""
    first, last = from_.date(), to.date()
    if last < first or (last - first).days > 90:
        raise ExperimentError("--to must not be before --from, nor more than 90 days after it. Next: check the two dates")
    offered = _bamboo("meta/time_off/types", params={"mode": "request"})
    types = {one["name"].lower(): one for one in offered.get("timeOffTypes") or []}
    chosen = types.get(kind.lower())
    if not chosen:
        raise ExperimentError(f"--type {kind}: your company calls none of its leave that. Next: --type with one of: "
                              f"{', '.join(one['name'] for one in types.values()) or 'none that you may request'}")
    me, window = _me(), {"start": first.isoformat(), "end": last.isoformat()}
    same = [one for one in _bamboo("time_off/requests", params={**window, "employeeId": me, "status": "approved,requested"})
            if str(one.get("employeeId")) == me]
    if same:
        raise ExperimentError(f"You already have leave from {same[0].get('start')} to {same[0].get('end')} in this time. "
                              "Next: change it in BambooHR")
    days = _workdays(first, last, chosen["units"], offered.get("defaultHours") or [])
    total = sum(days.values())
    if not total:
        raise ExperimentError("These are all days off already. Next: check --from and --to")
    left = next((one for one in _balances(me, last) if one["id"] == str(chosen["id"])), {})
    target = {"type": chosen["name"], **window, "days": days, "total": total, "units": chosen["units"],
              "left_on_the_last_day_before_this": left.get("left")}
    note = ("This goes to whoever approves leave in your company, and they are told. Cancel it in BambooHR. Half days are "
            "entered there too.")
    body = {"status": "requested", **window, "timeOffTypeId": str(chosen["id"]), "amount": total,
            "dates": [{"ymd": day, "amount": amount} for day, amount in days.items()]}
    if mutation(yes, "Ask for this leave", body, target, note):
        made = _bamboo(f"employees/{me}/time_off/request", method="PUT", body=body)
        emit({"requested": made.get("id"), "status": (made.get("status") or {}).get("status"), **window, "total": total,
              "units": chosen["units"]})


def _packets(person: str) -> list:
    """This person's welcome papers, newest first. BambooHR lists the whole company's, page by page."""
    found, page = [], 1
    while True:
        answer = _bamboo("new-hire-packets", params={"page": page, "pageSize": 100})
        rows = answer.get("newHirePackets") or []
        found += [one for one in rows if str(one.get("employeeId")) == person]
        if not rows or page * 100 >= (answer.get("totalCount") or 0):
            return sorted(found, key=lambda one: one.get("createdDatetime") or "", reverse=True)
        page += 1


@bamboohr_app.command("onboarding", epilog='Example: co bamboohr onboarding "Mia"')
def onboarding(name: str = typer.Argument(..., help="The new colleague's name, or a part of it")):
    """Show how far a new colleague's welcome papers are, and what these ask for. Read-only."""
    everyone = _bamboo("employees/directory").get("employees") or []
    people = [one for one in everyone if name.lower() in (one.get("displayName") or "").lower()]
    if not people:
        raise ExperimentError(f"No {name} in the company directory that you can see. Next: check the name in BambooHR")
    if len(people) > 1:
        names = ", ".join(f"{one['displayName']} ({one.get('jobTitle') or 'no title'})" for one in people[:10])
        raise ExperimentError(f"{len(people)} people match {name}: {names}. Next: co bamboohr onboarding \"<full name>\"")
    papers = _packets(str(people[0]["id"]))
    if not papers:
        emit({"name": people[0]["displayName"], "papers": None, "note": "No welcome papers that you can see."})
        return
    latest = papers[0]
    sent = "opened, not finished" if latest.get("viewedDatetime") else "sent, not opened yet"
    wanted = {"personal details": "requiresPersonalInformation", "a photo": "requiresPhoto",
              "answers about themselves": "requiresPersonalQuestions"}
    emit({"name": people[0]["displayName"], "papers": WORDS.get(latest.get("status"), sent),
          "sent": latest.get("sentDatetime"), "opened": latest.get("viewedDatetime"), "finished": latest.get("completedDatetime"),
          "they_ask_for": [words for words, field in wanted.items() if latest.get(field)],
          "note": "BambooHR shows the single onboarding tasks only on its own pages."})

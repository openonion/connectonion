"""Travel in China (#4241), through flyai, the command line Fliggy (飞猪) publishes for agents.

https://github.com/alibaba-flyai/flyai-skill documents its commands and answers. It works without a key, on a trial key
that Fliggy ships inside it.
"""

import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group

INSTALL = "npm install -g @fly-ai/flyai-cli"
SECONDS = 90
MOST = 10  # flyai always asks for ten, and Fliggy does not say how many more there are

fliggy_app = group(
    "fliggy",
    "Fliggy (飞猪): search flights, trains and hotels in China, with prices and booking links.",
    f"{INSTALL} (Node.js 18 or later). No sign-in and no key needed. Without a key the results can be incomplete; one "
    "from https://open.fly.ai is saved with co env set FLYAI_API_KEY <key> --secret",
    "train 北京 上海 2027-01-08 --direct",
    writes="Read-only: it never books or pays. A person books on the page behind the link.",
)


class Sort(str, Enum):
    recommended = "recommended"
    cheapest = "cheapest"
    fastest = "fastest"
    earliest = "earliest"


SORT_TYPE = {Sort.recommended: 2, Sort.cheapest: 3, Sort.fastest: 4, Sort.earliest: 6}  # flyai's numbers


ORIGIN = typer.Argument(..., metavar="FROM", help="City or station it leaves from, such as 北京 or Beijing")
DESTINATION = typer.Argument(..., metavar="TO", help="City or station it goes to, such as 上海 or Shanghai")
DAY = typer.Argument(..., metavar="DATE", help="Day of departure, like 2027-01-08")
DIRECT = typer.Option(False, "--direct", help="Only without a change")
NUMBER = typer.Option(None, help="Only this flight or train number, such as CA1883 or G1")
MAX_PRICE = typer.Option(None, min=1, help="Highest price in yuan")
SORT = typer.Option(Sort.recommended, help="Which ten to show, best first")


def _program() -> list:
    found = shutil.which("flyai")
    if not found:
        raise ExperimentError(f"Fliggy's command line, flyai, is not installed. Next: {INSTALL}")
    if not found.lower().endswith((".cmd", ".bat")):
        return [found]
    script = Path(found).parent / "node_modules/@fly-ai/flyai-cli/dist/flyai-bundle.cjs"  # past cmd.exe, which reads &
    node = shutil.which("node")
    if not node or not script.is_file():
        raise ExperimentError(f"Cannot find Node.js and flyai together. Next: {INSTALL}")
    return [node, str(script)]


def _failure(stderr: str, secret: str) -> ExperimentError:
    if "fetch failed" in stderr:  # flyai dies with Node's own stack trace when it cannot connect
        return ExperimentError("Cannot reach Fliggy. Next: check the internet connection, then run the same command again")
    said = next((line for line in stderr.splitlines() if line.startswith(("MCP", "error:"))), stderr.strip()[-300:])
    said = said.replace(secret, "[redacted]") if secret else said
    what_next = "co env unset FLYAI_API_KEY to search without a key, or save a new one" \
        if secret and "HTTP 401" in said else "run the same command again in a minute"
    return ExperimentError(f"Fliggy did not answer: {said or 'it gave no reason'}. Next: {what_next}")


def _search(kind: str, options: dict) -> dict:
    """The answer's data. flyai exits with 0 for a search Fliggy refused, so the answer itself has to say it worked."""
    from ....environment import load_environment, setting

    load_environment()
    secret = setting("FLYAI_API_KEY") or ""
    words = [word for name, value in options.items() if value is not None for word in (f"--{name}", str(value))]
    try:
        done = subprocess.run([*_program(), f"search-{kind}", *words], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=SECONDS, encoding="utf-8", errors="replace",
                              env={**os.environ, **({"FLYAI_API_KEY": secret} if secret else {})})
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer from Fliggy in {SECONDS} seconds. Next: run the same command again") from None
    if done.returncode:
        raise _failure(done.stderr, secret)
    try:
        answer = json.loads(done.stdout)
        items = answer["data"]["itemList"]
        fine = answer.get("status") == 0 and all(isinstance(item, dict) for item in items)
    except (ValueError, KeyError, TypeError):
        fine = False
    if not fine:
        raise ExperimentError(f"Fliggy refused this search: {done.stdout.strip()[:300]}. Next: check the names and the "
                              f"date, then co fliggy {kind} --help")
    return answer


def _show(answer: dict, results: list, **asked) -> None:
    more = f"Fliggy sends {MOST} at most and does not say how many more there are: narrow the search." \
        if len(results) >= MOST else None
    if not results:
        more = "Fliggy found nothing. That does not prove there is nothing: without a key its results can be incomplete."
    emit({"read_at": datetime.now().astimezone().isoformat(timespec="seconds"), **asked, "results": results,
          **({"note": more} if more else {}), "fliggy_says": answer.get("systemMessage"), "source": "Fliggy (飞猪)"})


def _name(value: Optional[str]) -> Optional[str]:
    if value is not None and not re.fullmatch(r"\w[\w ·'(),/-]*", value):
        raise ExperimentError(f"{value!r} is not a name to search for. Next: give a city, station, class or number, like 北京")
    return value


def _day(value: str) -> str:
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ExperimentError(f"{value!r} is not a date. Next: write it like 2027-01-08") from None
    if day < date.today() - timedelta(days=1):  # China may be a day ahead of this computer or behind it
        raise ExperimentError(f"{value} is in the past. Next: give a day from today on")
    return day.isoformat()


def _trip(item: dict) -> dict:
    """One ticket: the price for one adult, each way with its legs, and where to book it."""
    ways = [{"kind": way.get("journeyType"), "takes": way.get("totalDuration"), "legs": [{
        "number": leg.get("marketingTransportNo"), "from": leg.get("depStationName"), "departs": leg.get("depDateTime"),
        "to": leg.get("arrStationName"), "arrives": leg.get("arrDateTime"), "class": leg.get("seatClassName"),
    } for leg in way.get("segments") or []]} for way in item.get("journeys") or []]
    return {"price_one_adult": item.get("adultPrice"), "ways": ways, "book_at": item.get("jumpUrl")}


@fliggy_app.command("flight", epilog="Example: co fliggy flight 北京 上海 2027-01-08 --direct --sort cheapest")
def flight(origin: str = ORIGIN, destination: str = DESTINATION, day: str = DAY,
           back: Optional[str] = typer.Option(None, metavar="DATE", help="Day of the flight back, for a return ticket"),
           direct: bool = DIRECT, number: Optional[str] = NUMBER, max_price: Optional[int] = MAX_PRICE,
           cabin: Optional[str] = typer.Option(None, help="economy, business or first"), sort: Sort = SORT):
    """Search flights, also to other countries, with price, times and booking link. Times are local to each airport. Read-only."""
    if back and _day(back) < _day(day):
        raise ExperimentError(f"--back {back} is before the flight there on {day}. Next: give a later day as --back")
    options = {"origin": _name(origin), "destination": _name(destination), "dep-date": _day(day),
               "back-date": back and _day(back), "journey-type": "1" if direct else None, "transport-no": _name(number),
               "seat-class-name": _name(cabin), "max-price": max_price, "sort-type": SORT_TYPE[sort]}
    answer = _search("flight", options)
    _show(answer, [_trip(item) for item in answer["data"]["itemList"]], date=options["dep-date"])


@fliggy_app.command("train", epilog='Example: co fliggy train 上海 杭州 2027-01-08 --direct --seat "second class" --max-price 100')
def train(origin: str = ORIGIN, destination: str = DESTINATION, day: str = DAY, direct: bool = DIRECT,
          number: Optional[str] = NUMBER, max_price: Optional[int] = MAX_PRICE,
          seat: Optional[str] = typer.Option(None, help="second class, first class, business class, hard sleeper or soft sleeper"),
          sort: Sort = SORT):
    """Search trains with price, times and booking link. China's railway says it gives its data to nobody, so check the seats on 12306 before relying on them; 12306 sells the same tickets with no service fee. Read-only."""
    options = {"origin": _name(origin), "destination": _name(destination), "dep-date": _day(day),
               "journey-type": "1" if direct else None, "transport-no": _name(number), "seat-class-name": _name(seat),
               "max-price": max_price, "sort-type": SORT_TYPE[sort]}
    answer = _search("train", options)
    _show(answer, [_trip(item) for item in answer["data"]["itemList"]], date=options["dep-date"],
          check="Check seats and price on 12306.cn before you rely on them. It sells the same tickets with no service fee.")


@fliggy_app.command("hotel", epilog="Example: co fliggy hotel 上海 --from 2027-01-08 --to 2027-01-10 --near 外滩")
def hotel(city: str = typer.Argument(..., help="City or district, such as 上海 or Shanghai"),
          arrive: str = typer.Option(..., "--from", metavar="DATE", help="First night, like 2027-01-08"),
          leave: str = typer.Option(..., "--to", metavar="DATE", help="Day of leaving, like 2027-01-10"),
          near: Optional[str] = typer.Option(None, help="A sight it should be close to, such as 外滩"),
          stars: Optional[int] = typer.Option(None, min=1, max=5, help="Only this many stars"),
          max_price: Optional[int] = typer.Option(None, min=1, help="Highest price for one night in yuan")):
    """Search hotels with the price for one night, rating, address and booking link. Read-only."""
    first, last = _day(arrive), _day(leave)
    if last <= first:
        raise ExperimentError(f"--to {last} is not after --from {first}. Next: give the day of leaving as --to")
    answer = _search("hotel", {"dest-name": _name(city), "check-in-date": first, "check-out-date": last,
                               "poi-name": _name(near), "hotel-stars": stars, "max-price": max_price})
    kept = {"name": "name", "price_one_night": "price", "stars": "star", "score": "score", "address": "address",
            "near": "interestsPoi", "book_at": "detailUrl"}
    found = [{ours: item.get(theirs) for ours, theirs in kept.items()} for item in answer["data"]["itemList"]]
    _show(answer, found, **{"from": first, "to": last})

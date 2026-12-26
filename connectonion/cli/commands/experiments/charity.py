"""Australian charities (#4396): is this one on the national register, and who helps near a place."""

import csv
import io
import json
import re
import time
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from typing import Optional

import httpx
import typer

from .api import ExperimentError, emit, group

charity_app = group(
    "charity",
    "Australian charities: is this one on the national register, and which ones work near a place.",
    "no sign-in. The register of the national regulator (ACNC), about 14 MB, is downloaded from data.gov.au once a "
    "week and searched on this computer, so the names you look up are sent nowhere. It takes no donation and gives no score",
    'check "The Smith Family"',
    writes="Read-only.",
)

REGISTER = ("https://data.gov.au/data/dataset/b050b242-4487-4306-abf5-07ca073e5594/resource/"
            "8fb32972-24e9-4c95-885e-7140be51be8a/download/datadotgov_main.csv")
WEEK = 7 * 24 * 3600
STATES = ("ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA")
# The file has one Y column for each purpose, then one for each group helped. These two mark where they start.
PURPOSES, HELPS = "PBI", "Aboriginal_or_TSI"
COLUMNS = {"ABN", "Charity_Legal_Name", "Other_Organisation_Names", "Registration_Date", "Town_City", "State",
           "Postcode", "Charity_Website", "Date_Organisation_Established", "Charity_Size", "Operating_Countries",
           PURPOSES, HELPS, *(f"Operates_in_{state}" for state in STATES)}
LABELS = {"PBI": "public benevolent institution", "HPC": "health promotion charity",
          "Advancing_natual_environment": "advancing natural environment"}
SMALL_WORDS = {"the", "of", "for", "to", "and", "in", "a", "ltd", "limited", "inc", "incorporated"}

REGISTERED = ("Registered does not mean well run. It also does not show that a message or a website using this name "
              "comes from this charity: compare the ABN and the website with the ones you were given.")
NOT_FOUND = ("No charity with exactly this name is in this copy of the Australian register. That does not make it "
             "fake: it may be registered in another country, be a small group that need not register, be spelled "
             "differently, be new, or have its details withheld. A charity whose registration was revoked is not in "
             "this file either; the regulator's own page shows that. Official registers elsewhere: England and Wales "
             "https://register-of-charities.charitycommission.gov.uk, United States "
             "https://www.irs.gov/teos, China 慈善中国 (search for it by name).")


def _page(search: str) -> str:
    from urllib.parse import urlencode

    return "https://www.acnc.gov.au/charity/charities?" + urlencode({"search": search})


def _download(path) -> None:
    answer = httpx.get(REGISTER, follow_redirects=True, timeout=120)
    answer.raise_for_status()
    text = answer.content.decode("utf-8-sig", errors="replace")
    missing = COLUMNS - set(next(csv.reader(io.StringIO(text)), []))
    if missing:
        raise ExperimentError(f"data.gov.au sent something other than the register; it lacks {sorted(missing)[0]}. "
                              f"Next: look the charity up at {_page('')}")
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps({"downloaded": time.time(), "published": answer.headers.get("last-modified"),
                               "csv": text}), encoding="utf-8")
    new.replace(path)


def _register() -> tuple:
    """(rows, what this copy is). An old copy is used, and says so, when a new one cannot be fetched."""
    from ....environment import global_config_dir

    path = global_config_dir() / "charity" / "acnc-register.json"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    failed = None
    if not saved or time.time() - saved["downloaded"] > WEEK:
        try:
            _download(path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        except httpx.HTTPError as error:
            failed = f"data.gov.au did not give the register ({type(error).__name__})."
            if not saved:
                raise ExperimentError(f"{failed} Next: run it again later, or look the charity up at {_page('')}") from None
    copy = {"source": "ACNC Register of Australian Charities, data.gov.au, CC BY 3.0 AU",
            "published": saved["published"], "downloaded": time.strftime("%Y-%m-%d", time.localtime(saved["downloaded"])),
            "age_days": int((time.time() - saved["downloaded"]) // 86400)}
    if failed:
        copy["note"] = f"{failed} This is the older copy."
    return list(csv.DictReader(io.StringIO(saved["csv"]))), copy


def _date(text: str) -> Optional[str]:
    return datetime.strptime(text, "%d/%m/%Y").date().isoformat() if text else None


def _label(column: str) -> str:
    return LABELS.get(column, re.sub("_+", " ", column)).lower()


def _flags(row: dict, start: str, end: str = None) -> list:
    columns = list(row)
    return [_label(name) for name in columns[columns.index(start):columns.index(end) if end else None] if row[name] == "Y"]


def _charity(row: dict) -> dict:
    return {
        "name": row["Charity_Legal_Name"], "abn": row["ABN"], "other_names": row["Other_Organisation_Names"] or None,
        "registered_since": _date(row["Registration_Date"]), "established": _date(row["Date_Organisation_Established"]),
        "address": " ".join(filter(None, (row["Town_City"], row["State"], row["Postcode"]))) or None,
        "website": row["Charity_Website"] or None, "size": row["Charity_Size"] or None,
        "purposes": _flags(row, PURPOSES, HELPS), "helps": _flags(row, HELPS),
        "works_in": [state for state in STATES if row[f"Operates_in_{state}"] == "Y"],
        "works_abroad_in": row["Operating_Countries"] or None, "official_page": _page(row["ABN"]),
    }


def _words(name: str) -> list:
    plain = "".join(one for one in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(one))
    return [word for word in re.findall(r"\w+", re.sub(r"['’.]", "", plain)) if word not in SMALL_WORDS]


def _alike(asked: list, name: str) -> tuple:
    """(how close, why) for one name, or (0, None). The closest is the same words, whatever the spaces and Ltd."""
    words = _words(name)
    one, other = "".join(asked), "".join(words)
    if one == other:
        return 9, "same name"
    if set(asked) <= set(words):
        return 3 + len(one) / len(other), "has all these words"
    if len(one) > 2 and "".join(word[0] for word in words).startswith(one):
        return 2, "has these initials"
    close = SequenceMatcher(None, one, other, autojunk=False)
    if min(close.real_quick_ratio(), close.quick_ratio()) < 0.8 or close.ratio() < 0.8:
        return 0, None
    return 1 + close.ratio(), "spelled nearly like this"


def _abn(value: str) -> str:
    """The eleven digits, after the check that ABN Lookup publishes: a mistyped number is caught before any search."""
    digits = re.sub(r"\s", "", value)
    if re.fullmatch(r"[1-9][0-9]{10}", digits):
        weighed = zip((10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19), map(int, digits))
        if (sum(weight * digit for weight, digit in weighed) - 10) % 89 == 0:
            return digits
    raise ExperimentError(f'{value} is not a valid ABN, which has 11 digits that check each other. Next: read it again, '
                          'or look the name up with co charity check "<name>"')


@charity_app.command("check", epilog='Example: co charity check "The Smith Family"')
def check(name: str = typer.Argument(..., help="The name as you were given it"),
          limit: int = typer.Option(5, "--limit", "-n", min=1, max=50, help="How many similar names to show when none is the same")):
    """Say whether a charity of this name is on the Australian register, and since when. If not, it lists similar names. Read-only."""
    asked = _words(name)
    if not asked:
        raise ExperimentError('Give the name of the charity. Next: co charity check "The Smith Family"')
    rows, copy = _register()
    found = []
    for row in rows:
        names = [row["Charity_Legal_Name"], row["Other_Organisation_Names"], *re.split("[,;]", row["Other_Organisation_Names"])]
        close, why = max(_alike(asked, one) for one in names if one)
        if why:
            found.append((close, why, row))
    found.sort(key=lambda one: -one[0])
    same = [_charity(row) for _, why, row in found if why == "same name"]
    similar = [] if same else [{"why": why, **_charity(row)} for _, why, row in found]
    emit({"asked": name, "on_the_register": same, "similar": similar[:limit], "more_similar": max(0, len(similar) - limit),
          "note": REGISTERED if same else NOT_FOUND, "register": copy})


@charity_app.command("show", epilog='Example: co charity show "28 000 030 179"')
def show(abn: str = typer.Argument(..., help="The charity's Australian Business Number, 11 digits")):
    """Show what the register says about the charity with this business number (ABN). Read-only."""
    digits = _abn(abn)
    rows, copy = _register()
    found = [_charity(row) for row in rows if row["ABN"] == digits]
    if not found:
        raise ExperimentError(f"ABN {digits} is not in the copy of the charity register from {copy['downloaded']}. It may belong to a "
                              "business, or to a charity whose registration ended. "
                              f"Next: see https://abr.business.gov.au/ABN/View?abn={digits}")
    emit({"charity": found[0], "note": REGISTERED, "register": copy,
          "tax_deductible_gifts": f"Not in this file. See https://abr.business.gov.au/ABN/View?abn={digits}"})


@charity_app.command("search", epilog="Example: co charity search --state NSW --purpose animals --town Wollongong")
def search(
    state: Optional[str] = typer.Option(None, help="Where it works: " + ", ".join(STATES)),
    town: Optional[str] = typer.Option(None, help="The town or suburb of its address"),
    postcode: Optional[str] = typer.Option(None, help="The postcode of its address"),
    purpose: Optional[str] = typer.Option(None, help="What it is for or whom it helps, such as animals, homelessness or youth"),
    limit: int = typer.Option(10, "--limit", "-n", min=1, max=200, help="How many to show, in order of name"),
):
    """List registered charities by place and purpose, in order of name. Read-only."""
    if not (state or town or postcode or purpose):
        raise ExperimentError("Say where or what for. Next: co charity search --state NSW --purpose animals")
    if state and state.upper() not in STATES:
        raise ExperimentError(f"--state {state} is not one of {', '.join(STATES)}. Next: co charity search --state NSW")
    rows, copy = _register()
    columns = list(rows[0])
    known = columns[columns.index(PURPOSES):]
    wanted = [name for name in known if purpose and purpose.casefold() in _label(name)]
    if purpose and not wanted:
        raise ExperimentError(f"The register has no purpose with the words {purpose}. Next: use words from one of these: "
                              + "; ".join(map(_label, known)))
    found = [row for row in rows if (not state or row[f"Operates_in_{state.upper()}"] == "Y")
             and (not town or row["Town_City"].casefold() == town.strip().casefold())
             and (not postcode or row["Postcode"] == postcode.strip())
             and (not purpose or any(row[name] == "Y" for name in wanted))]
    found.sort(key=lambda row: row["Charity_Legal_Name"].casefold())
    emit({"charities": [_charity(row) for row in found[:limit]], "more": max(0, len(found) - limit),
          "purposes_searched": [_label(name) for name in wanted], "register": copy,
          "note": "In order of name, which says nothing about them. The charities chose these purposes themselves, and "
                  "the address is an office, which may be far from the work."})

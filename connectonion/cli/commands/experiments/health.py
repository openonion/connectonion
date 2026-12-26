"""Apple Health (#4347): workouts, sleep, steps and weight from the file that the Health app exports.

A computer cannot read Apple Health itself, so the file is the way in. It holds a person's whole history. The kinds
asked for go into one SQLite file that only this user can read; the rest of the export is read past and not kept.
"""

import json
import os
import re
import sqlite3
import zipfile
import zlib
from bisect import bisect_left
from collections import Counter, namedtuple
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta
from enum import Enum
from itertools import groupby
from pathlib import Path
from typing import List, Optional
from xml.parsers import expat
from zoneinfo import ZoneInfo

import typer

from .api import ISSUES, ExperimentError, emit, group

health_app = group(
    "health",
    "Apple Health: workouts, sleep, steps and weight, from the file the iPhone exports.",
    "no key and no account. On the iPhone open Health, tap your picture, Export All Health Data, and send export.zip "
    "to this computer. What you import stays in one local file that only you can read. What an agent reads from it "
    "goes to the model you chose; summary shows it totals only",
    "summary --days 7",
    writes="import and forget change only co's own local copy, never the export or Apple Health.",
)


class Kind(str, Enum):
    workouts = "workouts"
    sleep = "sleep"
    steps = "steps"
    weight = "weight"
    heart = "heart"
    resting_heart = "resting-heart"


USUAL = [Kind.workouts, Kind.sleep, Kind.steps, Kind.weight]
TYPES = {
    "HKCategoryTypeIdentifierSleepAnalysis": "sleep",
    "HKQuantityTypeIdentifierStepCount": "steps",
    "HKQuantityTypeIdentifierBodyMass": "weight",
    "HKQuantityTypeIdentifierHeartRate": "heart",
    "HKQuantityTypeIdentifierRestingHeartRate": "resting-heart",
}
TO_KG = {"kg": 1, "g": 0.001, "lb": 0.45359237, "st": 6.35029318}
TO_KM = {"km": 1, "m": 0.001, "mi": 1.609344, "yd": 0.0009144, "ft": 0.0003048}
TO_KCAL = {"kcal": 1, "Cal": 1, "kJ": 1 / 4.184}
CHUNK = 1 << 20
SAME_SLEEP = 3 * 3600  # a shorter gap is a waking in the same night, a longer one starts a new sleep
# iOS 16.0 wrote a workout statistic's end date as a second startDate, which is not XML.
TWO_STARTS = re.compile(rb'(<WorkoutStatistics [^<>]*?startDate="[^"<>]*") startDate=')
TABLES = """
CREATE TABLE IF NOT EXISTS records (kind TEXT, begins INTEGER, ends INTEGER, source TEXT, value REAL, detail TEXT,
    PRIMARY KEY (kind, begins, ends, source, value, detail)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS imports (kind TEXT PRIMARY KEY, exported INTEGER, zone TEXT);
"""
Row = namedtuple("Row", "kind begins ends source value detail")
Until = typer.Option(None, formats=["%Y-%m-%d"], help="Last day; without it, the day of the export")


# -- Reading the export ---------------------------------------------------------------

def _body(handle) -> bytes:
    """The first bytes from <HealthData on, or nothing when this is another file.

    What stands before it is Apple's own description of the format. Some exports have that part broken, and then a strict
    XML reader refuses the whole file. Nothing in it is needed, and without it a file cannot define XML entities.
    """
    head = handle.read(CHUNK)
    at = head.find(b"<HealthData")
    return head[at:] if at >= 0 else b""


@contextmanager
def _export(path: Path):
    """The open export and its first bytes. The name inside the zip follows the phone's language, so it is found by
    what it holds."""
    if not path.is_file():
        raise ExperimentError(f"{path} is not a file. Next: co health import <path to export.zip, or to the export.xml in it>")
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if not member.filename.lower().endswith(".xml"):
                    continue
                if member.flag_bits & 1:
                    raise ExperimentError(f"{path} has a password. Next: unzip it, then co health import <export.xml>")
                with archive.open(member) as handle:
                    if head := _body(handle):
                        yield handle, head
                        return
    else:
        with path.open("rb") as handle:
            if head := _body(handle):
                yield handle, head
                return
    raise ExperimentError(f"{path} holds no Apple Health export, or the copy was cut short. Next: on the iPhone open "
                          "Health, tap your picture, Export All Health Data, and give co health import that file")


def _chunks(handle, head: bytes):
    """The file in pieces that end at a line end, so that no element to repair is cut in two."""
    while head:
        yield TWO_STARTS.sub(rb"\1 endDate=", head + handle.readline(CHUNK))
        head = handle.read(CHUNK)


def _seconds(text: str) -> int:
    try:
        return int(datetime.fromisoformat(text[:19] + text[20:]).timestamp())
    except ValueError:
        raise ExperimentError(f"The export holds an unreadable date: {text[:40]!r}. Nothing was changed. "
                              f"Next: report it at {ISSUES}") from None


def _in(units: dict, value: str, unit: str) -> float:
    if unit not in units:
        raise ExperimentError(f"The export uses an unknown unit: {str(unit)[:20]!r}. Nothing was changed. "
                              f"Next: report it at {ISSUES}")
    return float(value) * units[unit]


class _Reader:
    """Turns the export's elements into rows, and remembers when it was made and where."""

    def __init__(self, kinds: set):
        self.kinds, self.rows, self.exported = kinds, [], ""
        self.begins, self.zones = "", {}
        self.workout, self.statistics = None, []

    def start(self, tag: str, given: dict) -> None:
        if tag == "Record":
            self.begins = given.get("startDate", "")
            kind = TYPES.get(given.get("type"))
            if kind in self.kinds and "value" in given:
                self._record(kind, given)
        elif tag == "Workout":
            self.begins, self.workout, self.statistics = given.get("startDate", ""), given, []
        elif tag == "WorkoutStatistics" and "sum" in given:
            self.statistics.append(given)
        elif tag == "MetadataEntry" and given.get("key") == "HKTimeZone":
            zone = given.get("value", "")
            self.zones[zone] = max(self.begins, self.zones.get(zone, ""))
        elif tag == "ExportDate":
            self.exported = given.get("value", "")

    def end(self, tag: str) -> None:
        if tag == "Workout" and "workouts" in self.kinds:
            self._workout(self.workout, self.statistics)

    def _record(self, kind: str, given: dict) -> None:
        begins, ends = _seconds(given["startDate"]), _seconds(given["endDate"])
        value, detail = given["value"], ""
        if kind == "sleep":
            detail = value.removeprefix("HKCategoryValueSleepAnalysis")
            value = ends - begins if detail.startswith("Asleep") else 0
        elif kind == "weight":
            value = _in(TO_KG, value, given.get("unit"))
        self.rows.append(Row(kind, begins, ends, given.get("sourceName", ""), float(value), detail))

    def _workout(self, given: dict, statistics: list) -> None:
        """Older iPhones write the totals on the workout itself, newer ones in statistics below it."""
        begins, ends = _seconds(given["startDate"]), _seconds(given["endDate"])
        km = _in(TO_KM, given.get("totalDistance", "0"), given.get("totalDistanceUnit", "km"))
        kcal = _in(TO_KCAL, given.get("totalEnergyBurned", "0"), given.get("totalEnergyBurnedUnit", "kcal"))
        parts = [(one.get("type", ""), one["sum"], one.get("unit")) for one in statistics]
        km = km or sum(_in(TO_KM, total, unit) for name, total, unit in parts if "TypeIdentifierDistance" in name)
        kcal = kcal or sum(_in(TO_KCAL, total, unit) for name, total, unit in parts if "ActiveEnergyBurned" in name)
        minutes = float(given["duration"]) if given.get("durationUnit") == "min" else (ends - begins) / 60
        detail = {"type": given["workoutActivityType"].removeprefix("HKWorkoutActivityType"),
                  "distance_km": round(km, 2) or None, "energy_kcal": round(kcal) or None}
        self.rows.append(Row("workouts", begins, ends, given.get("sourceName", ""), minutes, json.dumps(detail)))

    def zone(self) -> str:
        """The time zone the phone was in when it exported: the newest one named in the file that has the export's
        UTC offset. Empty, for this computer's own, when the file names none."""
        there = datetime.fromisoformat(self.exported[:19] + self.exported[20:])
        for name in sorted(self.zones, key=self.zones.get, reverse=True):
            try:
                if there.astimezone(ZoneInfo(name)).utcoffset() == there.utcoffset():
                    return name
            except (KeyError, ValueError, OSError):  # not a zone this computer knows
                continue
        return ""


# -- The local copy -------------------------------------------------------------------

def _store() -> Path:
    from ....environment import global_config_dir

    return global_config_dir() / "health.db"


def _fill(database, path: Path, kinds: list, zone: Optional[str]) -> str:
    """Replace these kinds with what the export holds. An export is the whole history, so what was deleted or
    corrected in Health since the last one is corrected here too. Returns the UTC offset the phone had."""
    reader, parser = _Reader(set(kinds)), expat.ParserCreate()
    parser.StartElementHandler, parser.EndElementHandler = reader.start, reader.end
    database.executemany("DELETE FROM records WHERE kind = ?", [(kind,) for kind in kinds])
    with _export(path) as (handle, head):
        for chunk in _chunks(handle, head):
            parser.Parse(chunk, False)
            database.executemany("INSERT OR IGNORE INTO records VALUES (?, ?, ?, ?, ?, ?)", reader.rows)
            reader.rows.clear()
        parser.Parse(b"", True)
    exported, zone = _seconds(reader.exported), reader.zone() if zone is None else zone
    database.executemany("INSERT OR REPLACE INTO imports VALUES (?, ?, ?)", [(kind, exported, zone) for kind in kinds])
    return reader.exported[-5:]


def _counts(database) -> dict:
    return dict(database.execute("SELECT kind, count(*) FROM records GROUP BY kind"))


@contextmanager
def _opened():
    nothing = ExperimentError("Nothing is imported yet. Next: co health import <path to export.zip>")
    if not _store().exists():
        raise nothing
    with closing(sqlite3.connect(_store())) as database:
        if not database.execute("SELECT 1 FROM imports").fetchone():
            raise nothing
        yield database


def _zone(name: str):
    try:
        return ZoneInfo(name) if name else None  # None is this computer's own zone everywhere below
    except (KeyError, ValueError, OSError):
        raise ExperimentError(f"{name} is not a time zone. Next: use a name such as --tz Australia/Sydney") from None


# -- Counting -------------------------------------------------------------------------

def _merge(spans: list) -> list:
    merged = []
    for begins, ends in sorted(spans):
        if merged and begins <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(ends, merged[-1][1]))
        else:
            merged.append((begins, ends))
    return merged


def _once(rows: list) -> list:
    """One device at a time. A watch and a phone both record the same walk, so adding every record counts it twice.
    The source with the most goes first; another source counts only where nothing counted so far overlaps it."""
    totals, kept, taken = Counter(), [], []
    for row in rows:
        totals[row.source] += row.value
    for source, _ in totals.most_common():
        free = [row for row in rows if row.source == source and not _overlaps(taken, row)]
        kept += free
        taken = _merge(taken + [(row.begins, row.ends) for row in free])
    return sorted(kept, key=lambda row: row.begins)


def _overlaps(taken: list, row: Row) -> bool:
    before = bisect_left(taken, (row.ends,))
    return before > 0 and taken[before - 1][1] > row.begins


def _sleeps(rows: list) -> list:
    """Records split where nobody slept for some hours: a night is one sleep, a nap another."""
    sleeps, until = [], None
    for row in rows:
        if until is None or row.begins - until > SAME_SLEEP:
            sleeps.append([])
        sleeps[-1].append(row)
        until = max(until or 0, row.ends)
    return sleeps


class _Window:
    """The days asked about, in the time zone of the phone."""

    def __init__(self, database, kind: str, first: Optional[date], days: int, until: Optional[datetime]):
        self.exported, name = database.execute("SELECT exported, zone FROM imports WHERE kind = ?", (kind,)).fetchone()
        self.zone, self.zone_name = _zone(name), name or "this computer's"
        self.last = min(until.date(), self.day(self.exported)) if until else self.day(self.exported)
        self.first = max(first or self.last - timedelta(days=days - 1), date(1971, 1, 1))
        self.database = database

    def at(self, seconds: int) -> datetime:
        return datetime.fromtimestamp(seconds, self.zone)

    def day(self, seconds: int) -> date:
        return self.at(seconds).date()

    def days(self, kind: str) -> list:
        """(day, records) pairs, newest first. A sleep belongs to the day it ends on, all else to the day it starts on."""
        margin = timedelta(days=2)  # a night begins the day before
        edges = [datetime.combine(day, time(), self.zone).timestamp() for day in (self.first - margin, self.last + margin)]
        rows = [Row(*one) for one in self.database.execute(
            "SELECT * FROM records WHERE kind = ? AND begins >= ? AND begins < ? ORDER BY begins", (kind, *edges))]
        if kind == "sleep":
            found = [(self.day(max(row.ends for row in sleep)), sleep) for sleep in _sleeps(rows)]
        else:
            found = [(day, list(some)) for day, some in groupby(rows, key=lambda row: self.day(row.begins))]
        return [(day, some) for day, some in reversed(found) if self.first <= day <= self.last]

    def about(self) -> dict:
        about = {"from": str(self.first), "to": str(self.last), "time_zone": self.zone_name,
                 "exported": self.at(self.exported).strftime("%Y-%m-%d %H:%M")}
        if self.last == self.day(self.exported) < datetime.now(self.zone).date():
            about["note"] = "Nothing after the export is in here. For newer days, export again on the iPhone and import."
        return about


# -- What each kind looks like --------------------------------------------------------

def _hours(spans) -> float:
    return round(sum(ends - begins for begins, ends in spans) / 3600, 2)


def _workouts(window: _Window, day: date, rows: list) -> list:
    return [{"day": str(day), "start": window.at(row.begins).strftime("%H:%M"), "minutes": round(row.value, 1),
             **json.loads(row.detail), "source": row.source} for row in reversed(_once(rows))]


def _sleep(window: _Window, day: date, rows: list) -> list:
    """One sleep. Some apps write a whole night and its stages, so asleep is the time covered, not the sum."""
    kept = _once([row for row in rows if row.detail != "InBed"])
    asleep = _merge([(row.begins, row.ends) for row in kept if row.value])
    in_bed = _merge([(row.begins, row.ends) for row in rows if row.detail == "InBed"])
    spans = asleep or in_bed or _merge([(row.begins, row.ends) for row in kept])
    stages = {f"{stage.lower()}_hours": _hours((row.begins, row.ends) for row in kept if row.detail.endswith(stage))
              for stage in ("Deep", "REM", "Core", "Awake") if any(row.detail.endswith(stage) for row in kept)}
    return [{"day": str(day), "from": window.at(spans[0][0]).strftime("%Y-%m-%d %H:%M"),
             "to": window.at(spans[-1][1]).strftime("%Y-%m-%d %H:%M"), "asleep_hours": _hours(asleep) if asleep else None,
             **stages, **({"in_bed_hours": _hours(in_bed)} if in_bed else {}), "source": _sources(kept or rows)}]


def _sources(rows: list) -> str:
    return ", ".join(sorted({row.source for row in rows}))


def _steps(window: _Window, day: date, rows: list) -> list:
    kept = _once(rows)
    total = sum(row.value for row in kept)
    return [{"day": str(day), "steps": round(total), "source": _sources(kept),
             "also_counted_by_another_device": round(sum(row.value for row in rows) - total)}]


def _weight(window: _Window, day: date, rows: list) -> list:
    return [{"day": str(day), "time": window.at(row.begins).strftime("%H:%M"), "kg": round(row.value, 2),
             "source": row.source} for row in reversed(rows)]


def _heart(window: _Window, day: date, rows: list) -> list:
    beats = [row.value for row in rows]
    return [{"day": str(day), "lowest": round(min(beats)), "average": round(sum(beats) / len(beats)),
             "highest": round(max(beats)), "readings": len(beats)}]


SHOW = {"workouts": _workouts, "sleep": _sleep, "steps": _steps, "weight": _weight, "heart": _heart,
        "resting-heart": _heart}


def _lines(window: _Window, kind: str) -> list:
    return [line for day, rows in window.days(kind) for line in SHOW[kind](window, day, rows)]


def _total(lines: list, field: str) -> float:
    return round(sum(line.get(field) or 0 for line in lines), 1)


def _summary(kind: str, lines: list) -> dict:
    """Totals for one kind. Averages are over the days that have a record, and say how many those are."""
    days = len({line["day"] for line in lines})
    if kind == "workouts":
        by_type = {name: [line for line in lines if line["type"] == name] for name in sorted({line["type"] for line in lines})}
        return {"count": len(lines), "days": days, "minutes": _total(lines, "minutes"),
                "by_type": {name: {"count": len(some), "minutes": _total(some, "minutes"),
                                   "distance_km": _total(some, "distance_km") or None} for name, some in by_type.items()}}
    if kind == "weight":
        return {"measurements": len(lines), "latest_kg": lines[0]["kg"] if lines else None,
                "change_kg": round(lines[0]["kg"] - lines[-1]["kg"], 2) if len(lines) > 1 else None}
    if not lines:
        return {"days": 0}
    if kind == "steps":
        return {"days": days, "total": round(_total(lines, "steps")), "average_a_day": round(_total(lines, "steps") / days)}
    if kind == "sleep":
        answer = {"nights": days}
        for name in ("asleep_hours", "deep_hours", "rem_hours", "in_bed_hours"):
            if nights := {line["day"] for line in lines if line.get(name)}:
                answer[f"average_{name}"] = round(_total(lines, name) / len(nights), 1)
        return answer
    return {"days": days, "lowest": min(line["lowest"] for line in lines),
            "average": round(_total(lines, "average") / days), "highest": max(line["highest"] for line in lines)}


# -- Commands -------------------------------------------------------------------------

@health_app.command("import", epilog="Example: co health import ~/Downloads/export.zip  |  co health import export.zip --kind weight --kind resting-heart")
def import_(
    path: Path = typer.Argument(..., help="export.zip from the Health app, or the export.xml inside it"),
    kinds: Optional[List[Kind]] = typer.Option(
        None, "--kind", help="What to keep; repeat for more. Without it: workouts, sleep, steps, weight. Heart rate is "
                             "kept only when named here; cycle and medical records never are"),
    zone: Optional[str] = typer.Option(None, "--tz", help="Time zone that days are counted in, such as Australia/Sydney; "
                                                          "without it, the one the phone was in"),
):
    """Copy the named kinds from an Apple Health export. Writes them to a file on this computer that only you can read. A later import replaces them, so nothing is counted twice."""
    kinds, path = sorted({kind.value for kind in kinds or USUAL}), path.expanduser()
    _zone(zone or "")
    with _export(path):
        pass  # a wrong file is refused before anything is written
    _store().parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(_store(), os.O_WRONLY | os.O_CREAT, 0o600))
    with closing(sqlite3.connect(_store())) as database:
        database.executescript(TABLES)
        before = _counts(database)
        try:
            with database:
                offset = _fill(database, path, kinds, zone)
        except ExperimentError:
            raise
        except (expat.ExpatError, zipfile.BadZipFile, zlib.error, EOFError, KeyError, ValueError) as error:
            raise ExperimentError(f"{path} is damaged or was cut short ({error}). Nothing was changed. Next: copy the "
                                  "file from the iPhone again, or export again") from None
        after = _counts(database)
        window = _Window(database, kinds[0], None, 1, None)
        newest = {kind: str(window.day(begins)) for kind, begins in database.execute(
            "SELECT kind, max(begins) FROM records GROUP BY kind")}
    about = window.about()
    elsewhere = window.zone is None and window.at(window.exported).astimezone().strftime("%z") != offset
    note = {"note": f"The export names no time zone. The phone was at UTC{offset} and this computer is not, so days may "
                    "begin at the wrong hour. Import again with --tz to set the zone."} if elsewhere else {}
    emit({"imported": {kind: {"records": after.get(kind, 0), "before": before.get(kind, 0), "newest": newest.get(kind)}
                       for kind in kinds},
          "exported": about["exported"], "time_zone": about["time_zone"], "stored_in": str(_store()), **note})


@health_app.command("summary", epilog="Example: co health summary --days 7  |  co health summary --days 7 --until 2026-12-20")
def summary(days: int = typer.Option(7, min=1, max=36500, help="How many days, counting back from --until"),
            until: Optional[datetime] = Until):
    """Show totals and averages for a week or any number of days: workouts, sleep, steps, weight. Read-only."""
    with _opened() as database:
        imports = dict(database.execute("SELECT kind, exported FROM imports ORDER BY exported"))
        window = _Window(database, list(imports)[-1], None, days, until)
        answer = window.about()
        for kind in SHOW:
            if kind in imports:
                older = {"exported": window.at(imports[kind]).strftime("%Y-%m-%d %H:%M")}
                answer[kind] = {**_summary(kind, _lines(window, kind)), **(older if imports[kind] < window.exported else {})}
    emit(answer)


@health_app.command("list", epilog="Example: co health list workouts --since 2026-12-01  |  co health list weight --days 90")
def list_(
    kind: Kind = typer.Argument(..., help="workouts, sleep, steps, weight, heart or resting-heart"),
    days: int = typer.Option(30, min=1, max=36500, help="How many days, counting back from --until"),
    since: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], help="First day, instead of --days"),
    until: Optional[datetime] = Until,
    limit: int = typer.Option(100, "--limit", "-n", min=1, help="How many lines, newest first"),
):
    """List each workout, sleep or weighing, or one line a day for steps and heart rate, newest first. Read-only."""
    with _opened() as database:
        if not database.execute("SELECT 1 FROM imports WHERE kind = ?", (kind.value,)).fetchone():
            raise ExperimentError(f"{kind.value} is not imported. Next: co health import <export.zip> --kind {kind.value}")
        window = _Window(database, kind.value, since.date() if since else None, days, until)
        lines = _lines(window, kind.value)
    emit({**window.about(), kind.value: lines[:limit], "more": max(0, len(lines) - limit)})


@health_app.command("forget", epilog="Example: co health forget")
def forget():
    """Deletes everything co imported from Apple Health on this computer. The export file and the iPhone keep theirs."""
    found = _store().exists()
    for path in (_store(), _store().with_name("health.db-journal")):
        path.unlink(missing_ok=True)
    emit({"forgotten": found, "note": "The export file itself is still where you saved it." if found
          else "Nothing was imported."})

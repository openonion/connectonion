"""co footage (#4225): what is on a camera's memory card, by day and place, and a checked copy of it.

read_media() is the part to reuse: time, length and place of any video or photo, with the clock each time came from.
"""

import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import chain, count
from math import cos, hypot, radians
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

footage_app = group(
    "footage",
    "Camera files: sort the video and photos of a drone or action camera, such as DJI or GoPro, by day and place.",
    "the exiftool program (brew install exiftool, apt install libimage-exiftool-perl, or exiftool.org). No sign-in, "
    "and nothing leaves this computer. It never writes, moves or deletes on the card",
    "scan /Volumes/CARD",
    writes="Writes only with copy --yes, and only to the folder you name.",
)

VIDEOS = {".mp4", ".mov", ".insv", ".360", ".m4v", ".avi", ".mts"}
PHOTOS = {".jpg", ".jpeg", ".dng", ".heic", ".png", ".insp", ".gpr", ".arw", ".cr2", ".cr3", ".nef", ".raf", ".rw2"}
TAGS = ["Model", "CompressorName", "DateTimeOriginal", "OffsetTimeOriginal", "CreationDate", "CreateDate", "Duration",
        "GPSLatitude", "GPSLongitude", "RelativeAltitude", "ImageWidth", "ImageHeight", "VideoFrameRate", "ISO",
        "FNumber", "ExposureTime"]
SYSTEM_FOLDERS = {"System Volume Information", "$RECYCLE.BIN", "lost+found"}
CLOCKS = {
    "local": "the camera's own clock, set to local time",
    "utc": "UTC; --utc-offset turns it into local time",
    "utc-or-local": "the video's own date. The MP4 standard says UTC and some cameras write local time, so the day can "
                    "be off by one. If it is UTC, --utc-offset turns it into local time",
}
FOLDER = typer.Argument(..., help="The card, or any folder with camera files. Folders inside it are read too")
EXACT = typer.Option(False, "--exact", help="Print places exactly as recorded instead of to about 100 m")
OFFSET = typer.Option(None, "--utc-offset", help="Your time zone there, such as +10:00. Moves times whose clock is utc "
                                                 "or utc-or-local to local time")


# -- One file: time, length, place --------------------------------------------------

def _exiftool(paths: list, tags: list, *options: str) -> dict:
    """{path: tags}. A file exiftool cannot read has no tags."""
    if not shutil.which("exiftool"):
        raise ExperimentError("The exiftool program is not installed. Next: brew install exiftool (macOS), "
                              "apt install libimage-exiftool-perl (Linux), or get it from exiftool.org (Windows)")
    if odd := next((path for path in paths if "\n" in str(path)), None):  # one line is one word to exiftool
        raise ExperimentError(f"{str(odd)!r} has a line break in its name. Next: rename it, then repeat the command")
    asked = [*options, *(f"-{tag}" for tag in tags), *(path.as_posix() for path in paths)]
    # -config "" ignores a personal settings file, which could change dates; -@ - reads the rest from stdin.
    done = subprocess.run(["exiftool", "-config", "", "-json", "-n", "-charset", "filename=utf8", "-@", "-"],
                          input="\n".join(asked), capture_output=True, encoding="utf-8")
    if not done.stdout.strip():
        raise ExperimentError(f"exiftool read nothing: {' '.join(done.stderr.split())[:300]}. Next: exiftool -ver")
    return {Path(one["SourceFile"]): one for one in json.loads(done.stdout)}


def _date(value) -> Optional[datetime]:
    """A date in exiftool's form. None when it is missing, or no real date, as in 0000:00:00 or a damaged file."""
    found = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d:\d\d:\d\d)(?:\.\d+)?([+-]\d\d:\d\d)?", str(value or ""))
    try:
        return datetime.fromisoformat(f"{found[1]}-{found[2]}-{found[3]}T{found[4]}{found[5] or ''}") if found else None
    except ValueError:
        return None


def _place(lat, lon) -> tuple:
    """(lat, lon), or two None. A drone without a fix writes 0,0 and one DJI firmware wrote radians. Both end up
    within 3 degrees of 0,0, where there is only sea."""
    if lat is None or lon is None or not abs(lat) <= 90 or not abs(lon) <= 180 or (abs(lat) < 1.6 and abs(lon) < 3.2):
        return None, None
    return lat, lon


def read_srt(path: Path) -> dict:
    """Start time, first place and greatest height in the text file that DJI drones write next to a video."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    when = re.search(r"(20\d\d)[-.](\d\d?)[-.](\d\d?) (\d\d:\d\d:\d\d)", text)
    places = [_place(float(lat), float(lon)) for lat, lon in re.findall(
        r"latitude ?: ?(-?\d+\.\d+)\] ?\[longt?itude ?: ?(-?\d+\.\d+)", text)]
    for first, second, height in re.findall(r"GPS ?\((-?\d+\.\d+), ?(-?\d+\.\d+), ?(-?\d+\.?\d*)", text):
        # DJI writes GPS(longitude,latitude,16) on most drones and GPS(latitude,longitude,0.3M) on the Matrice 300.
        lat, lon = (first, second) if "." in height else (second, first)
        places.append(_place(float(lat), float(lon)))
    heights = [float(one) for one in re.findall(r"(?:rel_alt: ?|BAROMETER[:(] ?|\bH |\bHb:)(-?\d+\.?\d*)", text)]
    lat, lon = next((place for place in places if place[0] is not None), (None, None))
    return {"time": _date(f"{when[1]}:{when[2]:0>2}:{when[3]:0>2} {when[4]}") if when else None, "lat": lat, "lon": lon,
            "height_m": max(heights, default=None)}


def _gopro_time(camera: Optional[datetime], gps: dict) -> tuple:
    """(time, clock, where from, note). A GoPro stamps files with its own clock and also records satellite time."""
    satellite = _date(gps.get("GPSDateTime"))
    if not camera or not satellite:
        return camera, "local", "camera", None
    behind = camera - satellite
    zone = timedelta(minutes=15) * round(behind / timedelta(minutes=15))
    if abs(zone) <= timedelta(hours=14) and abs(behind - zone) < timedelta(minutes=5):
        return (camera.replace(tzinfo=timezone(zone)), "local", "camera", None) if zone else (camera, "utc", "camera", None)
    # A clock that nobody set starts years in the past, so without a fix (mode 2 or 3) the later one is believed.
    if (gps.get("GPSMeasureMode") or 0) < 2 and satellite < camera:
        return camera, "local", "camera", f"Satellite time says {satellite.isoformat()} UTC, but without a fix."
    return satellite, "utc", "gps", f"The camera's clock was wrong: it said {camera.isoformat()}."


def _when(path: Path, tags: dict, srt: dict, gps: dict) -> tuple:
    """(time, clock, where from, note), from the source that is clearest about its clock."""
    named = re.match(r"DJI_(20\d\d)(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)_", path.name, re.IGNORECASE)
    taken, zoned, created = (_date(tags.get(tag)) for tag in ("DateTimeOriginal", "CreationDate", "CreateDate"))
    if taken:
        taken = _date(f"{tags['DateTimeOriginal']}{tags.get('OffsetTimeOriginal', '')}")
        return taken, "local", "photo" if path.suffix.lower() in PHOTOS else "video", None
    if srt.get("time"):
        return srt["time"], "local", "srt", None
    if zoned and zoned.tzinfo:
        return zoned, "local", "video", None
    if named:
        return _date("{}:{}:{} {}:{}:{}".format(*named.groups())), "local", "file name", None
    if _is_gopro(tags):
        return _gopro_time(created, gps)
    return created, "utc-or-local", "video", None


def _is_gopro(tags: dict) -> bool:
    return "GoPro" in f"{tags.get('CompressorName')} {tags.get('Model')}"


def read_media(paths: list, sidecars: dict) -> list:
    """One dict for each video or photo: time, clock, length, place, height and camera. Reads only.

    sidecars maps a video to its .SRT. A missing fact is None, never a guess.
    """
    tags = _exiftool(paths, TAGS) if paths else {}
    gopros = [path for path in paths if path.suffix.lower() in VIDEOS and _is_gopro(tags.get(path, {}))]
    gps = _exiftool(gopros, ["GPSDateTime", "GPSMeasureMode"], "-ee") if gopros else {}  # -ee: read inside the video
    read = []
    for path in paths:
        mine, srt = tags.get(path, {}), read_srt(sidecars[path]) if path in sidecars else {}
        when, clock, source, note = _when(path, mine, srt, gps.get(path, {}))
        if path.suffix.lower() in VIDEOS and not mine.get("Duration"):
            note = "No length found. The video may be damaged, as when the battery ran out while it was written."
        lat, lon = _place(mine.get("GPSLatitude"), mine.get("GPSLongitude"))
        if lat is None:
            lat, lon = srt.get("lat"), srt.get("lon")
        height = mine.get("RelativeAltitude")
        read.append({
            "file": path, "kind": "video" if path.suffix.lower() in VIDEOS else "photo", "bytes": path.stat().st_size,
            "time": when, "clock": clock if when else None, "time_from": source if when else None, "note": note,
            "seconds": round(float(mine["Duration"]), 1) if mine.get("Duration") else None, "lat": lat, "lon": lon,
            "height_m": srt.get("height_m") if height is None else float(height), "camera": mine.get("Model"),
            "tags": mine,
        })
    return read


# -- A folder: which files belong together ------------------------------------------

def _look(folder: Path) -> tuple:
    """(videos and photos, {one of them: the files that go with it}, everything else). Hidden files are left out:
    macOS leaves a ._DJI_0001.MP4 next to each file."""
    folder = folder.expanduser().absolute()
    if not folder.is_dir():
        raise ExperimentError(f"{folder} is not a folder. Next: check that the card is in, and give its path")
    try:
        os.listdir(folder)
    except PermissionError:
        raise ExperimentError(f"This app may not read {folder}. Next: on macOS, System Settings > Privacy & Security > "
                              "Files and Folders, turn on Removable Volumes for the app that runs co") from None
    found = _files(folder)
    media = [path for path in found if path.suffix.lower() in VIDEOS | PHOTOS]
    if not media:
        raise ExperimentError(f"No video or photo in {folder}. Next: give the folder that holds DCIM")
    # A video wins over a photo of the same name, because .SRT, .LRF and .THM files belong to videos.
    owners = {(path.parent, _stem(path)): path for path in sorted(media, key=lambda path: path.suffix.lower() in VIDEOS)}
    beside, others = {}, []
    for path in sorted(set(found) - set(media)):
        owner = owners.get((path.parent, _stem(path)))
        beside.setdefault(owner, []).append(path) if owner else others.append(path)
    return media, beside, others


def _files(folder: Path) -> list:
    """Every file below folder. A folder that cannot be read stops the command: its files would be missing without a
    word, and the card may be erased after the copy."""
    def unreadable(error):
        raise ExperimentError(f"{error.filename} cannot be read ({error.strerror}), so what is in it would be left out. "
                              "Next: check the card, or give one folder inside it")

    found = []
    for place, folders, names in os.walk(folder, onerror=unreadable):
        folders[:] = [name for name in folders if not name.startswith(".") and name not in SYSTEM_FOLDERS]
        found += [Path(place, name) for name in names if not name.startswith(".")]
    return sorted(found)


def _stem(path: Path) -> str:
    """The name that a video shares with its side files. GoPro calls the small copy of GX010042.MP4 GL010042.LRV."""
    return re.sub(r"^(GL|GX|GH|GS)(?=\d{6}$)", "G", path.stem.upper())


def _read(media: list, beside: dict, utc_offset: Optional[str]) -> list:
    srts = {owner: path for owner, paths in beside.items() for path in paths if path.suffix.lower() == ".srt"}
    zone = None
    if utc_offset:
        if not re.fullmatch(r"[+-](0\d|1[0-4]):[0-5]\d", utc_offset):
            raise ExperimentError(f"--utc-offset {utc_offset} is not a time zone such as +10:00 or -03:30. "
                                  "Next: co footage --help")
        zone = datetime.fromisoformat(f"2000-01-01T00:00:00{utc_offset}").tzinfo
    files = read_media(media, srts)
    for one in files:
        if zone and one["clock"] in ("utc", "utc-or-local"):
            one["time"] = one["time"].replace(tzinfo=timezone.utc).astimezone(zone)
            one["clock"] = "local"
        one["beside"] = beside.get(one["file"], [])
    return sorted(files, key=lambda one: (one["time"] is None, (one["time"] or datetime.min).replace(tzinfo=None)))


def _short(one: dict, exact: bool, base: Path = None) -> dict:
    """One file as printed, without what is not known."""
    place = None if one["lat"] is None else [one["lat"], one["lon"]] if exact else [round(one["lat"], 3), round(one["lon"], 3)]
    shown = {"file": str(one["file"].relative_to(base) if base else one["file"]), "kind": one["kind"],
             "time": one["time"].isoformat() if one["time"] else None, "clock": one["clock"],
             "time_from": one["time_from"], "seconds": one["seconds"], "place": place, "height_m": one["height_m"],
             "camera": one["camera"], "bytes": one["bytes"], "beside": [path.name for path in one["beside"]] or None,
             "note": one["note"]}
    return {name: value for name, value in shown.items() if value is not None or name in ("time", "place")}


def _day(one: dict) -> str:
    return one["time"].date().isoformat() if one["time"] else "no-date"


def _places(files: list, exact: bool) -> list:
    """Where files were taken, one line for everything within about a kilometre of its first file."""
    spots = []
    for one in files:
        if one["lat"] is None:
            continue
        near = next((spot for spot in spots if hypot(
            one["lat"] - spot["lat"], (one["lon"] - spot["lon"]) * cos(radians(one["lat"]))) < 0.009), None)
        if near:
            near["files"] += 1
        else:
            spots.append({"lat": one["lat"], "lon": one["lon"], "files": 1})
    return [{"place": [spot["lat"], spot["lon"]] if exact else [round(spot["lat"], 3), round(spot["lon"], 3)],
             "files": spot["files"]} for spot in spots]


def _clocks(files: list) -> dict:
    """What the clocks used in this answer mean, but only when one of them is not plain local time."""
    used = {one["clock"] for one in files if one["clock"]}
    return {"clocks": {name: CLOCKS[name] for name in CLOCKS if name in used}} if used - {"local"} else {}


@footage_app.command("scan", epilog="Example: co footage scan /Volumes/CARD  |  co footage scan /Volumes/CARD --files")
def scan(
    folder: Path = FOLDER,
    files: bool = typer.Option(False, "--files", help="List every file with its time, length and place too"),
    exact: bool = EXACT,
    utc_offset: Optional[str] = OFFSET,
):
    """Show what is on a card: videos and photos for each day, their length and size, and where they were taken. Read-only."""
    media, beside, others = _look(folder)
    read = _read(media, beside, utc_offset)
    days = []
    for day in dict.fromkeys(map(_day, read)):
        mine = [one for one in read if _day(one) == day]
        days.append({
            "day": day, "videos": sum(one["kind"] == "video" for one in mine),
            "photos": sum(one["kind"] == "photo" for one in mine),
            "video_minutes": round(sum(one["seconds"] or 0 for one in mine if one["kind"] == "video") / 60, 1),
            "bytes": sum(one["bytes"] for one in mine), "places": _places(mine, exact),
            "without_place": sum(one["lat"] is None for one in mine),
            "clocks": dict(Counter(one["clock"] for one in mine if one["clock"])),
        })
    base = folder.expanduser().absolute()
    emit({"folder": str(base), "files": len(read), "bytes": sum(one["bytes"] for one in read), "days": days,
          "without_date": [str(one["file"].relative_to(base)) for one in read if not one["time"]],
          "side_files": sum(map(len, beside.values())),
          "other_files": dict(Counter(path.suffix.lower() or path.name for path in others)),
          "notes": {str(one["file"].relative_to(base)): one["note"] for one in read if one["note"]}, **_clocks(read),
          **({"each": [_short(one, exact, base) for one in read]} if files else {})})


@footage_app.command("show", epilog="Example: co footage show DJI_0042.MP4  |  co footage show DJI_0042.JPG --exact")
def show(
    file: Path = typer.Argument(..., help="One video or photo"),
    exact: bool = EXACT,
    utc_offset: Optional[str] = OFFSET,
):
    """Show one video or photo: time and which clock it is from, length, place, greatest height above take-off, and camera settings. Read-only."""
    file = file.expanduser().absolute()
    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: co footage scan {file.parent}")
    if file.suffix.lower() not in VIDEOS | PHOTOS:
        raise ExperimentError(f"{file.name} is not a video or photo. Next: co footage scan {file.parent} --files")
    beside = [path for path in sorted(file.parent.iterdir()) if _stem(path) == _stem(file) and path != file
              and path.suffix.lower() not in VIDEOS | PHOTOS and not path.name.startswith(".")]
    one = _read([file], {file: beside}, utc_offset)[0]
    names = {"ImageWidth": "pixels_wide", "ImageHeight": "pixels_high", "VideoFrameRate": "frames_per_second", "ISO": "iso",
             "FNumber": "f_number", "ExposureTime": "exposure_seconds"}
    emit({**_short(one, exact), **{name: one["tags"][tag] for tag, name in names.items() if tag in one["tags"]},
          **_clocks([one])})


# -- Copy ---------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _plan(read: list, to: Path, by: str) -> list:
    """(from, to) for every file. Side files keep their video's name, and a second DJI_0001 of the same day, from
    another folder of the card, gets its folder's name added, and a number when that is taken too."""
    plan, taken = [], set()
    for one in sorted(read, key=lambda one: one["file"]):
        folder = to / (_day(one) if by == "day" or not one["time"] else _day(one)[:7])
        files = [one["file"], *one["beside"]]
        place = one["file"].parent.name
        for extra in chain(["", f"-{place}"], (f"-{place}-{number}" for number in count(2))):
            targets = [folder / f"{path.stem}{extra}{path.suffix}" for path in files]
            if not taken.intersection(str(target).lower() for target in targets):
                break
        taken.update(str(target).lower() for target in targets)
        plan += zip(files, targets)
    return plan


def _already(source: Path, target: Path) -> Optional[bool]:
    """None when target is not there, True when it is this file, False when it is a different one."""
    if not target.exists():
        return None
    old, new = source.stat(), target.stat()
    if old.st_size != new.st_size:
        return False
    # A finished copy has the card's date; exFAT keeps it to 2 seconds. Any other date is settled by the contents.
    return abs(old.st_mtime - new.st_mtime) <= 2 or _sha256(source) == _sha256(target)


def _copy(source: Path, target: Path) -> None:
    """Copy one file under a temporary name, read it back, and give it its name only when the checksums match."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part, checksum = target.with_name(f".{target.name}.co-part"), hashlib.sha256()
    try:
        with open(source, "rb") as old, open(part, "wb") as new:
            while block := old.read(4 << 20):
                checksum.update(block)
                new.write(block)
            new.flush()
            os.fsync(new.fileno())
        stat = source.stat()
        if part.stat().st_size != stat.st_size or _sha256(part) != checksum.hexdigest():
            raise ExperimentError(f"The copy of {source.name} is not the same as the file on the card and was thrown "
                                  "away. Next: check the card, the cable and the disk, then repeat the command")
        os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        if target.exists():
            raise FileExistsError(errno.EEXIST, "another file took this name just now")
        part.rename(target)
    finally:
        part.unlink(missing_ok=True)


def _summary(to: Path, plan: list, state: dict, others: list) -> dict:
    renamed = [target.name for source, target in plan if source.name != target.name]
    return {
        "to": str(to), "folders": dict(sorted(Counter(target.parent.name for _, target in plan if state[target] is None).items())),
        "already_there": sum(there is True for there in state.values()),
        "different_file_there": [str(target) for target, there in state.items() if there is False],
        "renamed": {"files": len(renamed), "such_as": renamed[0], "because": "two folders of the card hold a file of the "
                    "same name"} if renamed else {},
        "not_copied": dict(Counter(path.suffix.lower() or path.name for path in others)),
    }


def _free(folder: Path) -> int:
    return shutil.disk_usage(next(place for place in (folder, *folder.parents) if place.exists())).free


@footage_app.command("copy", epilog="Example: co footage copy /Volumes/CARD --to ./trip --by day  |  "
                                    "co footage copy /Volumes/CARD --to ./trip --by day --yes")
def copy(
    folder: Path = FOLDER,
    to: Path = typer.Option(..., "--to", help="The folder to copy into. Made when it is not there"),
    by: str = typer.Option("day", "--by", help="One folder for each day (2026-12-25) or month (2026-12)"),
    utc_offset: Optional[str] = OFFSET,
    yes: bool = typer.Option(False, "--yes", help="Copy. Without it, only the plan is printed"),
):
    """Copy a card's videos, photos and their side files (.SRT, .LRF, .THM) into a folder for each day, and compare every copy with the card by checksum. Creates files only with --yes; without it, prints the plan.

    Nothing is ever replaced, and the card is only read. After an interruption the same command goes on where it stopped.
    """
    if by not in ("day", "month"):
        raise ExperimentError("--by must be day or month. Next: co footage copy --help")
    card, to = folder.expanduser().resolve(), to.expanduser().resolve()
    if card.is_dir() and any(place.exists() and place.samefile(card) for place in (to, *to.parents)):
        raise ExperimentError(f"--to {to} is inside the folder that is read, and nothing is written there. "
                              "Next: give --to a folder on another disk")
    media, beside, others = _look(card)
    read = _read(media, beside, utc_offset)
    plan = _plan(read, to, by)
    state = {target: _already(source, target) for source, target in plan}
    missing = [(source, target) for source, target in plan if state[target] is None]
    needed, free = sum(source.stat().st_size for source, _ in missing), _free(to)
    summary = _summary(to, plan, state, others)
    if needed > free:
        raise ExperimentError(f"{to} has room for {free} bytes and {needed} are needed. Nothing was copied. "
                              "Next: free some space, or give --to another disk")
    if not mutation(yes, "Copy camera files and compare checksums", {**summary, "files_to_copy": len(missing),
                    "bytes_to_copy": needed, "bytes_free": free, **_clocks(read)}, {"from": str(card)},
                    "Only new files are made, in --to. To undo, delete them there; the card is not changed. "
                    "Files under different_file_there stay as they are and are not copied: give another --to for those."):
        return
    _copy_all(missing, needed)
    emit({"copied": len(missing), "bytes": needed, "compared": "sha256", **summary})


def _copy_all(missing: list, needed: int) -> None:
    done = said = 0
    for number, (source, target) in enumerate(missing, 1):
        if done * 10 // max(needed, 1) > said:  # a line for every tenth, so a long copy is seen to move
            said = done * 10 // max(needed, 1)
            typer.echo(f"{said * 10}% copied, now {number} of {len(missing)}: {source.name}", err=True)
        try:
            _copy(source, target)
        except OSError as error:  # the disk is full, the card was pulled out, or it cannot be read
            raise ExperimentError(f"Stopped at {source.name}: {error.strerror}. {number - 1} files are copied and "
                                  "compared, and no half file was left. Next: fix that, then repeat the same command; "
                                  "it goes on from here") from None
        done += source.stat().st_size

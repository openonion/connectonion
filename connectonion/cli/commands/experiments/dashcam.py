"""co dashcam (#4379): find a moment in a dashcam's many short files, look at it, and cut it out.

The card holds ordinary videos named after their time. ffmpeg reads them, and exiftool the speed that many hide inside.
"""

import hashlib
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Optional

import typer

from .api import ExperimentError, emit, group

dashcam_app = group(
    "dashcam",
    "Dashcam recordings: find the hard braking or the bang in hours of driving, look at it, and cut it out.",
    "put the camera's card in this computer. Needs ffmpeg and, for the speed, exiftool (brew install ffmpeg exiftool, or "
    "apt install ffmpeg libimage-exiftool-perl). No sign-in. Only a sheet made with look goes to the model that looks at it",
    "find /Volumes/DASHCAM",
    writes="Writes only new files, where you say; the card is only read.",
)

VIDEOS = {".mp4", ".mov", ".ts", ".avi", ".mkv"}
MARKED = re.compile(r"event|emr|emergency|lock|sos|^ro$", re.IGNORECASE)  # folders for the files a camera protects
NAME = re.compile(r"(?<!\d)(20\d\d|\d\d)[-_]?([01]\d)[-_]?([0-3]\d)[-_T]?([0-2]\d)[-_]?([0-5]\d)[-_]?([0-5]\d)(?!\d)(.*)")
BRAKING, IMPOSSIBLE = 3, 12  # m/s2: ordinary stops stay below 3, and no car reaches 12, so that is a lost satellite
LOUD = 12  # decibels above the usual sound of the same file
FOLDER = typer.Argument(..., help="The card, or a folder with its files. Folders inside it are read too")
FILE = typer.Argument(..., help="One video, as list and find print it")
FROM = typer.Option(None, "--from", help='Start: "2026-12-25 18:20", or 18:20 for the last day in the folder')
TO = typer.Option(None, "--to", help="End, in the same form")
AT = typer.Option(..., "--at", help="The moment in the file: 03:12, or 192 for seconds")


def _run(*command, check: bool = True, given: str = "") -> str:
    if not shutil.which(command[0]):
        raise ExperimentError(f"{command[0]} is not installed. Next: brew install ffmpeg (macOS), apt install ffmpeg "
                              "(Linux) or winget install ffmpeg (Windows)")
    done = subprocess.run(list(map(str, command)), input=given, capture_output=True, encoding="utf-8", errors="replace")
    if check and done.returncode:
        raise ExperimentError(f"{command[0]} failed: {' '.join(done.stderr.split())[-300:]}. Next: co dashcam --help")
    return done.stdout


def _recording(path: Path) -> dict:
    """When a file starts and how long it is. The start is in the name; without one, the file's date is its end."""
    length = _run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path, check=False)
    seconds = float(length) if re.match(r"\d", length) else 0
    start = datetime.fromtimestamp(int(path.stat().st_mtime)) - timedelta(seconds=round(seconds))
    source, camera = "file date", re.sub(r"\d", "", path.stem)
    named = NAME.search(path.stem)
    if named and 1 <= int(named[2]) <= 12 and 1 <= int(named[3]) <= 31 and int(named[4]) < 24:
        start = datetime(2000 + int(named[1]) % 100, *(int(named[number]) for number in range(2, 7)))
        source, camera = "name", re.sub(r"\d", "", named[7]).strip("_-")
    return {"file": path, "start": start, "end": start + timedelta(seconds=seconds), "seconds": seconds,
            "camera": camera, "time_from": source, "marked": any(map(MARKED.search, path.parts[-3:-1]))}


def _recordings(folder: Path, begin: Optional[str] = None, end: Optional[str] = None) -> list:
    folder = folder.expanduser().absolute()
    if not folder.is_dir():
        raise ExperimentError(f"{folder} is not a folder. Next: check that the card is in, and give its path")
    found = [path for path in folder.rglob("[!.]*") if path.suffix.lower() in VIDEOS]
    if not found:
        raise ExperimentError(f"No video in {folder}. Next: give the folder that holds the camera's recordings")
    recordings = sorted(map(_recording, found), key=lambda one: (one["start"], one["file"]))
    first, last = recordings[0]["start"], recordings[-1]["start"]
    after, before = _time(begin, last) if begin else first, _time(end, last) if end else datetime.max
    chosen = [one for one in recordings if one["start"] < before and one["end"] >= after]
    if not chosen:
        raise ExperimentError(f"No recording between those times. This folder holds {first} to {last}, on the camera's own "
                              f"clock. Next: co dashcam list {folder}")
    return chosen


def _time(text: str, last: datetime) -> datetime:
    try:
        return datetime.fromisoformat(text if len(text) > 5 else f"{last.date()} {text}")
    except ValueError:
        raise ExperimentError(f'{text} is not a time such as 18:20 or "2026-12-25 18:20". Next: co dashcam list --help') from None


def _speeds(one: dict) -> list:
    """[(recording, second in it, km/h)] from the satellite positions inside the video; empty when it has none."""
    speeds, first = [], None
    asked = "$SampleTime|$GPSDateTime|$GPSSpeed"
    for line in _run("exiftool", "-ee", "-n", "-q", "-q", "-f", "-p", asked, one["file"], check=False).splitlines():
        sample, when, speed = line.split("|")
        if sample == "-" and re.match(r"\d{4}:\d\d:\d\d \d\d:\d\d:\d\d", when):  # no position in the video, only a clock
            now = datetime.strptime(when[:19], "%Y:%m:%d %H:%M:%S")
            first = first or now
            sample = (now - first).total_seconds()
        if sample != "-" and speed != "-":
            speeds.append((one, float(sample), float(speed)))
    return speeds


def _brakings(speeds: list) -> list:
    """Where a car lost speed faster than an ordinary stop, over about two seconds. speeds runs on from file to file,
    because half of a braking can be in the next one."""
    events, clock = [], [one["start"] + timedelta(seconds=second) for one, second, _ in speeds]
    for number in range(1, len(speeds) - 1):
        took = (clock[number + 1] - clock[number - 1]).total_seconds()
        lost = (speeds[number - 1][2] - speeds[number + 1][2]) / 3.6
        if 0 < took <= 4 and BRAKING <= lost / took < IMPOSSIBLE:
            events.append({"recording": speeds[number][0], "second": speeds[number][1], "when": clock[number],
                           "braking": round(lost / took, 1)})
    return events


def _bangs(one: dict) -> list:
    """Every half second that is far louder than the usual sound of its file."""
    text = _run("ffmpeg", "-v", "error", "-i", one["file"], "-map", "0:a:0?", "-af", "aresample=8000,asetnsamples=4000,"
                "astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-",
                check=False)
    levels = [float(level) for level in re.findall(r"RMS_level=(-?\d+\.\d+)", text)]
    usual = median(levels or [0])
    return [{"recording": one, "second": number / 2, "when": one["start"] + timedelta(seconds=number / 2),
             "loud": round(level - usual)} for number, level in enumerate(levels) if level - usual >= LOUD]


def _strength(event: dict) -> float:
    return event.get("braking", 0) / BRAKING + event.get("loud", 0) / LOUD


def _moments(events: list) -> list:
    """Events less than five seconds apart are one moment, the strongest first. Braking of 3 m/s2 counts as much as 12
    decibels, and a file that the camera protected gets one more."""
    groups, last = [], datetime.min
    for event in sorted(events, key=lambda event: event["when"]):
        if event["when"] - last >= timedelta(seconds=5):
            groups.append([])
        groups[-1].append(event)
        last = event["when"]
    moments = []
    for events in groups:
        top, marked = max(events, key=_strength), any(event["recording"]["marked"] for event in events)
        most = {name: max(event.get(name, 0) for event in events) for name in ("braking", "loud")}
        moments.append({"file": str(top["recording"]["file"]), "at": _clock(top["second"]),
                        "time": top["when"].isoformat(timespec="seconds"), "braking_m_s2": most["braking"],
                        "louder_by_db": most["loud"], "protected_by_camera": marked, "score": round(_strength(most) + marked, 1)})
    return sorted(moments, key=lambda moment: -moment["score"])


@dashcam_app.command("list", epilog='Example: co dashcam list /Volumes/DASHCAM --from "2026-12-25 18:00"')
def list_recordings(folder: Path = FOLDER, begin: Optional[str] = FROM, end: Optional[str] = TO):
    """List the recordings with start, length and camera (front, rear), oldest first. The time is the camera's own clock, so check it against something you know. Read-only."""
    emit([{"file": str(one["file"]), "start": one["start"].isoformat(), "seconds": round(one["seconds"], 1),
           "camera": one["camera"], "time_from": one["time_from"], "protected_by_camera": one["marked"],
           **({} if one["seconds"] else {"note": "Cannot be opened, as when the power went off while it was written"})}
          for one in _recordings(folder, begin, end)])


@dashcam_app.command("copy", epilog="Example: co dashcam copy /Volumes/DASHCAM --from 18:20 --to 18:40 --out ./drive")
def copy(folder: Path = FOLDER, begin: Optional[str] = FROM, end: Optional[str] = TO,
         out: Path = typer.Option(..., "--out", "-o", help="The folder to copy into. Made when it is not there")):
    """Copy recordings off the card and compare every copy by checksum. Creates files in --out and replaces none. Do this first: a dashcam overwrites its oldest files as it drives."""
    card, out = folder.expanduser().resolve(), out.expanduser().resolve()
    if card in (out, *out.parents):
        raise ExperimentError(f"--out {out} is on the card, which is only read. Next: give a folder on this computer")
    checksums = {}
    for path in (one["file"] for one in _recordings(card, begin, end)):
        out.mkdir(parents=True, exist_ok=True)
        target = out / path.name
        if not target.exists():
            shutil.copy2(path, target)
        with open(path, "rb") as card_file, open(target, "rb") as copied:
            checksums[path.name], arrived = (hashlib.file_digest(one, "sha256").hexdigest() for one in (card_file, copied))
        if arrived != checksums[path.name]:
            raise ExperimentError(f"{target} is not the same as {path}. Another had its name? Next: give a new --out folder")
    emit({"copied_to": str(out), "sha256": checksums, "next": f"co dashcam find {out}"})


@dashcam_app.command("find", epilog="Example: co dashcam find ./drive  |  co dashcam find ./drive --from 18:20 --to 18:40")
def find(folder: Path = FOLDER, begin: Optional[str] = FROM, end: Optional[str] = TO,
         limit: int = typer.Option(5, "--limit", "-n", min=1, max=50, help="How many moments")):
    """Rank the moments when something happened: hard braking, or a sudden loud sound, higher when the camera protected the file. Read-only.

    It cannot say what happened: open each with co dashcam look. A car that cut in without braking or a horn is not in the
    list; look through the minutes around it with look --step 10.
    """
    whole = [one for one in _recordings(folder, begin, end) if one["seconds"]]
    exiftool, speeds = shutil.which("exiftool"), {}  # {camera: its speeds, from file to file}
    for one in whole:
        speeds.setdefault(one["camera"], []).extend(_speeds(one) if exiftool else [])
    moments = _moments([event for camera in speeds.values() for event in _brakings(camera)]
                       + [event for one in whole for event in _bangs(one)])
    emit({"moments": moments[:limit], "more": max(0, len(moments) - limit), "recordings": len(whole),
          "with_speed": len({str(one["file"]) for camera in speeds.values() for one, _, _ in camera}),
          "protected_by_camera": [str(one["file"]) for one in whole if one["marked"]],
          "note": "Braking is found only in recordings with speed." if exiftool else "No exiftool, so braking was not looked for"})


def _clock(second: float) -> str:
    return f"{int(second) // 60:02d}:{int(second) % 60:02d}"


def _moment(file: Path, at: str, out: Optional[Path], kind: str, suffix: str = None) -> tuple:
    """(the recording, the second in it, the new file to write), all checked."""
    file, found = file.expanduser().absolute(), re.fullmatch(r"(?:(\d+):)?(\d+(?:\.\d+)?)", at)
    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: co dashcam list {file.parent}")
    one, second = _recording(file), int(found[1] or 0) * 60 + float(found[2]) if found else -1
    if not 0 <= second <= one["seconds"]:
        raise ExperimentError(f"--at {at} is no moment of {file.name}, which runs from 00:00 to {_clock(one['seconds'])}. "
                              f"Next: co dashcam find {file.parent}")
    out = (out or Path(f"{kind}-{file.stem}-{int(second)}s{suffix or file.suffix.lower()}")).expanduser().absolute()
    if out.exists() or not out.parent.is_dir():
        raise ExperimentError(f"{out} must be a new file in a folder that is there. Next: give another --out")
    return one, second, out


@dashcam_app.command("look", epilog="Example: co dashcam look ./drive/0042.mp4 --at 03:12  |  co dashcam look ./drive/0042.mp4 --at 00:30 --step 10")
def look(file: Path = FILE, at: str = AT,
         step: float = typer.Option(1.5, "--step", min=0.1, max=60, help="Seconds between the six pictures"),
         out: Optional[Path] = typer.Option(None, "--out", "-o", help="New .jpg file; by default in this folder")):
    """Put six pictures around a moment on one sheet, in reading order. Creates one .jpg file. It can show faces and number plates, so delete it when it has been looked at."""
    one, second, out = _moment(file, at, out, "look", ".jpg")
    first = max(0, min(second - 2 * step, one["seconds"] - 5 * step - 0.2))
    _run("ffmpeg", "-v", "error", "-ss", first, "-i", one["file"], "-vf",
         f"select='isnan(prev_t)+gt(floor((t+0.001)/{step}),floor((prev_t+0.001)/{step}))',scale=640:-2,tile=3x2", "-frames:v", 1, "-q:v", 4, out)
    typer.echo(f"Pictures at {', '.join(_clock(first + number * step) for number in range(6))}", err=True)
    # These exact words, alone, are how co ai knows to look at the picture, as it does for co browser.
    print(f"Screenshot saved to: {out}")


@dashcam_app.command("clip", epilog="Example: co dashcam clip ./drive/0042.mp4 --at 03:12 --before 10 --after 20")
def clip(file: Path = FILE, at: str = AT,
         before: int = typer.Option(10, "--before", min=0, max=600, help="Seconds before the moment"),
         after: int = typer.Option(20, "--after", min=1, max=600, help="Seconds after the moment"),
         out: Optional[Path] = typer.Option(None, "--out", "-o", help="New video file; by default in this folder")):
    """Cut out a moment, going on into the camera's next file when it needs to. Creates one video file and leaves the originals as they are: keep those for an insurer or the police."""
    one, second, out = _moment(file, at, out, "clip")
    begin, end = one["start"] + timedelta(seconds=second - before), one["start"] + timedelta(seconds=second + after)
    pieces = [other for other in _recordings(one["file"].parent) if other["start"] < end and other["end"] > begin
              and (other["camera"], other["time_from"]) == (one["camera"], one["time_from"])]
    cuts = "ffconcat version 1.0\n"
    for piece in pieces:
        name = str(piece["file"]).replace("'", "'\\''")
        cuts += (f"file 'file:{name}'\ninpoint {max(0, (begin - piece['start']).total_seconds())}\n"
                 f"outpoint {min(piece['seconds'], (end - piece['start']).total_seconds())}\n")
    _run("ffmpeg", "-v", "error", "-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", 0, "-i", "pipe:0", "-map",
         "0:v:0", "-map", "0:a:0?", "-c", "copy", out, given=cuts)
    emit({"saved": str(out), "seconds": round(_recording(out)["seconds"], 1), "from": [str(piece["file"]) for piece in pieces],
          "note": "Faces and number plates are not blurred, so check with co dashcam look before sharing it."})

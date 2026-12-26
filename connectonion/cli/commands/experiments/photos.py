"""Apple Photos (#4215): find pictures in the Photos library and copy them out, through the user's own osxphotos."""

import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group

photos_app = group(
    "photos",
    "Apple Photos: find pictures in the library on this Mac, and copy them to a folder.",
    "uv tool install --python 3.12 osxphotos (MIT licence, not made by Apple), then allow the app that runs co in System "
    "Settings > Privacy & Security > Full Disk Access. People, places and albums are private: only show prints them, and "
    "hidden pictures are never found",
    "search --from 2026-07-01 --to 2026-07-31 --label beach --best",
    writes="The library is read-only here; export writes copies to a folder.",
)

ROW = Path(__file__).with_name("photos_row.py")
ID = re.compile(r"[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
IN_SEARCH = ("id", "date", "name", "kind", "favorite", "quality")
DISK = ("Most likely macOS does not let this app read the Photos library, and only a person can allow it: System Settings > "
        "Privacy & Security > Full Disk Access, turn on the app that runs co, such as Terminal, then quit and reopen it")
LIBRARY = typer.Option(None, "--library", readable=False, help="A .photoslibrary folder; by default the one Photos opened last")


def _osxphotos(command: str, library: Optional[Path], *args: str) -> str:
    program = shutil.which("osxphotos")
    if not program:
        raise ExperimentError("The library is read with osxphotos, which is not installed. "
                              "Next: uv tool install --python 3.12 osxphotos")
    if library:
        library = library.expanduser().absolute()
        if not library.is_dir():
            raise ExperimentError(f"--library {library}: no such folder. Next: leave --library out for the usual one")
        args = ("--library", str(library), *args)
    with tempfile.TemporaryDirectory() as folder:  # it leaves a crash log, with names in it, in the folder it runs in
        shutil.copy(ROW, folder)  # and cannot take a path with a space
        try:
            done = subprocess.run([program, command, *args], cwd=folder, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=1800)
        except subprocess.TimeoutExpired:
            raise ExperimentError("osxphotos did not finish in 30 minutes. Next: try --library with a smaller library") from None
    if done.returncode:
        said = f"{done.stderr} {done.stdout}".split("Crash log")[0].split("encountered an error:")[-1]
        reason = " ".join(said.split()).rstrip(".")[-400:]
        blocked = any(word in reason for word in ("not permitted", "Permission denied", "not readable", "Error copying"))
        raise ExperimentError(f"osxphotos could not read the library: {reason}.{f' {DISK}.' if blocked else ''} "
                              "Next: co photos albums")
    if "Located the following Photos library databases" in done.stderr:  # its help page, with exit code 0
        raise ExperimentError(f"osxphotos found no Photos library. If this Mac has one: {DISK}. "
                              "Next: co photos albums --library <folder>.photoslibrary")
    return done.stdout


def _query(library: Optional[Path], *args: str) -> list:
    row = f"{{function:{ROW.name}::row}}"
    printed = _osxphotos("query", library, "--mute", "--quiet", "--not-hidden", "--print", row, *args)
    return [json.loads(line) for line in printed.splitlines() if line.startswith("{")]


def _by_id(ids: list, library: Optional[Path]) -> list:
    for one in ids:
        if not ID.fullmatch(one):
            raise ExperimentError(f"{one} is not a photo ID. Next: co photos search")
    found = _query(library, *(word for one in ids for word in ("--uuid", one.upper())))
    missing = {one.upper() for one in ids} - {photo["id"] for photo in found}
    if missing:
        raise ExperimentError(f"Not in the library, or hidden: {', '.join(sorted(missing))}. Next: co photos search")
    return found


@photos_app.command("albums", epilog="Example: co photos albums")
def albums(library: Optional[Path] = LIBRARY):
    """List the albums and how many pictures each holds. An album in a folder shows as Folder/Album. Read-only."""
    found = json.loads(_osxphotos("albums", library, "--json"))
    emit({kind: [{"name": name, "photos": count} for name, count in found[kind].items()] for kind in found})


@photos_app.command("search", epilog="Example: co photos search --from 2026-07-01 --to 2026-07-31 --label beach --best -n 10")
def search(
    start: Optional[datetime] = typer.Option(None, "--from", formats=["%Y-%m-%d"], help="First day, such as 2026-07-01"),
    end: Optional[datetime] = typer.Option(None, "--to", formats=["%Y-%m-%d"], help="Last day; that whole day counts"),
    person: Optional[str] = typer.Option(None, help="A person's full name, as named in Photos"),
    album: Optional[str] = typer.Option(None, help="An album, as co photos albums shows it"),
    place: Optional[str] = typer.Option(None, help="A word from the place's name, such as Bondi"),
    label: Optional[str] = typer.Option(None, help="What Apple saw in it, a whole label such as Beach or Dog"),
    best: bool = typer.Option(False, "--best", help="Highest quality score first, by Apple's own judgement; otherwise newest"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=1000, help="How many pictures"),
    library: Optional[Path] = LIBRARY,
):
    """Find pictures and videos that match all options, without naming people or places. A large library takes minutes. Read-only."""
    # osxphotos leaves out the --to-date itself; a person who says "to 31 July" means that day too
    words = {"--from-date": start and start.date().isoformat(),
             "--to-date": end and (end.date() + timedelta(days=1)).isoformat(),
             "--person": person, "--album": album, "--place": place, "--label": label}
    found = _query(library, "--newest-first", "--ignore-case", *(part for name, value in words.items() if value
                                                                 for part in (name, value)))
    if best:
        found.sort(key=lambda photo: -(photo["quality"] or 0))
    photos = [{**{name: photo[name] for name in IN_SEARCH}, "on_this_mac": _file(photo, False) is not None}
              for photo in found[:limit]]
    emit({"photos": photos, "more": max(0, len(found) - limit),
          **({} if found else {"note": "Nothing matches. People, albums and labels have to be complete names, and labels "
                                       "are in the Mac's language."})})


@photos_app.command("show", epilog="Example: co photos show 1EB2B765-0765-43BA-A90C-0D0580E6172C")
def show(photo_id: str = typer.Argument(..., help="ID from co photos search"), library: Optional[Path] = LIBRARY):
    """Everything about one picture: date, place, people, albums and what Apple saw in it. Read-only."""
    [photo] = _by_id([photo_id], library)
    emit({name: value for name, value in photo.items() if not name.startswith("path")}
         | {"edited": photo["path_edited"] is not None, "on_this_mac": _file(photo, False) is not None})


def _file(photo: dict, original: bool) -> Optional[str]:
    return photo["path"] if original else photo["path_edited"] or photo["path"]


@photos_app.command("export", epilog="Example: co photos export 1EB2B765-0765-43BA-A90C-0D0580E6172C --out trip")
def export(
    photo_ids: list[str] = typer.Argument(..., help="IDs from co photos search, one or several"),
    out: Path = typer.Option(..., "--out", "-o", help="Folder for the copies; made if it is not there"),
    original: bool = typer.Option(False, "--original", help="The picture as taken, without the edits made in Photos"),
    library: Optional[Path] = LIBRARY,
):
    """Writes copies of pictures to a folder, edited as they look in Photos. The library stays as it is, and no file is replaced."""
    found = _by_id(photo_ids, library)
    out = out.expanduser().absolute()
    saved = [{"id": photo["id"], "saved": _copy(photo, Path(_file(photo, original)), out)}
             for photo in found if _file(photo, original)]
    away = [photo["name"] for photo in found if not _file(photo, original)]
    advice = ("The full picture is not on this Mac, most likely only in iCloud: {}. A person can fetch one: open it in "
              "Photos, then File > Export. Or all: Photos > Settings > iCloud > Download Originals to this Mac").format(", ".join(away))
    if not saved:
        raise ExperimentError(f"Nothing was copied. {advice}. Next: co photos search")
    emit({"exported": saved, **({"not_exported": away, "note": advice} if away else {})})


def _copy(photo: dict, source: Path, out: Path) -> str:
    """Two cameras can both have an IMG_0001, so the second one gets a piece of its ID in the name."""
    stem = Path(photo["name"]).stem
    names = (stem + source.suffix, f"{stem}-{photo['id'][:8]}{source.suffix}")
    target = next((out / name for name in names if not (out / name).exists()), None)
    if target is None:
        raise ExperimentError(f"{out / names[1]} is already there, and no file is replaced. Next: give another --out")
    try:
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    except OSError as error:
        target.unlink(missing_ok=True)  # never leave half a picture
        raise ExperimentError(f"Could not copy {photo['name']} to {out}: {error.strerror}. Next: give another --out") from None
    return str(target)

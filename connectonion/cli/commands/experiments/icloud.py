"""iCloud Drive as the folder macOS keeps of it (#4104). No login and no network call of our own."""

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import typer

from .api import ExperimentError, emit, group

icloud_app = group(
    "icloud",
    "iCloud Drive on this Mac: list, search and copy out files.",
    "macOS only: turn on iCloud Drive in System Settings; no login here",
    "list",
)
SF_DATALESS = 0x40000000   # macOS: the name is here, the contents are still in iCloud


def drive() -> Path:
    folder = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs"
    if not folder.is_dir():
        raise ExperimentError("No iCloud Drive folder on this computer. It needs a Mac with iCloud Drive turned on.")
    return folder


def inside(path: str) -> Path:
    """The item at this path, refusing anything that leads out of iCloud Drive."""
    root = drive().resolve()
    item = (root / path).resolve()
    if not item.is_relative_to(root):
        raise ExperimentError(f"{path} is outside iCloud Drive.")
    if not item.exists():
        raise ExperimentError(f"{path} is not in iCloud Drive. Next: co icloud search {item.name}")
    return item


def describe(item: Path) -> dict:
    info = item.lstat()
    row = {"path": str(item.relative_to(drive().resolve())), "folder": item.is_dir(),
           "modified": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(timespec="seconds")}
    if not item.is_dir():
        row |= {"size": info.st_size, "downloaded": not getattr(info, "st_flags", 0) & SF_DATALESS}
    return row


@icloud_app.command("list", epilog="Example: co icloud list Documents")
def icloud_list(path: str = typer.Argument("", help="Folder inside iCloud Drive; the top one when left out")):
    """Read one folder. downloaded is false for a file whose contents are only in iCloud. Read-only."""
    folder = inside(path)
    if not folder.is_dir():
        raise ExperimentError(f"{path} is a file. Next: co icloud get {path} --out .")
    emit([describe(item) for item in sorted(folder.iterdir()) if not item.name.startswith(".")])


@icloud_app.command("search", epilog='Example: co icloud search "budget" -n 20')
def icloud_search(
    text: str = typer.Argument(..., help="Part of a file or folder name; contents are not searched"),
    limit: int = typer.Option(50, "--limit", "-n", min=1, max=1000, help="Stop after this many"),
):
    """Read the files and folders whose name contains the text. Read-only."""
    found = []
    for folder, names, files in os.walk(drive().resolve()):
        names[:] = sorted(name for name in names if not name.startswith("."))
        for name in names + sorted(files):
            if text.casefold() in name.casefold() and not name.startswith("."):
                found.append(describe(Path(folder) / name))
                if len(found) == limit:
                    return emit(found)
    emit(found)


@icloud_app.command("get", epilog="Example: co icloud get Documents/plan.pdf --out ~/Downloads")
def icloud_get(
    path: str = typer.Argument(..., help="File path from co icloud list or search"),
    out: Path = typer.Option(..., "--out", help="Folder to copy it into; an existing file is never replaced"),
):
    """Writes a copy of one file to --out. macOS downloads it from iCloud first when needed."""
    source, target = inside(path), out.expanduser() / Path(path).name
    if source.is_dir():
        raise ExperimentError(f"{path} is a folder. Next: co icloud list {path}")
    if target.exists():
        raise ExperimentError(f"{target} already exists. Choose another --out folder.")
    shutil.copy2(source, target)
    emit({"saved": str(target), "size": target.stat().st_size})

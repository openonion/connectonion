"""co box (#4307): find, list, download and upload files in Box, through Box's own program."""

import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import typer

from .api import ExperimentError, emit, group, mutation
from .native import Official

BOX = Official("box", "box login --default-box-app", package="@box/cli",
               installer="npm install -g @box/cli (it needs Node.js 22 or newer)")
STEPS = {
    "configured the Box CLI": BOX.sign_in,
    r"\[404 ": 'check the ID or path: co box find "a word from its name"',
    r"\[403 ": "ask the owner for access in Box, or a Box administrator if the reason names an app or a policy",
}
FIELDS = "--fields=type,name,size,modified_at,modified_by,shared_link,owned_by"

box_app = group(
    "box", "find, list, download and upload files in Box.",
    "npm install -g @box/cli, then box login --default-box-app", 'find "supplier contract"',
    writes="find and list are read-only, get writes one new local file, and put uploads nothing without --yes. "
           "Everything else, such as sharing or deleting: box --help.")


def _box(*words: str, **more):
    try:
        return BOX.ask(*words, **more)
    except ExperimentError as error:
        step = next((step for sign, step in STEPS.items() if re.search(sign, str(error))), None)
        if not step:
            raise
        raise ExperimentError(f"{str(error).rpartition(' Next: ')[0]} Next: {step}")


def _row(one: dict) -> dict:
    return {"id": one["id"], "type": one["type"], "name": one["name"], "size": one.get("size"),
            "changed": one.get("modified_at"), "by": (one.get("modified_by") or {}).get("name")}


def _open(path: str) -> tuple[list, list]:
    """Walk down a path. Returns the folders on it, the last one at the end, and what the last one holds."""
    if not path.startswith("/"):
        raise ExperimentError(f"{path} is not a Box path. Next: start it with /, such as /Finance/2026, or / for the top")
    way, items = [], _box("folders:items", "0", "--json", FIELDS)
    for name in path.strip("/").split("/") if path.strip("/") else []:
        above = "/" + "/".join(one["name"] for one in way)
        found = next((one for one in items if one["type"] == "folder" and one["name"].lower() == name.lower()), None)
        if not found:
            raise ExperimentError(f'There is no folder "{name}" in {above}. Next: co box list "{above}"')
        way.append(found)
        items = _box("folders:items", found["id"], "--json", FIELDS)
    return way, items


@box_app.command("find", epilog='Example: co box find "supplier contract"')
def find(
    words: str = typer.Argument(..., help="Words from the name or the text of a file"),
    limit: int = typer.Option(20, min=1, max=100, help="Most results to print"),
):
    """Search files and folders by name and content, the best match first. Read-only."""
    if words.startswith("-"):
        raise ExperimentError("Start with a word. Next: co box find --help")
    found = _box("search", words, "--json", f"--limit={limit + 1}", "--fields=type,name,size,modified_at,modified_by,path_collection")
    emit({"found": [{**_row(one), "folder": "/" + "/".join(
        folder["name"] for folder in (one.get("path_collection") or {}).get("entries", [])[1:])} for one in found[:limit]],
        "there_are_more": len(found) > limit})


@box_app.command("list", epilog="Example: co box list /Finance/2026")
def list_folder(
    path: str = typer.Argument("/", help="Folder, such as /Finance/2026; otherwise the top one"),
    limit: int = typer.Option(100, min=1, max=1000, help="Most items to print"),
):
    """List what a folder holds, with IDs, sizes and the last change. Read-only."""
    items = _open(path)[1]
    emit({"folder": path, "items": [_row(one) for one in items[:limit]], "in_all": len(items)})


@box_app.command("get", epilog="Example: co box get 123456789 --output reports")
def get(
    file_id: str = typer.Argument(..., help="File ID, as co box find and co box list print it"),
    output: Path = typer.Option(Path("."), help="Folder for the file; it is made when missing"),
):
    """Download one file. Writes one new local file and never replaces one; Box is unchanged."""
    if not re.fullmatch(r"\d+", file_id):
        raise ExperimentError(f'{file_id} is not a file ID. Next: co box find "a word from its name"')
    about = _box("files:get", file_id, "--json", "--fields=name,size,sha1")
    folder = output.expanduser()
    target = folder / Path(about["name"]).name
    if target.exists():
        raise ExperimentError(f"{target} is already there. Next: give another folder with --output")
    folder.mkdir(parents=True, exist_ok=True)
    # box leaves half a file behind, and waits for ever, when the connection breaks. So it goes to a side folder first.
    with TemporaryDirectory(dir=folder, prefix=".co-box-") as side:
        _box("files:download", file_id, f"--destination={side}", "--no-overwrite", lines=True, seconds=120 + about["size"] // 200_000)
        arrived = next(Path(side).iterdir(), None)
        if not arrived or _sha1(arrived) != about["sha1"]:
            raise ExperimentError("The file did not arrive whole, so nothing was kept. Next: run the same command again")
        arrived.rename(target)
    emit({"file": str(target), "size": about["size"]})


def _sha1(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha1").hexdigest()


def _who_can_see(way: list) -> list:
    """Access in Box flows down, so each folder on the way counts, with its people and its link."""
    links = {"open": "anyone with the link", "company": "everyone in the company who has the link"}
    who = []
    for folder in way:
        if folder.get("owned_by"):
            who.append({"who": folder["owned_by"].get("login"), "role": "owner", "through": folder["name"]})
        try:
            people = _box("folders:collaborations", folder["id"], "--json")
        except ExperimentError as error:
            if "[403 " not in str(error):
                raise
            who.append({"who": "unknown, Box does not show you this list", "through": folder["name"]})
            continue
        for one in people:
            person = one.get("accessible_by") or {}
            who.append({"who": person.get("login") or person.get("name") or one.get("invite_email"),
                        "role": one["role"], "through": folder["name"]})
        access = (folder.get("shared_link") or {}).get("effective_access")
        if access in links:
            who.append({"who": links[access], "through": folder["name"]})
    return who


@box_app.command("put", epilog="Example: co box put report.pdf --to /Finance/2026 --yes")
def put(
    file: Path = typer.Argument(..., help="Local file to upload"),
    to: str = typer.Option(..., help="Box folder, such as /Finance/2026"),
    replace: bool = typer.Option(False, "--replace", help="When a file of that name is there, add this as its new version"),
    yes: bool = typer.Option(False, "--yes", help="Upload it; otherwise only show what would happen"),
):
    """Upload a file into a folder. Uploads it with --yes; without it shows who can see that folder and what is replaced."""
    file = file.expanduser().absolute()
    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: check the path")
    way, items = _open(to)
    old = next((one for one in items if one["name"].lower() == file.name.lower()), None)
    if old and not replace:
        raise ExperimentError(f"{file.name} is already in {to} (ID {old['id']}, changed {old.get('modified_at')}). "
                              "Next: add --replace to make this its new version, or rename your file")
    body = {"file": str(file), "size": file.stat().st_size, "replaces": _row(old) if old else None}
    if not yes:
        body["who_can_see_it"] = _who_can_see(way) or "only you: this is the top of your own Box"
    if mutation(yes, "put", body, {"folder": to, "id": way[-1]["id"] if way else "0"},
                "People who can see the folder can open the file at once, and Box may mail them. After a replace the old version "
                "is in the file's version history, as far as the Box plan keeps one."):
        made = _box("files:upload", str(file), f"--parent-id={way[-1]['id'] if way else 0}", "--json",
                    *(["--overwrite"] if old else []), seconds=120 + body["size"] // 200_000)
        emit({"uploaded": _row(made), "folder": to, "new_version": bool(old)})

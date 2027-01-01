"""co baidupan (#4308): files in Baidu Netdisk, through Baidu's own program bdpan.

Baidu tells agents to attach the user's exact words, a session ID and their own name to every call, for "service
quality". bdpan works without them, so they are left out here.
"""

import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import typer

from .api import ExperimentError, emit, group, mutation
from .native import Official

SCRIPTS = "bash bdpan-storage/skills/baidu-drive/scripts/"
BDPAN = Official("bdpan", SCRIPTS + "login.sh", installer="git clone https://github.com/baidu-netdisk/bdpan-storage && "
                 + SCRIPTS + "install.sh (macOS, Linux, or WSL on Windows)")
ROOT, SHOWN = "/apps/bdpan", "我的应用数据/bdpan"  # one folder: the name the program takes, and the one the app shows
SIGN_IN = {"confirmation_required", "authorization_required"}
SIGNED_OUT = re.compile(r"未登录|未授权|未完成授权|认证|\btoken\b|not logged in", re.IGNORECASE)

baidupan_app = group(
    "baidupan", "files in one folder of Baidu Netdisk (百度网盘).",
    "Baidu's own program bdpan 3.9.0 or later, see docs/cli/china-drives.md", 'find "合同"',
    writes=f"It sees only {SHOWN}: move other files there first, in Baidu's app. "
           "list and find are read-only, get writes one new local file, and put uploads nothing without --yes. "
           "The user's words are never sent along. For moving, sharing and deleting: bdpan --help.")


def _bdpan(*words: str, seconds: int = 120):
    """bdpan can exit with 0 and still say code 1, or answer with a sign-in state in place of files."""
    try:
        answer = BDPAN.ask(*words, "--json", "--no-check-update", "--auth-flow", "cli", also=1, seconds=seconds)
    except json.JSONDecodeError:
        raise ExperimentError("bdpan did not answer in JSON. Next: bdpan version, it has to be 3.9.0 or later")
    except ExperimentError as error:
        if not SIGNED_OUT.search(str(error)):
            raise
        raise ExperimentError(f"{str(error).rpartition(' Next: ')[0]} Next: {BDPAN.sign_in}")
    if not isinstance(answer, dict):
        return answer
    data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
    said = str(answer.get("error") or data.get("message") or "no reason given").rstrip(".。")
    if data.get("status") in SIGN_IN or (answer.get("code") and SIGNED_OUT.search(said)):
        raise ExperimentError(f"Baidu Netdisk is not signed in here. Next: {BDPAN.sign_in}")
    if answer.get("code"):
        raise ExperimentError(f"bdpan answered: {said}. It reaches only {SHOWN}. "
                              "Next: co baidupan list, or bdpan whoami when that fails too")
    return answer


def _inside(path: str) -> str:
    """The path as bdpan takes it. A place outside the one folder is named as such: bdpan would say 'not found'."""
    parts = [part for part in path.split("/") if part not in ("", ".")]
    named = parts[:2] in (["apps", "bdpan"], SHOWN.split("/"))
    if ".." in parts or (path.startswith("/") and parts and not named):
        raise ExperimentError(f"Baidu's program sees only the folder {SHOWN}, and {path} is outside it. "
                              "Next: move the file there in the Baidu Netdisk app, then co baidupan list")
    return "/".join([ROOT, *(parts[2:] if named else parts)])


def _shown(path: str) -> str:
    return path.replace(ROOT, SHOWN, 1)


def _rows(items) -> list:
    if not isinstance(items, list) or not all(isinstance(one, dict) and one.get("path") for one in items):
        raise ExperimentError("bdpan answered in an unknown shape. Next: bdpan version, it has to be 3.9.0 or later")
    return [{"path": _shown(one["path"]), "type": "folder" if one.get("isdir") else "file", "size": one.get("size"),
             "changed": one.get("server_mtime")} for one in items]


def _named(name: str, folder: str):
    """The one item of that name in a folder, or None."""
    return next((row for row in _rows(_bdpan("ls", folder)) if row["path"].endswith("/" + name)), None)


def search_words(words: str) -> str:
    if not words.strip() or words.startswith("-"):
        raise ExperimentError("Start with a word, such as a part of the file's name. Next: the same command with that word")
    return words


def local_file(file: Path) -> Path:
    file = file.expanduser().absolute()
    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: check the path; a folder goes up one file at a time")
    return file


def free_place(output: Path, name: str) -> Path:
    target = output.expanduser() / name
    if target.exists():
        raise ExperimentError(f"{target} is already there. Next: give another folder with --output")
    return target


def keep(fetch, output: Path) -> dict:
    """fetch(folder) downloads into a side folder and returns the file and its size. Only a whole file is kept."""
    output.expanduser().mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.expanduser(), prefix=".co-") as side:
        arrived, size = fetch(Path(side))
        if not arrived.is_file() or arrived.stat().st_size != size:
            raise ExperimentError("The file did not arrive whole, so nothing was kept. Next: run the same command again")
        target = free_place(output, arrived.name)
        shutil.move(arrived, target)
    return {"file": str(target), "size": size}


@baidupan_app.command("list", epilog="Example: co baidupan list 合同")
def list_folder(
    folder: str = typer.Argument("", help=f"Folder inside {SHOWN}; otherwise all of it"),
    limit: int = typer.Option(100, min=1, max=1000, help="Most items to print"),
):
    """List one folder, with sizes and the last change. The rest of the Netdisk is out of reach. Read-only."""
    rows = _rows(_bdpan("ls", _inside(folder)))
    emit({"folder": _shown(_inside(folder)), "items": rows[:limit], "in_all": len(rows)})


@baidupan_app.command("find", epilog='Example: co baidupan find "合同"')
def find(
    words: str = typer.Argument(..., help="Words from the name of a file or folder"),
    limit: int = typer.Option(20, min=1, max=50, help="Most results to print"),
):
    """Find files and folders by name, inside that one folder. Read-only."""
    answer = _bdpan("search", search_words(words), "--page-size", str(limit))
    if not isinstance(answer, dict):
        _rows(None)
    emit({"found": _rows(answer.get("items") or []), "in_all": answer.get("total"), "searched": SHOWN})


@baidupan_app.command("get", epilog="Example: co baidupan get 合同/2026.pdf --output reports")
def get(
    path: str = typer.Argument(..., help="File, as co baidupan list and find print it"),
    output: Path = typer.Option(Path("."), help="Folder for the file; it is made when missing"),
):
    """Download one file. Writes one new local file and never replaces one; the Netdisk is unchanged."""
    above, _, name = _inside(path).rpartition("/")
    one = _named(name, above) if above != "/apps" else {"type": "folder", "path": SHOWN}
    if not one:
        raise ExperimentError(f'There is no "{name}" in {_shown(above)}. A file elsewhere in the Netdisk has to be moved to '
                              f'{SHOWN} first, in Baidu\'s app. Next: co baidupan find "{name}"')
    if one["type"] == "folder":
        raise ExperimentError(f'{one["path"]} is a folder. Next: co baidupan list "{one["path"]}", then get one file')
    free_place(output, name)

    def fetch(side: Path) -> tuple:
        _bdpan("download", _inside(path), str(side / name), seconds=120 + (one["size"] or 0) // 200_000)
        return side / name, one["size"]

    emit(keep(fetch, output))


@baidupan_app.command("put", epilog="Example: co baidupan put report.pdf --to 合同 --yes")
def put(
    file: Path = typer.Argument(..., help="Local file to upload"),
    to: str = typer.Option("", help=f"Folder inside {SHOWN}; otherwise the top of it"),
    yes: bool = typer.Option(False, "--yes", help="Upload it; otherwise only show what would happen"),
):
    """Upload one file. Uploads it with --yes. A file of the same name stays, and the new one gets another name."""
    file, folder = local_file(file), _inside(to)
    body = {"file": str(file), "size": file.stat().st_size}
    if not yes:
        body["same_name_there"] = _named(file.name, folder)
    if mutation(yes, "put", body, {"folder": _shown(folder)},
                "The file goes to Baidu's servers. When another file has the name, Baidu saves this one under a new name. "
                "To remove it later: bdpan rm, or Baidu's app."):
        answer = _bdpan("upload", str(file), f"{folder}/{file.name}", seconds=120 + body["size"] // 200_000)
        emit({"uploaded": answer["data"].get("saved_path") or _shown(f"{folder}/{file.name}"),
              "action": answer["data"].get("action"), "size": body["size"]})

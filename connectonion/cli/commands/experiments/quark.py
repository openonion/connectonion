"""co quark (#4308): files in Quark Drive (夸克网盘), through Quark's own program quark-drive.cjs.

Quark tells agents to attach the user's exact words and a session ID to every call, for "service quality". The program
works without them, so they are left out here.
"""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import typer

from .api import ExperimentError, emit, group, mutation
from .baidupan import SIGNED_OUT, keep, local_file, search_words

GUIDE = "https://github.com/openonion/connectonion/blob/main/docs/cli/china-drives.md"
STRANGE = f"Quark's program answered in an unknown shape. Next: compare its version with the one in {GUIDE}"

quark_app = group(
    "quark", "find, download and upload files in Quark Drive (夸克网盘).",
    "Quark's own program and QUARK_DRIVE_CLI, see docs/cli/china-drives.md", 'find "旅行照片"',
    writes="list and find are read-only, get writes one new local file, and put uploads nothing without --yes. "
           "The user's words are never sent along.")


def _program() -> list[str]:
    from ....environment import load_environment, setting

    load_environment()
    program, node = Path(setting("QUARK_DRIVE_CLI") or "").expanduser(), shutil.which("node")
    if program.name != "quark-drive.cjs" or not program.is_file():
        raise ExperimentError("QUARK_DRIVE_CLI has to be the path of Quark's own quark-drive.cjs. "
                              f"Next: install it as {GUIDE} says, then co env set QUARK_DRIVE_CLI <path>")
    if not node:
        raise ExperimentError("Quark's program needs Node.js. Next: install Node.js 16 or later from https://nodejs.org")
    return [node, str(program)]


def _quark(*words: str, seconds: int = 120, side: str = None) -> dict:
    """Quark's program prints one JSON object a line. Returns the last data of each kind: result, artifact, list.

    side is the folder that a download goes to; Quark reads it from this variable only.
    """
    program = _program()
    place = {"OPENCLAW_RUNTIME_DIR": side} if side else {}
    try:
        ran = subprocess.run([*program, *words], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                             errors="replace", timeout=seconds, env={**os.environ, **place})
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"No answer from Quark's program in {seconds} seconds. Next: co quark list, to see what is there")
    try:
        lines = {line["type"]: line for line in map(json.loads, filter(str.strip, ran.stdout.splitlines()))}
        code, said = lines["result"]["code"], str(lines["result"].get("msg")).rstrip(".。")
    except (ValueError, KeyError, TypeError):
        raise ExperimentError(f"Quark's program did not answer as its guide says (exit code {ran.returncode}). "
                              f"Next: node {program[1]} --help")
    if code != 0:
        step = f"node {program[1]} login" if SIGNED_OUT.search(said) else "co quark list, to see what is there"
        raise ExperimentError(f"Quark answered: {said} ({code}). Next: {step}")
    return {kind: line.get("data") or {} for kind, line in lines.items()}


def _rows(answer: dict) -> list:
    """The whole answer is in a file, one JSON object a line. What the program prints is a preview of five."""
    try:
        lines = Path(answer["file_path"]).read_text(encoding="utf-8").splitlines()
        return [{"id": one["fid"], "type": "folder" if str(one.get("file_type")) == "0" else "file", "name": one["filename"],
                 "size": one.get("size"), "changed": _day(one.get("updated_at"))} for one in map(json.loads, filter(str.strip, lines))]
    except (OSError, ValueError, KeyError, TypeError):
        raise ExperimentError(STRANGE)


def _day(milliseconds):
    return milliseconds and datetime.fromtimestamp(milliseconds / 1000, timezone.utc).isoformat(timespec="seconds")


def _id(value: str) -> str:
    if not value or value.startswith("-") or re.search(r"\s|/", value):
        raise ExperimentError(f'{value} is not an ID. Next: co quark find "a word from its name"')
    return value


@quark_app.command("list", epilog="Example: co quark list 4cdd65bd1a2b3c4d")
def list_folder(
    folder_id: str = typer.Argument("0", help="Folder ID, as list and find print it; otherwise the top folder"),
    limit: int = typer.Option(100, min=1, max=1000, help="Most items to print"),
):
    """List what a folder holds, with IDs, sizes and the last change. Read-only."""
    with TemporaryDirectory(prefix="co-quark-") as side:
        rows = _rows(_quark("browse", f"--parent-fid={_id(folder_id)}", "--all", f"--task-dir={side}")["result"])
    emit({"folder": folder_id, "items": rows[:limit], "in_all": len(rows)})


@quark_app.command("find", epilog='Example: co quark find "旅行照片"')
def find(
    words: str = typer.Argument(..., help="What to look for, 50 characters at most"),
    limit: int = typer.Option(20, min=1, max=1000, help="Most results to print"),
):
    """Find files and folders in the whole drive. Read-only."""
    if len(search_words(words)) > 50:
        raise ExperimentError("Quark takes 50 characters at most. Next: the same command with fewer words")
    answer = _quark("search", f"--keyword={words}")
    rows = _rows(answer["artifact"]) if "artifact" in answer else []
    emit({"found": rows[:limit], "in_all": len(rows)})


@quark_app.command("get", epilog="Example: co quark get e33ed06b1a2b3c4d --output photos")
def get(
    file_id: str = typer.Argument(..., help="File ID, as co quark list and find print it; in quotes, it can hold a |"),
    output: Path = typer.Option(Path("."), help="Folder for the file; it is made when missing"),
):
    """Download one file. Writes one new local file and never replaces one; the drive is unchanged."""

    def fetch(side: Path) -> tuple:
        files = _quark("read-file", f"--fid={file_id}", seconds=3600, side=str(side.absolute()))["result"].get("files")
        if not files or not files[0].get("filePath"):
            raise ExperimentError(STRANGE)
        return Path(files[0]["filePath"]), files[0].get("fileSize")

    _id(file_id)
    emit(keep(fetch, output))


@quark_app.command("put", epilog="Example: co quark put report.pdf --to 4cdd65bd1a2b3c4d --yes")
def put(
    file: Path = typer.Argument(..., help="Local file to upload"),
    to: str = typer.Option(None, help="Folder ID, 0 for the top folder; otherwise Quark's own default folder"),
    yes: bool = typer.Option(False, "--yes", help="Upload it; otherwise only show what would happen"),
):
    """Upload one file. Uploads it with --yes, and prints the folder it went to."""
    file = local_file(file)
    body = {"file": str(file), "size": file.stat().st_size}
    where = [f"--parent-fid={_id(to)}"] if to is not None else []
    if mutation(yes, "put", body, {"folder": to or "Quark's own default folder"},
                "The file goes to Quark's servers, and Quark's program has no delete: remove it in Quark's app. Its guide does "
                "not say what happens to a file of the same name, so look first: co quark list <folder ID>"):
        answer = _quark("upload", str(file), *where, seconds=120 + body["size"] // 200_000)["result"]
        emit({"uploaded": file.name, "id": (answer.get("fids") or [None])[0], "folder": answer.get("fullPath") or None, "size": body["size"]})

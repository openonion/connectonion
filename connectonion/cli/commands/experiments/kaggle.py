"""co kaggle (#4288): find a dataset, download it, enter a result, through Kaggle's own program. Hugging Face needs no
command here: its hf program prints JSON and teaches agents itself (docs/cli/ai-research.md)."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation
from .native import SIGNED_OUT, Official, _reason

NAME = r"[A-Za-z0-9][\w-]*"
PAGES = 25  # of 200 files each

kaggle_app = group(
    "kaggle", "search and download Kaggle datasets, and enter a result in a competition.",
    "pip install kaggle (it needs Python 3.11 or newer), then kaggle auth login", 'datasets "customer reviews"',
    writes="Searching is read-only, get writes files to a folder, and submit sends nothing without --yes. "
           "For models and papers use Hugging Face's own program: hf --help.")


class Kaggle(Official):
    def say(self, *words: str, seconds: Optional[int] = 120) -> str:
        """The text it prints. ask() cannot read that: with --format json, too, plain lines stand beside the JSON."""
        from ....environment import load_environment, setting

        load_environment()
        token = setting("KAGGLE_API_TOKEN")
        command = [*self._start(), *words]
        try:
            ran = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                                 timeout=seconds, env={**os.environ, **({"KAGGLE_API_TOKEN": token} if token else {})})
        except subprocess.TimeoutExpired:
            raise ExperimentError(f"No answer from kaggle in {seconds} seconds. Next: try it again")
        if ran.returncode == 0:
            return ran.stdout
        reason = _reason(ran).split(" First, you will need")[0]
        step = self.sign_in if SIGNED_OUT.search(reason) else "check the name and the connection, or see kaggle --help"
        if "unrecognized arguments" in reason or "invalid choice" in reason:
            step = "this kaggle is too old; with Python 3.11 or newer: pip install --upgrade kaggle"
        raise ExperimentError(f"kaggle answered: {reason} Next: {step}")

    def rows(self, *words: str) -> tuple[list, str]:
        """One page of a list, and the token of the next page. An empty list comes as a sentence, and so do some errors."""
        text = self.say(*words, "--format", "json")
        token = re.match(r"\s*Next Page Token = (\S+)", text)
        text = text[token.end():].strip() if token else text.strip()
        if text.startswith("["):
            return json.loads(text), token[1] if token else ""
        if re.fullmatch(r"No \w+ found\.?", text):
            return [], ""
        raise ExperimentError(f"kaggle answered: {text[:300]} Next: kaggle --help")


KAGGLE = Kaggle("kaggle", "kaggle auth login", installer="pip install kaggle (it needs Python 3.11 or newer)")


@kaggle_app.command("datasets", epilog='Example: co kaggle datasets "customer reviews"')
def datasets(
    words: str = typer.Argument(..., help="What to look for"),
    limit: int = typer.Option(20, min=1, max=200, help="Most datasets to print"),
):
    """Search public datasets, with the size, the page and how often each was downloaded. Read-only."""
    found, more = KAGGLE.rows("datasets", "list", f"--search={words}", f"--page-size={limit}")
    emit({"datasets": [{"dataset": one["ref"], "title": one["title"], "size": _size(one["size"]),
                        "changed": one["lastUpdated"], "downloads": one["downloadCount"], "votes": one["voteCount"],
                        "page": f"https://www.kaggle.com/datasets/{one['ref']}"} for one in found], "there_are_more": bool(more)})


def _size(number: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if number < 1000:
            return f"{number:.3g} {unit}"
        number /= 1000
    return f"{number:.3g} TB"


def _files(dataset: str) -> tuple[list, bool]:
    """All files of a dataset; true when there were too many to go through."""
    files, token = [], ""
    for _ in range(PAGES):
        page, token = KAGGLE.rows("datasets", "files", dataset, "--page-size=200", *([f"--page-token={token}"] if token else []))
        files += page
        if not token:
            break
    return files, bool(token)


@kaggle_app.command("get", epilog="Example: co kaggle get ada/customer-reviews --output data")
def get(
    dataset: str = typer.Argument(..., help="owner/name, as co kaggle datasets prints it"),
    output: Path = typer.Option(..., help="Folder for the files; it is made when missing"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Print the size and the files, and download nothing"),
):
    """Download a dataset and unpack it. Writes its files to a folder, after it checked the size and the free space.

    A file that is already in the folder is never replaced.
    """
    if not re.fullmatch(f"{NAME}/{NAME}(/\\d+)?", dataset):
        raise ExperimentError(f'{dataset} is not a dataset name. Next: co kaggle datasets "words to look for"')
    folder = output.expanduser()
    files, more = _files(dataset)
    size = sum(one["size"] or 0 for one in files)
    answer = {"dataset": dataset, "size": ("more than " if more else "") + _size(size), "files": len(files), "folder": str(folder)}
    if dry_run:
        return emit({**answer, "names": [one["name"] for one in files[:50]]})
    there = next((one["name"] for one in files if (folder / one["name"]).exists()), None)
    if there:
        raise ExperimentError(f"{folder / there} is already there. Next: give another folder with --output")
    near = next(parent for parent in (folder.absolute(), *folder.absolute().parents) if parent.is_dir())
    free = shutil.disk_usage(near).free
    if 2 * size > free:  # the zip and its files are both there for a moment
        raise ExperimentError(f"{dataset} is {answer['size']}, it needs twice that while it unpacks, and {_size(free)} are free. "
                              f"Next: another --output, or one file: kaggle datasets download {dataset} --file NAME")
    said = KAGGLE.say("datasets", "download", dataset, f"--path={folder}", "--unzip", "--quiet", seconds=None)
    emit({**answer, "license": next(iter(re.findall(r"License\(s\): (.+)", said)), None)})


@kaggle_app.command("submit", epilog="Example: co kaggle submit titanic result.csv --yes")
def submit(
    competition: str = typer.Argument(..., help="Last part of the competition's address on kaggle.com"),
    file: Path = typer.Argument(..., help="File with your result"),
    message: Optional[str] = typer.Option(None, help="Note to recognise it by; otherwise the file's name"),
    yes: bool = typer.Option(False, "--yes", help="Send it; otherwise only show what would be sent"),
):
    """Enter a result file in a competition. Sends it with --yes; without it shows the tries that are left today."""
    if not re.fullmatch(NAME, competition):
        raise ExperimentError(f"{competition} is not a competition name. Next: kaggle competitions list --search WORD")
    file = file.expanduser()
    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: check the path")
    left = json.loads(KAGGLE.say("competitions", "submission-limits", competition, "--json"))
    body = {"file": str(file), "size": _size(file.stat().st_size), "message": message or file.name,
            "tries_left_today": left["numAllowedNow"], "tries_used_today": left["numToday"]}
    if mutation(yes, "submit", body, {"competition": competition}, "This uses up one of the team's tries for today and "
                "cannot be taken back. 0 tries left can also mean that you have not joined the competition yet."):
        said = KAGGLE.say("competitions", "submit", competition, f"--file={file}", f"--message={body['message']}", seconds=None)
        emit({"submitted": str(file), "competition": competition, "kaggle_says": said.strip().splitlines(),
              "score": f"kaggle competitions submissions {competition}"})

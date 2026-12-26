"""Apple Shortcuts (#4214): list and run the user's own shortcuts with macOS's shortcuts program."""

import difflib
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import typer

from .api import ExperimentError, emit, group, mutation

shortcuts_app = group(
    "shortcuts",
    "Apple Shortcuts: list the shortcuts saved on this Mac, and run one with files in and a file out.",
    "none on a Mac with macOS 12 or later. Make the shortcuts in Apple's Shortcuts app; the user decides there what "
    "each one may do",
    'run "Resize image" --input photo.png --output small.png',
    writes="Runs a shortcut only with --yes.",
)

DISK = ("macOS can keep Shortcuts from passing files for an app without Full Disk Access, sometimes silently. A person can "
        "allow it: System Settings > Privacy & Security > Full Disk Access, turn on the app that runs co, such as "
        "Terminal, then quit and reopen that app.")


def _shortcuts(*args: str, timeout: float = 30, stdin=subprocess.DEVNULL) -> bytes:
    program = shutil.which("shortcuts")
    if not program:
        raise ExperimentError("Apple's shortcuts program is not on this computer. It comes with macOS 12 and later. "
                              "Next: use a Mac")
    done = subprocess.run([program, *args], stdin=stdin, capture_output=True, timeout=timeout)
    if done.returncode:
        reason = " ".join(done.stderr.decode("utf-8", "replace").split())[:400] or "no reason given"
        advice = f"{DISK} " if "not permitted" in reason else ""
        partly = "Part of its work may be done. " if args[0] == "run" else ""
        raise ExperimentError(f"Shortcuts said: {reason.rstrip('.')}. {partly}{advice}Next: co shortcuts list")
    return done.stdout


def _names(*args: str) -> list:
    try:
        return _shortcuts("list", *args).decode("utf-8", "replace").splitlines()
    except subprocess.TimeoutExpired:
        raise ExperimentError("The Shortcuts app did not answer in 30 seconds. Next: open -a Shortcuts, then try "
                              "again") from None


def _check_files(inputs: list, output: Optional[Path]) -> tuple:
    """The files as full paths. A run may change things, so a wrong path has to stop it before it starts."""
    inputs = [one if one == "-" else str(Path(one).expanduser().absolute()) for one in inputs]
    for one in inputs:
        if one != "-" and not Path(one).exists():
            raise ExperimentError(f"--input {one}: no such file. Next: co shortcuts run --help")
    if output is None:
        return inputs, None
    output = output.expanduser().absolute()
    if output.exists():
        raise ExperimentError(f"{output} is already there, and no file is replaced. Next: give another --output")
    if not output.parent.is_dir():
        raise ExperimentError(f"There is no folder {output.parent}. Next: make it, or give another --output")
    return inputs, output


def _need_shortcut(name: str) -> None:
    names = _names()
    if name in names:
        return
    close = difflib.get_close_matches(name, names, n=3)
    hint = f" Close names: {', '.join(close)}." if close else ""
    raise ExperimentError(f"There is no shortcut called {name}.{hint} Next: co shortcuts list")


@shortcuts_app.command("list", epilog="Example: co shortcuts list")
def list_shortcuts():
    """List the shortcuts saved on this Mac, each with its folder. Read-only."""
    folder_of = {name: folder for folder in _names("--folders") for name in _names("--folder-name", folder)}
    emit({"shortcuts": [{"name": name, "folder": folder_of.get(name)} for name in _names()]})


@shortcuts_app.command("run", epilog='Example: co shortcuts run "Resize image" --input photo.png --output small.png --yes')
def run(
    name: str = typer.Argument(..., help="The shortcut's exact name, from co shortcuts list"),
    inputs: Optional[list[str]] = typer.Option(None, "--input", "-i", help="A file to hand in; repeat it for several, "
                                               "or - to hand in text from stdin"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="New file for the result, with the right ending, "
                                          "such as .png. Without it, a text result is printed"),
    timeout: int = typer.Option(120, "--timeout", min=1, max=3600, help="Seconds to wait for the shortcut"),
    yes: bool = typer.Option(False, "--yes", help="Run it; without this, only show what would run"),
):
    """Runs one shortcut with --yes, and prints its text or saves its result to a new file."""
    inputs, output = _check_files(inputs or [], output)
    _need_shortcut(name)
    plan = {"input": inputs, "output": str(output) if output else None, "timeout_seconds": timeout}
    if not mutation(yes, "run a shortcut", plan, {"shortcut": name}, note=(
            "Nobody can tell from here what a shortcut does: it may send messages, delete files or control the home, and "
            "a run cannot be undone. If its name does not make that clear, ask your user, or show it to them with: "
            "shortcuts view NAME")):
        return
    args = [name, *(["--input-path", *inputs] if inputs else []), *(["--output-path", str(output)] if output else [])]
    try:
        answer = _shortcuts("run", *args, timeout=timeout, stdin=None if "-" in inputs else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ExperimentError(
            f"{name} did not finish in {timeout} seconds. Most likely it shows an alert or a question on the Mac's screen "
            "and waits for a person. Part of its work may be done, and it may go on after this. Next: look at the screen "
            "before you run it again, or give a longer --timeout") from None
    emit(_result(name, output, answer))


def _result(name: str, output: Optional[Path], answer: bytes) -> dict:
    if output:
        if not output.exists():
            raise ExperimentError(
                f"{name} ran, but there is no {output}. A shortcut hands over a file only when its last action gives one, "
                f"such as Stop and Output. Or: {DISK} Next: co shortcuts run --help")
        return {"ran": name, "saved": str(output), "bytes": output.stat().st_size}
    try:
        return {"ran": name, "text": answer.decode("utf-8") or None}
    except UnicodeDecodeError:
        return {"ran": name, "text": None, "note": f"It answered {len(answer)} bytes that are not text, and they were "
                                                   "not kept. It has run; with --output a run saves them to a file."}

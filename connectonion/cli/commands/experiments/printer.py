"""co print (#4234): a printer at home, through the lp, lpstat and cancel that come with macOS and most Linux systems.

Their words follow the language of the computer, and on a Mac LC_ALL does not change that. So only what is the same
in every language is read: names, numbers, IPP keywords and the order of the lines.
"""

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import List, Optional

import typer

from ...typer_groups import _OneSuggestion
from .api import ExperimentError, emit, group, mutation

SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".txt")
STATES = {"3": "idle", "4": "printing", "5": "stopped"}  # IPP's printer-state
WAIT = 10  # seconds: a printer that is switched off showed up in the job's status after 3
STATE_NOTE = ("state is about this computer's queue, not the printer's power: a printer that is switched off is idle, and "
              "printing while a job is being sent to it. The status of the job tells. A stopped one starts again with "
              "cupsenable NAME.")
PAPER = "This uses paper and ink. co print cancel JOB_ID stops what has not come out yet."
ADD = "On a Mac: System Settings > Printers & Scanners. On Linux: your settings app, or lpadmin."


class FileFirst(_OneSuggestion):
    """`co print FILE` and `co scan FILE` are short for their `file` command."""

    def parse_args(self, ctx, args):
        if args and args[0] not in self.commands and args[0] not in ctx.help_option_names:
            args = ["file", *args]
        return super().parse_args(ctx, args)


print_app = group(
    "print",
    "print a PDF, picture or text file on your own printer. co print FILE is short for co print file FILE.",
    "a printer that this Mac or Linux computer already knows, or one on the same network that needs no driver. "
    "There is no account. Windows is not supported yet",
    "boarding-pass.pdf",
    writes="Shows the file, pages, copies and printer, and prints with --yes; cancel runs at once.",
)
print_app.info.cls = FileFirst


def _cups(program: str, *args: str) -> str:
    """Run one of the system's print commands and return what it printed."""
    if not shutil.which(program):
        raise ExperimentError(f"{program} is not on this computer. macOS includes it; Windows is not supported yet. "
                              "Next, on Debian or Ubuntu: sudo apt install cups")
    try:
        done = subprocess.run([program, *args], capture_output=True, encoding="utf-8", errors="replace", timeout=60,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"{program} gave no answer for 60 seconds. If you were printing, look whether the job is "
                              "there before you print again. Next: co print list") from None
    if done.returncode:
        raise ExperimentError(f"{' '.join(done.stderr.split())} Next: co print list")
    return done.stdout


def _attribute(line: str, name: str) -> Optional[str]:
    """One value from lpoptions. It puts quotes around a value with a space and escapes nothing inside, so
    'Mum's printer' cannot be split like a shell line; the next attribute's name is where a value ends."""
    found = re.search(rf"(?:^| ){name}=(.*?)(?= printer-[a-z-]+(?:[= ]|$)|$)", line)
    return re.sub(r"^'(.*)'$", r"\1", found[1]) if found else None


def _printers() -> list:
    """Every printer this computer can print to: the ones added to it, and the ones it sees on the network."""
    names = _cups("lpstat", "-e").split()
    if not names:
        raise ExperimentError(f"This computer has no printer, and sees none on its network. {ADD} Next: co print list")
    said = _cups("lpstat", "-d").strip()  # "system default destination: NAME", in the computer's language
    default = max((name for name in names if re.search(rf"[\s:：]{re.escape(name)}$", said)), key=len, default=None)
    printers = []
    for name in names:
        line = _cups("lpoptions", "-p", name).strip()
        printers.append({
            "printer": name, "description": _attribute(line, "printer-info"),
            "model": _attribute(line, "printer-make-and-model"), "default": name == default,
            "state": STATES.get(_attribute(line, "printer-state"), "seen on the network"),
            "state_reasons": _attribute(line, "printer-state-reasons"),
        })
    return printers


def _jobs() -> list:
    """What waits or prints now. The indented lines under a job are its status (often missing), its IPP reasons, and
    the printer's name; only their labels are translated."""
    jobs = []
    for line in _cups("lpstat", "-l", "-o").splitlines():
        job = re.match(r"(\S+-\d+)\s+(.+?)\s+(\d+)\s{3}(.+)", line)
        if job:
            jobs.append({"job": job[1], "user": job[2], "bytes": int(job[3]), "sent": job[4], "details": []})
        elif line.strip() and jobs:
            jobs[-1]["details"].append(re.split(r"[:：]\s*", line.strip(), maxsplit=1)[-1])
    for job in jobs:
        status, reasons, _ = ["", "", "", *job.pop("details")][-3:]
        job.update(status=status or None, reasons=reasons or None)
    return jobs


def _choose(wanted: Optional[str]) -> dict:
    printers = _printers()
    if wanted:
        found = [one for one in printers if wanted in (one["printer"], one["description"])]
    else:
        found = [one for one in printers if one["default"]] or printers
    if len(found) == 1:
        return found[0]
    problem = f"No printer is called {wanted}" if wanted else "No printer is the default one"
    raise ExperimentError(f"{problem}. Give --printer with one of: {', '.join(one['printer'] for one in printers)}. "
                          "Next: co print list")


def _pages(path: Path, wanted: Optional[str]) -> Optional[int]:
    """How many pages would print, or None for a picture or a text, whose length only the printer's driver knows."""
    if path.suffix.lower() != ".pdf":
        if wanted:
            raise ExperimentError("--pages works on a PDF only. Next: co print --help")
        return None
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        count = len(PdfReader(path).pages)
    except PyPdfError as error:
        raise ExperimentError(f"{path} cannot be read as a PDF ({type(error).__name__}): it is damaged or needs a "
                              "password. Next: open it and save a copy without one") from None
    chosen = set()
    for part in (wanted or f"1-{count}").split(","):
        ends = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        first, last = (int(ends[1]), int(ends[2] or ends[1])) if ends else (0, 0)
        if not 1 <= first <= last <= count:
            raise ExperimentError(f"--pages {wanted} does not fit: the file has {count} pages. Write it like 1-3,5. "
                                  "Next: co print --help")
        chosen.update(range(first, last + 1))
    return len(chosen)


def _follow(job: str, printer: dict, before: list) -> None:
    """lp succeeds for a printer that is switched off too, so look at the queue for a while before answering. before
    holds the jobs that already waited there: after a retry, one of them can be the same file."""
    for _ in range(WAIT):
        time.sleep(1)
        waiting = [one for one in _jobs() if one["job"] == job]
        if not waiting:
            return emit({"job": job, "waiting": False, "note": "The printer took the whole job. This computer cannot "
                         "see whether the paper came out."})
    twice = f" {', '.join(before)} waited there before it: if that is the same file, cancel one of them." if before else ""
    paused = f" {printer['printer']} is paused; cupsenable {printer['printer']} starts it." if printer["state"] == "stopped" else ""
    emit({**waiting[0], "waiting": True, "note": f"Still in this computer's queue after {WAIT} seconds; status says why, "
          f"if anything is wrong.{paused} A printer that is off or asleep prints it when it is back. co print cancel "
          f"{job} stops it.{twice}"})


@print_app.command("file", epilog="Example: co print file boarding-pass.pdf --copies 1 --yes  |  "
                                  "co print file letter.pdf --pages 1-2 --option sides=two-sided-long-edge")
def print_file(
    file: Path = typer.Argument(..., help=f"What to print: {' '.join(SUFFIXES)}"),
    printer: Optional[str] = typer.Option(None, "--printer", "-p", help="Its name from co print list; default: this computer's default printer"),
    copies: int = typer.Option(1, "--copies", "-n", min=1, max=100, help="How many copies"),
    pages: Optional[str] = typer.Option(None, "--pages", help="Only these pages of a PDF, such as 1-3,5"),
    option: List[str] = typer.Option([], "--option", "-o", help="A CUPS option such as media=A4, sides=two-sided-long-edge or print-color-mode=monochrome; repeat for more. The printer ignores one that it does not know"),
    yes: bool = typer.Option(False, "--yes", help="Print it; without this, only show what would print"),
):
    """Print a file. Shows the file, pages, copies and printer; with --yes it is printed. Sends the job to the printer, then says whether it is still waiting."""
    path = file.expanduser().absolute()
    if not path.is_file():
        raise ExperimentError(f"There is no file {path}. Next: co print --help")
    if path.suffix.lower() not in SUFFIXES:
        raise ExperimentError(f"A printer takes {' '.join(SUFFIXES)}, not {path.suffix or 'a file without an ending'}. "
                              "Next: save it as a PDF and print that")
    count, chosen = _pages(path, pages), _choose(printer)
    name, options = chosen["printer"], [word for one in option for word in ("-o", one)]
    queue = name.split("/")[0]  # Office/draft is the printer Office with saved options
    before = [one["job"] for one in _jobs() if one["job"].rpartition("-")[0] == queue]
    target = {key: chosen[key] for key in ("printer", "description", "state")}
    if not mutation(yes, "print", {"file": str(path), "pages": count, "copies": copies, "options": option},
                    {**target, **({"already_waiting": before} if before else {})}, PAPER):
        return
    said = _cups("lp", "-d", name, "-n", str(copies), *(["-P", pages] if pages else []), *options, str(path))
    try:
        _follow(re.search(rf"{re.escape(queue)}-\d+", said)[0], chosen, before)
    except ExperimentError as error:
        raise ExperimentError(f"The job was sent, so do not print it again before you looked: {said.strip()}. Only its "
                              f"status is missing: {error}") from None


@print_app.command("list", epilog="Example: co print list")
def print_list():
    """List the printers this computer can use and the jobs still waiting or printing, with the printer's own words about each job. Read-only."""
    emit({"printers": _printers(), "jobs": _jobs(), "note": STATE_NOTE})


@print_app.command("cancel", epilog="Example: co print cancel Office-12")
def print_cancel(job: str = typer.Argument(..., help="Job ID from co print list, such as Office-12")):
    """Stop one job that is waiting or printing. Runs at once; paper that is already out stays out."""
    waiting = [one["job"] for one in _jobs()]
    if job not in waiting:
        raise ExperimentError(f"No job {job} is waiting: it is finished, or was never here. Waiting now: "
                              f"{', '.join(waiting) or 'nothing'}. Next: co print list")
    _cups("cancel", job)
    emit({"cancelled": job})

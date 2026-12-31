"""OctoPrint (#4200): send a sliced file to a 3D printer, print it, and watch or stop the job."""

import shlex
import time
from pathlib import Path

import httpx
import typer

from .api import ExperimentError, emit, group, key, mutation, own_server, request, segment

octoprint_app = group(
    "octoprint",
    "OctoPrint: send a sliced file to your 3D printer, print it, and watch, pause or cancel the job.",
    "save OCTOPRINT_URL (such as http://octopi.local) with co env set, and OCTOPRINT_API_KEY with co env set "
    "--secret. Create the key under Application Keys in OctoPrint's user settings",
    "status",
    writes="print, cancel and replacing a file preview until --yes; a new upload, pause and resume run at once.",
)
START_WAIT = 15  # seconds for a job to leave "ready" after OctoPrint accepted it


def octoprint(path: str, **kwargs):
    """One OctoPrint request, with the failures a home setup meets explained."""
    address, api_key = own_server("OCTOPRINT_URL"), key("OCTOPRINT_API_KEY")
    try:
        return request(f"{address}/api/{path}", headers={"X-Api-Key": api_key}, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise ExperimentError("OctoPrint is not answering at OCTOPRINT_URL. Check that it is on and that this computer "
                              "is on the same network. Next: co env set OCTOPRINT_URL <address>") from None
    except httpx.TimeoutException:
        raise ExperimentError("OctoPrint did not answer in time, and the request may still have worked. "
                              "Next: co octoprint status") from None
    except ExperimentError as error:
        if error.status in (401, 403):
            raise ExperimentError("OctoPrint refused the key, or its user may not do this. Create one under Application "
                                  "Keys in OctoPrint's user settings. Next: co env set OCTOPRINT_API_KEY <key> --secret",
                                  status=error.status) from None
        wrong_page = path == "job" and error.status == 404 or 300 <= (error.status or 0) < 400
        if not wrong_page:
            raise
    except ValueError:  # a web page instead of JSON
        pass
    raise ExperimentError("OCTOPRINT_URL answered, but not as OctoPrint. Use the address you open it at. "
                          "Next: co env set OCTOPRINT_URL <address>")


def _started(job: dict) -> bool:
    return job["state"].startswith(("Starting", "Printing")) or (job.get("progress") or {}).get("completion") == 100


@octoprint_app.command("status", epilog="Example: co octoprint status")
def octoprint_status():
    """Read the printer's state, the current file, percent done and seconds left. Read-only."""
    job = octoprint("job")
    emit(job)
    if job["state"].startswith(("Offline", "Error")):
        typer.echo("OctoPrint has lost the printer. Turn it on and press Connect on OctoPrint's page. "
                   "Next: co octoprint status", err=True)


@octoprint_app.command("upload", epilog="Example: co octoprint upload bracket.gcode")
def octoprint_upload(
    file: Path = typer.Argument(..., help="Sliced .gcode file on this computer; a 3D model must be sliced first"),
    yes: bool = typer.Option(False, help="Replace a file of the same name on OctoPrint"),
):
    """Send a sliced file from this computer to OctoPrint. Creates it there at once, without printing it. Replaces an existing one only with --yes."""
    if file.suffix.lower() not in (".gcode", ".gco", ".g", ".bgcode"):
        raise ExperimentError(f"{file.name} is not a sliced file. Slice the model to .gcode for your printer first. "
                              "Next: co octoprint upload <file.gcode>")
    if not file.is_file():
        raise ExperimentError(f"{file}: no such file. Next: check the path")
    try:
        with file.open("rb") as handle:
            emit(octoprint("files/local", method="POST", form={} if yes else {"noOverwrite": "true"},
                           files={"file": (file.name, handle)}))
    except ExperimentError as error:
        if error.status == 409 and "already exists" in str(error):
            raise ExperimentError(f"OctoPrint already has {file.name} and kept it. To replace it, "
                                  f"Next: co octoprint upload {shlex.quote(str(file))} --yes", status=409) from None
        raise


@octoprint_app.command("print", epilog="Example: co octoprint print bracket.gcode --yes")
def octoprint_print(
    file: str = typer.Argument(..., help="File name on OctoPrint, as co octoprint upload showed it; folder/name for one in a folder"),
    yes: bool = typer.Option(False, help="Heat the printer and print; otherwise preview"),
):
    """Print a file that is already on OctoPrint. Starts only with --yes, then checks that the job really started; otherwise previews. Heats and moves the printer, so make sure its bed is clear."""
    if not mutation(yes, "Print on the 3D printer", {"command": "select", "print": True}, {"file": file},
                    note="The printer heats up and starts moving, and uses filament. Its bed must be clear. "
                         "co octoprint pause holds it; co octoprint cancel --yes ends it for good."):
        return
    path = "/".join(segment(part) for part in file.strip("/").split("/"))
    try:
        octoprint(f"files/local/{path}", method="POST", body={"command": "select", "print": True})
    except ExperimentError as error:
        if error.status == 404:
            raise ExperimentError(f"OctoPrint has no file {file}. Next: co octoprint upload <file.gcode>") from None
        if error.status == 409:
            raise ExperimentError(f"{str(error).splitlines()[0]}\nThe printer is offline or already busy, so nothing "
                                  "was started. Next: co octoprint status", status=409) from None
        raise
    deadline = time.monotonic() + START_WAIT
    while not _started(job := octoprint("job")):
        if time.monotonic() > deadline:
            raise ExperimentError(f"OctoPrint accepted {file} but the printer has not started: it says {job['state']}. "
                                  "Do not send it again before looking. Next: co octoprint status")
        time.sleep(1)
    emit(job)


def _job(command: str, done: tuple, **extra) -> None:
    """Send one command to the running job, then print the job once the printer has followed it."""
    try:
        octoprint("job", method="POST", body={"command": command, **extra})
    except ExperimentError as error:
        if error.status == 409:
            raise ExperimentError("Nothing is printing, or the printer is offline. Next: co octoprint status",
                                  status=409) from None
        raise
    deadline = time.monotonic() + START_WAIT
    while not (job := octoprint("job"))["state"].startswith(done):
        if time.monotonic() > deadline:
            raise ExperimentError(f"OctoPrint accepted the command but the printer still says {job['state']}. It may be "
                                  "finishing a move. Next: co octoprint status")
        time.sleep(1)
    emit(job)


@octoprint_app.command("pause", epilog="Example: co octoprint pause")
def octoprint_pause():
    """Changes the running job to paused, at once. The printer normally stays hot."""
    _job("pause", ("Paused",), action="pause")


@octoprint_app.command("resume", epilog="Example: co octoprint resume")
def octoprint_resume():
    """Changes a paused job back to printing, at once."""
    _job("pause", ("Printing",), action="resume")


@octoprint_app.command("cancel", epilog="Example: co octoprint cancel --yes")
def octoprint_cancel(yes: bool = typer.Option(False, help="Stop the print for good; otherwise preview")):
    """Stops the job for good, only with --yes. A cancelled print cannot be continued."""
    if mutation(yes, "Cancel the print", {"command": "cancel"},
                note="The unfinished part is lost and cannot be continued. co octoprint pause holds it instead."):
        _job("cancel", ("Operational",))

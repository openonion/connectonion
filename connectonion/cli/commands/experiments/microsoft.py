"""Small Microsoft Graph file, workbook and task workflows."""

import shlex
from datetime import date, datetime, timezone
from typing import Optional

import typer

from .api import ExperimentError, emit, graph, group, mutation, segment

SETUP = "co auth microsoft; full consent must grant file/site/task access (not --core)"
sharepoint_app = group("sharepoint", "SharePoint: find sites, browse document libraries and download files.", SETUP, 'sites "Project"')
excel_app = group("excel", "Excel: read and update business-cloud workbook ranges.",
                  "co auth microsoft, then co auth microsoft --excel once: Excel's API needs Files.ReadWrite even to "
                  "read, and the normal sign-in grants files read-only", "sheets <file-id>")
todo_app = group("todo", "Microsoft To Do: lists, tasks, what is due today, create and complete.", SETUP, "lists")

SITES = {"need": ("Sites.Read.All", "Sites.ReadWrite.All"),
         "missing": "Your Microsoft sign-in does not include SharePoint sites (Sites.Read.All); "
                    "the core sign-in leaves it out. Next: co auth microsoft"}
FILES = {"need": ("Files.Read.All", "Files.ReadWrite.All", "Files.Read", "Files.ReadWrite", "Sites.Read.All",
                  "Sites.ReadWrite.All"),
         "missing": "Your Microsoft sign-in does not include files (Files.Read.All); the core sign-in leaves it out. "
                    "Next: co auth microsoft"}
# Excel's workbook API asks for Files.ReadWrite even to read a range (Microsoft's
# permissions table), and co auth microsoft grants files read-only today.
FILES_WRITE = {"need": ("Files.ReadWrite", "Files.ReadWrite.All", "Sites.ReadWrite.All"),
               "missing": "Excel's workbook API needs file write access (Files.ReadWrite) even to read, and your "
                          "Microsoft sign-in grants files read-only (Files.Read.All). Next: co auth microsoft --excel"}
TASKS = {"need": ("Tasks.ReadWrite", "Tasks.Read"),
         "missing": "Your Microsoft sign-in does not include To Do (Tasks.ReadWrite); the core sign-in leaves it out. "
                    "Next: co auth microsoft"}
TASKS_WRITE = {"need": ("Tasks.ReadWrite",), "missing": TASKS["missing"]}


@sharepoint_app.command("sites", epilog='Example: co sharepoint sites "Project"')
def sites(query: str = typer.Argument(..., help="Site search words")):
    """Search accessible SharePoint sites. Read-only; requires site permissions."""
    emit(graph("sites", params={"search": query}, **SITES))


@sharepoint_app.command("drives", epilog="Example: co sharepoint drives <site-id>")
def drives(site: str = typer.Argument(..., help="Site ID from sites")):
    """Read document libraries belonging to a site. Read-only."""
    emit(graph(f"sites/{segment(site)}/drives", **SITES))


@sharepoint_app.command("files", epilog="Example: co sharepoint files <drive-id>")
def library_files(
    drive: str = typer.Argument(..., help="Library drive ID from drives"),
    folder: str = typer.Option("root", help="Folder item ID, or root"),
    limit: int = typer.Option(20, min=1, max=200, help="Page size"),
    skip_token: Optional[str] = typer.Option(None, help="Token from @odata.nextLink"),
):
    """Read a library folder page, preserving @odata.nextLink. Read-only."""
    where = "root" if folder == "root" else f"items/{segment(folder)}"
    emit(graph(f"drives/{segment(drive)}/{where}/children", params={"$top": limit, "$skiptoken": skip_token},
               **FILES))


@sharepoint_app.command("get", epilog="Example: co sharepoint get <drive-id> <file-id> --to Downloads")
def library_get(
    drive: str = typer.Argument(..., help="Library drive ID from drives"),
    item: str = typer.Argument(..., help="File ID from files"),
    to: str = typer.Option(".", "--to", help="Local folder, or a new file path"),
):
    """Download one file from a library. Writes one local file and never replaces one; changes nothing in SharePoint."""
    from ....useful_tools.onedrive import save_item

    found = graph(f"drives/{segment(drive)}/items/{segment(item)}", **FILES)
    if "file" not in found:
        raise ExperimentError(f"{found.get('name')} is not a file.\n"
                              f"Next: co sharepoint files {shlex.quote(drive)} --folder {shlex.quote(item)}")
    try:
        saved = save_item(found, to)
    except (ValueError, OSError) as error:   # already there, refused, or a folder that cannot be written
        raise ExperimentError(f"{error}\nNext: co sharepoint get --help") from None
    emit({"saved": saved, "bytes": found.get("size")})


def workbook(item: str, drive: Optional[str]) -> str:
    base = f"drives/{segment(drive)}" if drive else "me/drive"
    return f"{base}/items/{segment(item)}/workbook"


def workbook_range(item: str, drive: Optional[str], sheet: str, address: str) -> str:
    escaped = segment(address.replace("'", "''"))
    return workbook(item, drive) + f"/worksheets/{segment(sheet)}/range(address='{escaped}')"


@excel_app.command("sheets", epilog="Example: co excel sheets <file-id> --drive <business-drive-id>")
def worksheets(
    item: str = typer.Argument(..., help=".xlsx file ID in OneDrive for Business or SharePoint"),
    drive: Optional[str] = typer.Option(None, help="Drive ID; default is your drive"),
):
    """Read worksheets in a supported business-cloud workbook. Read-only; personal OneDrive is unsupported."""
    emit(graph(workbook(item, drive) + "/worksheets", **FILES_WRITE))


@excel_app.command("read", epilog='Example: co excel read <file-id> Sheet1 "A1:D20"')
def range_read(
    item: str = typer.Argument(..., help="Business-cloud .xlsx file ID"),
    sheet: str = typer.Argument(..., help="Worksheet name or ID"),
    address: str = typer.Argument(..., help="A1 range"),
    drive: Optional[str] = typer.Option(None, help="Drive ID; default is your drive"),
):
    """Read an Excel range, including values and formulas. Read-only."""
    where = workbook_range(item, drive, sheet, address)
    emit(graph(where, **FILES_WRITE))


@excel_app.command("update", epilog='Example: co excel update <file-id> Sheet1 "A1:B2" --input-file rows.json --yes')
def range_update(
    item: str = typer.Argument(..., help="Business-cloud .xlsx file ID"),
    sheet: str = typer.Argument(..., help="Worksheet name or ID"),
    address: str = typer.Argument(..., help="A1 range"),
    input_file: str = typer.Option(..., help="JSON array of rows; - reads stdin"),
    drive: Optional[str] = typer.Option(None, help="Drive ID; default is your drive"),
    yes: bool = typer.Option(False, help="Overwrite range values; otherwise preview"),
):
    """Changes workbook range values only with --yes."""
    from .google import values_body

    body = {"values": values_body(input_file)["values"]}
    if mutation(yes, "Update Excel cells", body, {"file": item, "drive": drive, "sheet": sheet, "range": address}):
        where = workbook_range(item, drive, sheet, address)
        emit(graph(where, method="PATCH", body=body, **FILES_WRITE))


@todo_app.command("lists", epilog="Example: co todo lists")
def task_lists():
    """Read Microsoft To Do task lists. Read-only."""
    emit(graph("me/todo/lists", **TASKS))


@todo_app.command("tasks", epilog="Example: co todo tasks <list-id>")
def tasks(
    list_id: str = typer.Argument(..., help="Task list ID from lists"),
    limit: int = typer.Option(20, min=1, max=100, help="Page size"),
    skip: int = typer.Option(0, min=0, help="Rows to skip for the next page"),
):
    """Read a task list page, preserving @odata.nextLink. Read-only."""
    emit(graph(f"me/todo/lists/{segment(list_id)}/tasks", params={"$top": limit, "$skip": skip}, **TASKS))


def due_day(stored: dict) -> date:
    """The day a task is due. To Do keeps midnight in the zone of whoever wrote it, and answers in UTC:
    a task due in Sydney on the 5th reads as the 4th at 13:00. Midnight UTC was written as a bare date."""
    moment = datetime.fromisoformat(stored["dateTime"][:19])
    if moment.hour or moment.minute:
        moment = moment.replace(tzinfo=timezone.utc).astimezone()
    return moment.date()


def every_page(path: str, **params) -> list:
    rows = []
    while True:
        page = graph(path, params={**params, "$top": 100, "$skip": len(rows)}, **TASKS)
        rows += page["value"]
        if not page["value"] or "@odata.nextLink" not in page:
            return rows


@todo_app.command("today", epilog="Example: co todo today")
def due_today():
    """Read open tasks that are due today or overdue, from every list, earliest first. Read-only."""
    today = date.today()
    found = []
    for task_list in every_page("me/todo/lists"):
        for task in every_page(f"me/todo/lists/{segment(task_list['id'])}/tasks", **{"$filter": "status ne 'completed'"}):
            if task.get("dueDateTime") and due_day(task["dueDateTime"]) <= today:
                found.append({"title": task["title"], "due": due_day(task["dueDateTime"]).isoformat(),
                              "importance": task.get("importance"), "list": task_list["displayName"],
                              "list_id": task_list["id"], "task_id": task["id"]})
    emit({"today": today.isoformat(), "tasks": sorted(found, key=lambda task: task["due"])})


@todo_app.command("create", epilog='Example: co todo create <list-id> "Follow up" --due 2027-01-05 --yes')
def create_task(
    list_id: str = typer.Argument(..., help="Task list ID"),
    title: str = typer.Argument(..., help="Task title"),
    due: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], metavar="YYYY-MM-DD",
                                           help="Due date, in this computer's time zone"),
    yes: bool = typer.Option(False, help="Create a task; otherwise preview"),
):
    """Creates a task in the selected list only with --yes."""
    from ....rem.config import local_timezone

    body = {"title": title}
    if due:
        body["dueDateTime"] = {"dateTime": f"{due:%Y-%m-%dT00:00:00}", "timeZone": local_timezone() or "UTC"}
    if mutation(yes, "Create Microsoft task", body, {"list": list_id}):
        emit(graph(f"me/todo/lists/{segment(list_id)}/tasks", method="POST", body=body, **TASKS_WRITE))


@todo_app.command("complete", epilog="Example: co todo complete <list-id> <task-id> --yes")
def complete_task(
    list_id: str = typer.Argument(..., help="Task list ID"),
    task: str = typer.Argument(..., help="Task ID"),
    yes: bool = typer.Option(False, help="Complete the task; otherwise preview"),
):
    """Changes a task's status to completed only with --yes."""
    body = {"status": "completed"}
    if mutation(yes, "Complete Microsoft task", body, {"list": list_id, "task": task}):
        emit(graph(f"me/todo/lists/{segment(list_id)}/tasks/{segment(task)}", method="PATCH", body=body,
                   **TASKS_WRITE))

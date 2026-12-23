"""WeCom (企业微信) through its official CLI, wecom-cli 1.2.1 or later (#4088).

wecom-cli owns the login and the API; each command here is one call to it.
"""

import json
import re
from enum import Enum
from typing import Optional

import typer

from .api import group, mutation, text_file
from .native import run

wecom_app = group(
    "wecom",
    "WeCom (企业微信): find colleagues, read and create to-dos, through wecom-cli.",
    "npm install -g @wecom/cli (1.2.1 or later), then wecom-cli auth init; wecom-cli keeps the login",
    "todos",
)


class Status(str, Enum):
    proceed = "proceed"
    finished = "finished"


def _call(*command: str, **body) -> None:
    run("wecom-cli", [*command, "--json", json.dumps(body, ensure_ascii=False)])


@wecom_app.command("check", epilog="Example: co wecom check")
def check():
    """Print authorized or unauthorized, as plain text from wecom-cli. Read-only."""
    run("wecom-cli", ["auth", "show", "--status"])


@wecom_app.command("contacts", epilog='Example: co wecom contacts "Alice"')
def contacts(name: str = typer.Argument(..., help="Name, pinyin, English name or alias")):
    """Search colleagues, with their user IDs. Read-only."""
    _call("contact", "users", "search", keywords=[name])


@wecom_app.command("todos", epilog='Example: co wecom todos --search "invoice" --status finished')
def todos(
    search: Optional[str] = typer.Option(None, help="Words the to-do must contain, separated by spaces"),
    status: Status = typer.Option(Status.proceed, help="Open (proceed) or finished"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=20, help="Page size"),
    cursor: Optional[str] = typer.Option(None, help="next_cursor from the previous response"),
):
    """Read to-dos you created or take part in. Read-only."""
    optional = {"keywords": [search] if search else None, "cursor": cursor}
    _call("todo", "list", status_filter=[status.value], limit=limit, **{k: v for k, v in optional.items() if v})


@wecom_app.command("todo-create", epilog='Example: co wecom todo-create "Send the contract" --due 2027-01-05 --yes')
def todo_create(
    title: str = typer.Argument(..., help="To-do title"),
    due: Optional[str] = typer.Option(None, help='Deadline: 2027-01-05, or "2027-01-05 09:00:00"'),
    assign: Optional[list[str]] = typer.Option(None, help="User ID from contacts; repeat for more. Omitted means yourself"),
    input_file: Optional[str] = typer.Option(None, "--input-file", help="Details as a UTF-8 file, or - for stdin"),
    yes: bool = typer.Option(False, help="Create the to-do; otherwise preview"),
):
    """Creates a to-do only with --yes. WeCom may remind the people assigned to it."""
    item = {"title": title}
    if input_file:
        item["description"] = text_file(input_file)
    if assign:
        item["follower_ids"] = assign
    if due:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d:\d\d)?", due):
            raise typer.BadParameter('--due takes 2027-01-05 or "2027-01-05 09:00:00".')
        item["deadline"] = {"type": "datetime" if " " in due else "date", "value": due}
    if mutation(yes, "Create WeCom to-do", {"items": [item]}):
        _call("todo", "create", items=[item])

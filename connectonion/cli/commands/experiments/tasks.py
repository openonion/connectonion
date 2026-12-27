"""Personal-token task workflows for Todoist, Trello and Asana."""

from datetime import datetime, timezone
from typing import Optional

import typer

from .api import emit, group, key, mutation, request, segment

todoist_app = group(
    "todoist",
    "Todoist: projects, tasks, what is due today, create and complete.",
    "save TODOIST_TOKEN with co env set --secret",
    "projects",
)
trello_app = group(
    "trello",
    "Trello: boards, lists, cards, read, create, comment and move.",
    "save TRELLO_API_KEY and TRELLO_TOKEN with co env set --secret",
    "boards",
)


def todoist(path: str, **kwargs):
    return request("https://api.todoist.com/api/v1/" + path, token=key("TODOIST_TOKEN"), **kwargs)


def trello(path: str, *, params=None, **kwargs):
    return request(
        "https://api.trello.com/1/" + path,
        params={**(params or {}), "key": key("TRELLO_API_KEY"), "token": key("TRELLO_TOKEN")},
        **kwargs,
    )


@todoist_app.command("projects", epilog="Example: co todoist projects")
def todoist_projects(cursor: Optional[str] = typer.Option(None, help="next_cursor from the previous response")):
    """Read one page of Todoist projects. Read-only."""
    emit(todoist("projects", params={"cursor": cursor}))


@todoist_app.command("tasks", epilog="Example: co todoist tasks --project <project-id>")
def todoist_tasks(
    project: Optional[str] = typer.Option(None, help="Project ID from projects"),
    cursor: Optional[str] = typer.Option(None, help="next_cursor from the previous response"),
):
    """Read one page of active tasks. Read-only."""
    emit(todoist("tasks", params={"project_id": project, "cursor": cursor}))


@todoist_app.command("today", epilog="Example: co todoist today")
def todoist_today(cursor: Optional[str] = typer.Option(None, help="next_cursor from the previous response")):
    """Read one page of your tasks due today or overdue, from every project. Read-only."""
    mine = "(today | overdue) & !assigned to: others"
    emit(todoist("tasks/filter", params={"query": mine, "limit": 200, "cursor": cursor}))


@todoist_app.command("create", epilog='Example: co todoist create "Follow up" --due 2027-01-05 --yes')
def todoist_create(
    title: str = typer.Argument(..., help="Task content"),
    project: Optional[str] = typer.Option(None, help="Project ID; omitted means inbox"),
    due: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], metavar="YYYY-MM-DD", help="Due date"),
    yes: bool = typer.Option(False, help="Create a task; otherwise preview"),
):
    """Creates a Todoist task only with --yes."""
    body = {"content": title}
    if project:
        body["project_id"] = project
    if due:
        body["due_date"] = f"{due:%Y-%m-%d}"
    if mutation(yes, "Create Todoist task", body):
        emit(todoist("tasks", method="POST", body=body))


@todoist_app.command("complete", epilog="Example: co todoist complete <task-id> --yes")
def todoist_complete(
    task: str = typer.Argument(..., help="Task ID"),
    yes: bool = typer.Option(False, help="Close the task; otherwise preview"),
):
    """Changes a task to completed only with --yes."""
    if mutation(yes, "Complete Todoist task", {}, {"task": task}):
        emit(todoist(f"tasks/{segment(task)}/close", method="POST"))


@trello_app.command("boards", epilog="Example: co trello boards")
def boards():
    """Read boards belonging to the token's user. Read-only."""
    emit(trello("members/me/boards", params={"fields": "id,name,url"}))


@trello_app.command("lists", epilog="Example: co trello lists <board-id>")
def lists(board: str = typer.Argument(..., help="Board ID from boards")):
    """Read a board's lists. Read-only."""
    emit(trello(f"boards/{segment(board)}/lists"))


@trello_app.command("cards", epilog="Example: co trello cards <list-id>")
def cards(list_id: str = typer.Argument(..., help="List ID from lists")):
    """Read cards in a list. Read-only."""
    emit(trello(f"lists/{segment(list_id)}/cards"))


@trello_app.command("read", epilog="Example: co trello read <card-id>")
def card_read(card: str = typer.Argument(..., help="Card ID from cards")):
    """Read one card: description, due date, checklists, attachments and its latest 50 comments. Read-only."""
    emit(trello(f"cards/{segment(card)}",
                params={"actions": "commentCard", "checklists": "all", "attachments": "true", "members": "true"}))


@trello_app.command("create", epilog='Example: co trello create <list-id> "Follow up" --due 2027-01-05 --yes')
def card_create(
    list_id: str = typer.Argument(..., help="Target list ID"),
    title: str = typer.Argument(..., help="Card title"),
    description: Optional[str] = typer.Option(None, help="Card description"),
    due: Optional[datetime] = typer.Option(None, formats=["%Y-%m-%d"], metavar="YYYY-MM-DD",
                                           help="Due at the end of this day, in this computer's time zone"),
    yes: bool = typer.Option(False, help="Create the card; otherwise preview"),
):
    """Creates a card in the chosen list only with --yes."""
    body = {"idList": list_id, "name": title}
    if description:
        body["desc"] = description
    if due:
        # Trello keeps a moment, not a day: a bare date is midnight UTC, the evening before in America.
        body["due"] = due.replace(hour=23, minute=59).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if mutation(yes, "Create Trello card", body):
        emit(trello("cards", method="POST", body=body))


@trello_app.command("comment", epilog='Example: co trello comment <card-id> "Sent to the client" --yes')
def card_comment(
    card: str = typer.Argument(..., help="Card ID"),
    text: str = typer.Argument(..., help="Comment text"),
    yes: bool = typer.Option(False, help="Add the comment; otherwise preview"),
):
    """Creates a comment that everyone on the board can read, only with --yes."""
    body = {"text": text}
    if mutation(yes, "Comment on Trello card", body, {"card": card}):
        emit(trello(f"cards/{segment(card)}/actions/comments", method="POST", body=body))


@trello_app.command("move", epilog="Example: co trello move <card-id> <list-id> --yes")
def card_move(
    card: str = typer.Argument(..., help="Card ID"),
    list_id: str = typer.Argument(..., help="Destination list ID"),
    yes: bool = typer.Option(False, help="Move the card; otherwise preview"),
):
    """Changes a card's list only with --yes."""
    body = {"idList": list_id}
    if mutation(yes, "Move Trello card", body, {"card": card}):
        emit(trello(f"cards/{segment(card)}", method="PUT", body=body))



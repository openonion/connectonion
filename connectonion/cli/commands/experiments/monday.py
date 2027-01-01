"""Boards and items on monday.com, through its GraphQL API with your own token (#4228)."""

import json
from typing import Optional

import typer

from .api import ExperimentError, emit, group, key, mutation, request

monday_app = group(
    "monday",
    "monday.com: read boards, add an item, change its status.",
    "save MONDAY_API_TOKEN with co env set --secret. In monday.com: your picture, Developers, API token, Show. "
    "It can do what you can do there",
    'items <board-id> --status "Stuck"',
)

URL = "https://api.monday.com/v2"
VERSION = "2026-07"
Board = typer.Argument(..., help="Board ID, a number, from co monday boards")
Yes = typer.Option(False, "--yes", help="Do it; otherwise preview")

BOARDS = """query ($limit: Int!, $page: Int!) { boards(limit: $limit, page: $page, order_by: used_at) {
  id name type url items_count workspace { name } } }"""
BOARD = """query ($board: ID!) { boards(ids: [$board]) { id name url top_group { id title }
  columns(types: [status]) { id title settings } } }"""
# Mirrored, connected and computed columns keep their words in display_value; for those, text is empty.
ITEMS = """query ($board: ID!, $limit: Int!, $cursor: String, $filter: ItemsQuery) { boards(ids: [$board]) { name
  items_page(limit: $limit, cursor: $cursor, query_params: $filter) { cursor items { id name url updated_at group { title }
    column_values { text column { id title } ... on MirrorValue { display_value } ... on BoardRelationValue { display_value }
      ... on DependencyValue { display_value } ... on FormulaValue { display_value } } } } } }"""
ITEM = """query ($item: ID!) { items(ids: [$item]) { id name url board { id name columns(types: [status]) {
  id title settings } } column_values(types: [status]) { id text } } }"""
ADD = """mutation ($board: ID!, $group: String!, $name: String!) {
  create_item(board_id: $board, group_id: $group, item_name: $name) { id name url group { title } } }"""
UPDATE = """mutation ($board: ID!, $item: ID!, $column: String!, $value: String!) {
  change_simple_column_value(board_id: $board, item_id: $item, column_id: $column, value: $value) {
    id name url column_values(ids: [$column]) { text } } }"""


def _monday(query: str, **variables) -> dict:
    """One GraphQL request. monday.com reports most mistakes with HTTP 200 and a list of errors."""
    answer = request(URL, method="POST", headers={"Authorization": key("MONDAY_API_TOKEN"), "API-Version": VERSION},
                     body={"query": query, "variables": {name: value for name, value in variables.items() if value is not None}})
    if answer.get("errors"):
        error = answer["errors"][0]
        code = (error.get("extensions") or {}).get("code")
        raise ExperimentError(f"monday.com refused: {error.get('message')}{f' ({code})' if code else ''}. "
                              "Next: co monday boards, to check the ID and what this account can see")
    return answer["data"]


def _found(rows: list, what: str, number: str) -> dict:
    if not rows:
        raise ExperimentError(f"No {what} {number}, or your account cannot see it. Next: co monday boards")
    return rows[0]


def _id(value: str, what: str) -> str:
    if not value.isdecimal():
        raise ExperimentError(f"{value} is not {what} ID, which is a number. Next: co monday boards")
    return value


def _labels(column: dict) -> list:
    """The status labels in use, each with its own id: a column's order can change and two columns can share a word."""
    settings = column["settings"]
    settings = json.loads(settings) if isinstance(settings, str) else settings
    return [one for one in settings["labels"] if one["label"] and not one.get("is_deactivated")]


def _status(columns: list, wanted: str, named: Optional[str]) -> tuple:
    """The status column and the label meant by a word such as Done, whatever its capitals."""
    if not columns:
        raise ExperimentError("This board has no status column. Next: co monday items <board-id> shows what it has")
    if named:
        titles = ", ".join(one["title"] for one in columns)
        columns = [one for one in columns if named.casefold() in (one["title"].casefold(), one["id"].casefold())]
        if not columns:
            raise ExperimentError(f"No status column is called {named}. Next: use one of these. {titles}")
    hits = [(column, one) for column in columns for one in _labels(column) if one["label"].casefold() == wanted.casefold()]
    if len(hits) > 1:
        titles = ", ".join(column["title"] for column, _ in hits)
        raise ExperimentError(f"Several status columns have {wanted}: {titles}. Next: add --column \"{hits[0][0]['title']}\"")
    if not hits:
        choices = "; ".join(f"{column['title']}: {', '.join(one['label'] for one in _labels(column))}" for column in columns)
        raise ExperimentError(f"No status is called {wanted}. Next: use one of these. {choices}")
    return hits[0]


def _row(item: dict) -> dict:
    columns = {}
    for cell in item["column_values"]:
        words, title = cell.get("display_value") or cell.get("text"), cell["column"]["title"]
        if words:
            columns[title if title not in columns else f"{title} ({cell['column']['id']})"] = words
    return {"item": item["id"], "name": item["name"], "group": (item["group"] or {}).get("title"), "columns": columns,
            "updated": item["updated_at"], "url": item["url"]}


@monday_app.command("boards", epilog="Example: co monday boards --limit 50")
def boards(limit: int = typer.Option(50, "--limit", "-n", min=1, max=100, help="Page size"),
           page: int = typer.Option(1, min=1, help="Page number")):
    """List the boards you can see, most recently used first, with their IDs and number of items. Read-only."""
    found = _monday(BOARDS, limit=limit, page=page)["boards"]
    emit({"boards": [{"board": one["id"], "name": one["name"], "workspace": (one["workspace"] or {}).get("name"),
                      "items": one["items_count"], "url": one["url"]}
                     for one in found if one["type"] == "board"],  # not documents, nor the hidden boards of subitems
          **({"next": f"co monday boards --limit {limit} --page {page + 1}"} if len(found) == limit else {})})


@monday_app.command("items", epilog='Example: co monday items <board-id> --status "Stuck"')
def items(board: str = Board,
          status: Optional[str] = typer.Option(None, help="Only items with this status"),
          column: Optional[str] = typer.Option(None, help="Which status column, when the board has several"),
          limit: int = typer.Option(50, "--limit", "-n", min=1, max=500, help="Page size"),
          cursor: Optional[str] = typer.Option(None, help="From next in the previous page; it remembers --status")):
    """List a board's items with every filled column: people, dates, status. Without subitems. Read-only."""
    _id(board, "a board")
    wanted = None
    if status and not cursor:
        where, label = _status(_found(_monday(BOARD, board=board)["boards"], "board", board)["columns"], status, column)
        wanted = {"rules": [{"column_id": where["id"], "compare_value": [label["id"]], "operator": "any_of"}]}
    found = _found(_monday(ITEMS, board=board, limit=limit, cursor=cursor, filter=wanted)["boards"], "board", board)
    page = found["items_page"]
    more = {"next": f"co monday items {board} --limit {limit} --cursor {page['cursor']}"} if page["cursor"] else {}
    emit({"board": found["name"], "items": [_row(one) for one in page["items"]], **more})


@monday_app.command("add", epilog='Example: co monday add <board-id> "Book the venue" --yes')
def add(board: str = Board, name: str = typer.Argument(..., help="The item's name"), yes: bool = Yes):
    """Creates an item in the first group of a board, only with --yes. Then set its status with co monday update."""
    _id(board, "a board")
    if not name.strip():
        raise ExperimentError('The item needs a name. Next: co monday add <board-id> "Book the venue"')
    found = _found(_monday(BOARD, board=board)["boards"], "board", board)
    if mutation(yes, "Add an item on monday.com", {"name": name, "group": found["top_group"]["title"]},
                target={"board": found["name"], "url": found["url"]},
                note="Everyone on the board sees it, and the board's automations can react to it. Running this twice adds "
                     "it twice. To undo, delete it in monday.com."):
        made = _monday(ADD, board=board, group=found["top_group"]["id"], name=name)["create_item"]
        emit({"item": made["id"], "name": made["name"], "group": made["group"]["title"], "url": made["url"]})


@monday_app.command("update", epilog='Example: co monday update <item-id> --status "Done" --yes')
def update(item: str = typer.Argument(..., help="Item ID, a number, from co monday items"),
           status: str = typer.Option(..., help="The new status, one that the board already has"),
           column: Optional[str] = typer.Option(None, help="Which status column, when the board has several"),
           yes: bool = Yes):
    """Changes one item's status, only with --yes. The preview shows the old and the new one."""
    found = _found(_monday(ITEM, item=_id(item, "an item"))["items"], "item", item)
    where, label = _status(found["board"]["columns"], status, column)
    old = next((cell["text"] for cell in found["column_values"] if cell["id"] == where["id"]), None) or "(empty)"
    if old == label["label"]:
        emit({"item": item, "name": found["name"], "status": old, "note": "It already had this status. Nothing changed."})
        return
    if mutation(yes, "Change a status on monday.com", {"column": where["title"], "from": old, "to": label["label"]},
                target={"item": found["name"], "board": found["board"]["name"], "url": found["url"]},
                note="Everyone on the board sees it, and the board's automations can react to it, for example by writing to "
                     "people. To undo, set the old status again; that does not call back what an automation did."):
        # By the label's id: monday.com would take a label such as 2023 for an id.
        done = _monday(UPDATE, board=found["board"]["id"], item=item, column=where["id"], value=str(label["id"]))
        done = done["change_simple_column_value"]
        emit({"item": done["id"], "name": done["name"], "from": old, "status": done["column_values"][0]["text"],
              "url": done["url"]})

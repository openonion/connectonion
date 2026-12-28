"""co gsheet: read and write Google Sheets by header name (#3296)."""

import json
import sys

import typer

from .command_tips import print_tip
from .gdrive_commands import _gdrive
from .google_errors import google_errors


def _gsheet():
    _gdrive()  # the same sign-in and scope checks, with the same next step
    from ...useful_tools.gsheet import GSheet
    return GSheet(allow_external_downloads=True)


def _fail(error: Exception, code: int = 2):
    print(f"Error: {error}", file=sys.stderr)
    raise typer.Exit(code)


def _pairs(sets: list) -> dict:
    changes = {}
    for item in sets or []:
        name, sep, value = item.partition("=")
        if not sep or not name:
            _fail(ValueError(f"--set wants COLUMN=VALUE, got {item!r}"))
        changes[name] = value
    return changes


@google_errors("co gsheet list")
def handle_gsheet_list(last: int = 50) -> None:
    sheets = _gsheet().list_sheets(last=last)
    for item in sheets:
        print(f"{item['name']}\t{item['modified']}\t{item['id']}")
    if sheets:
        print_tip(f"Read one: co gsheet read {sheets[0]['id']}")


@google_errors("co gsheet list")
def handle_gsheet_read(sheet: str, *, tab: str | None = None, cells: str | None = None,
                       where: list | None = None) -> None:
    from ...useful_tools.gsheet import refuse_unknown_columns
    if cells and where:
        _fail(ValueError("--where does not work with --range, which reads cells without column names"))
    wanted = _pairs(where)
    gs = _gsheet()
    try:
        rows = gs.read(sheet, tab=tab, cells=cells)
        if rows:
            refuse_unknown_columns(wanted, rows[0])
    except ValueError as error:
        _fail(error)
    for row in rows:
        if all(str(row.get(name, "")) == value for name, value in wanted.items()):
            print(json.dumps(row, ensure_ascii=False))


@google_errors("co gsheet read")
def handle_gsheet_append(sheet: str, row: str, *, tab: str | None = None) -> None:
    try:
        values = json.loads(row)
    except ValueError:
        _fail(ValueError("--row must be a JSON object keyed by column names"))
    if not isinstance(values, dict):
        _fail(ValueError("--row must be a JSON object keyed by column names"))
    try:
        number = _gsheet().append(sheet, values, tab=tab)
    except ValueError as error:
        _fail(error)
    print(f"appended row {number}" if number else "appended")
    print_tip(f"Check it: co gsheet read {sheet}" + (f" --tab {tab!r}" if tab else ""))


@google_errors("co gsheet read")
def handle_gsheet_update(sheet: str, row_number: int, sets: list, *, tab: str | None = None) -> None:
    changes = _pairs(sets)
    if not changes:
        _fail(ValueError("give at least one --set COLUMN=VALUE"))
    try:
        cells = _gsheet().update(sheet, row_number, changes, tab=tab)
    except ValueError as error:
        _fail(error)
    print("updated " + ", ".join(f"{cell}={value}" for cell, value in cells.items()))

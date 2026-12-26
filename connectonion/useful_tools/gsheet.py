"""
Purpose: Read and write Google Sheets row by row, keyed by the header row (#3296)
LLM-Note:
  Dependencies: imports from [re, useful_tools/gdrive.py, googleapiclient.discovery] | imported by [cli/commands/gsheet_commands.py] | tested by [tests/unit/test_gsheet.py]
  Data flow: sheet (URL, id or exact title) → spreadsheet id → values().get/append/batchUpdate on one tab → rows as {header: value, "_row": n}
  State/Effects: read() reads only; append() adds one row; update() changes the named cells of one row
  Integration: same Google sign-in as co gdrive; the Sheets API accepts the drive scope, so no new consent is needed (drive.readonly reads only)
  Errors: ValueError for an unknown column, a row outside the data, or a title that matches no Sheet or several

Writes use the header row as the schema, so an agent never deals with column
letters, and one cell changes rather than a downloaded copy being uploaded
over the top of people editing the same Sheet.
"""

import re

from googleapiclient.discovery import build

from .gdrive import GDrive

SHEET_MIME = "application/vnd.google-apps.spreadsheet"
_URL_ID = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")
_BARE_ID = re.compile(r"^[A-Za-z0-9_-]{25,}$")


def column_letter(index: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _tab_range(tab: str | None, cells: str | None = None) -> str:
    if not tab:
        return cells or "A:ZZZ"
    quoted = "'" + tab.replace("'", "''") + "'"
    return f"{quoted}!{cells}" if cells else quoted


def unique_names(header: list) -> list:
    """Column names usable as keys: a second "status" is "status (2)", so neither column hides the other."""
    names = []
    for name in header:
        key, n = name, 2
        while key in names:
            key, n = f"{name} ({n})", n + 1
        names.append(key)
    return names


def refuse_unknown_columns(names, columns) -> None:
    unknown = [name for name in names if name not in columns]
    if unknown:
        raise ValueError(f"no column named {', '.join(map(repr, unknown))}; the columns are {', '.join(columns)}")


def _cell(value) -> str:
    return "" if value is None else str(value)


class GSheet(GDrive):
    """Google Sheets through the Drive sign-in."""

    def _sheets(self):
        if getattr(self, "_sheets_service", None) is None:
            self._get_service()
            self._sheets_service = build("sheets", "v4", credentials=self._google_credentials)
        return self._sheets_service

    def sheet_id(self, sheet: str) -> str:
        """A spreadsheet id from a URL, an id, or an exact title."""
        found = _URL_ID.search(sheet)
        if found:
            return found.group(1)
        if _BARE_ID.match(sheet):
            return sheet
        escaped = sheet.replace("\\", "\\\\").replace("'", "\\'")
        matches = self._list(f"name = '{escaped}' and mimeType = '{SHEET_MIME}' and trashed = false", 10)
        if not matches:
            raise ValueError(f"no Sheet named {sheet!r}. Next: co gsheet list")
        if len(matches) > 1:
            ids = ", ".join(m["id"] for m in matches)
            raise ValueError(f"{len(matches)} Sheets are named {sheet!r} ({ids}); use the id")
        return matches[0]["id"]

    def list_sheets(self, last=50) -> list:
        return self.list_files(last=last, kind="sheet")

    def tabs(self, sheet: str) -> list:
        meta = self._sheets().spreadsheets().get(spreadsheetId=self.sheet_id(sheet),
                                                 fields="sheets(properties(title))").execute()
        return [s["properties"]["title"] for s in meta.get("sheets", [])]

    def _values(self, spreadsheet: str, cells: str) -> list:
        result = self._sheets().spreadsheets().values().get(spreadsheetId=spreadsheet, range=cells).execute()
        return result.get("values", [])

    def _header(self, spreadsheet: str, tab: str | None) -> list:
        header = (self._values(spreadsheet, _tab_range(tab, "1:1")) or [[]])[0]
        if not header:
            raise ValueError("the first row is empty; it must hold the column names")
        return unique_names(header)

    def read(self, sheet: str, tab: str | None = None, cells: str | None = None) -> list:
        """Rows as {column: value, "_row": sheet row number}, keyed by the header row. Read-only."""
        spreadsheet = self.sheet_id(sheet)
        if cells:
            return [{"_row": None, "values": row} for row in self._values(spreadsheet, _tab_range(tab, cells))]
        values = self._values(spreadsheet, _tab_range(tab))
        if not values:
            return []
        header, rows = unique_names(values[0]), values[1:]
        return [{"_row": number, **{name: (row[i] if i < len(row) else "") for i, name in enumerate(header)}}
                for number, row in enumerate(rows, start=2) if any(cell != "" for cell in row)]

    def append(self, sheet: str, row: dict, tab: str | None = None) -> int:
        """Add one row after the data; keys are header names. Returns its row number."""
        spreadsheet = self.sheet_id(sheet)
        header = self._header(spreadsheet, tab)
        refuse_unknown_columns(row, header)
        values = [[_cell(row.get(name)) for name in header]]
        result = self._sheets().spreadsheets().values().append(
            spreadsheetId=spreadsheet, range=_tab_range(tab, "A1"), valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS", body={"values": values}).execute()
        updated = result.get("updates", {}).get("updatedRange", "")
        found = re.search(r"![A-Z]+(\d+)", updated) or re.search(r"^[A-Z]+(\d+)", updated)
        return int(found.group(1)) if found else 0

    def update(self, sheet: str, row_number: int, changes: dict, tab: str | None = None) -> dict:
        """Change the named cells of one row; other cells stay as they are. Returns {cell: value}."""
        if row_number < 2:
            raise ValueError("row 1 is the header; data starts at row 2")
        spreadsheet = self.sheet_id(sheet)
        header = self._header(spreadsheet, tab)
        refuse_unknown_columns(changes, header)
        cells = {f"{column_letter(header.index(name))}{row_number}": _cell(value) for name, value in changes.items()}
        self._sheets().spreadsheets().values().batchUpdate(
            spreadsheetId=spreadsheet,
            body={"valueInputOption": "USER_ENTERED",
                  "data": [{"range": _tab_range(tab, cell), "values": [[value]]} for cell, value in cells.items()]},
        ).execute()
        return cells

"""co gsheet reads and writes rows by header name (#3296)."""

import os
from unittest.mock import MagicMock, patch

import pytest

from connectonion.useful_tools import gsheet
from tests.unit.test_gdrive import ENV

SHEET = "1Bx9Kq3VbT7mR2pL8wN4cY6hJ0dF5sGaEz"
TABLE = [["topic", "status", "views_7d"], ["Launch", "filming"], [], ["Recap", "published", "1200"]]


def sheet_with(values):
    with patch.dict(os.environ, ENV, clear=False):
        gs = gsheet.GSheet()
    service = MagicMock()
    gs._sheets_service = service
    gs._service = MagicMock()
    values_api = service.spreadsheets.return_value.values.return_value

    def get(spreadsheetId, range):
        answer = MagicMock()
        answer.execute.return_value = {"values": values[:1] if range.endswith("1:1") or range == "1:1" else values}
        return answer
    values_api.get.side_effect = get
    return gs, values_api


def test_column_letters():
    assert [gsheet.column_letter(i) for i in (0, 25, 26, 51, 701, 702)] == ["A", "Z", "AA", "AZ", "ZZ", "AAA"]


def test_a_url_or_an_id_needs_no_lookup():
    gs, _ = sheet_with(TABLE)
    assert gs.sheet_id(f"https://docs.google.com/spreadsheets/d/{SHEET}/edit#gid=0") == SHEET
    assert gs.sheet_id(SHEET) == SHEET


def test_a_title_matching_several_sheets_is_refused():
    gs, _ = sheet_with(TABLE)
    gs._list = lambda query, last: [{"id": "a"}, {"id": "b"}]
    with pytest.raises(ValueError, match="2 Sheets"):
        gs.sheet_id("Video tracker")


def test_rows_are_keyed_by_the_header_with_their_row_number_and_blank_rows_skipped():
    gs, _ = sheet_with(TABLE)
    rows = gs.read(SHEET, tab="Videos")
    assert rows == [{"_row": 2, "topic": "Launch", "status": "filming", "views_7d": ""},
                    {"_row": 4, "topic": "Recap", "status": "published", "views_7d": "1200"}]


def test_append_orders_values_by_the_header_and_refuses_unknown_columns():
    gs, api = sheet_with(TABLE)
    api.append.return_value.execute.return_value = {"updates": {"updatedRange": "'Videos'!A5:C5"}}
    assert gs.append(SHEET, {"status": "to film", "topic": "Teaser"}, tab="Videos") == 5
    assert api.append.call_args.kwargs["body"] == {"values": [["Teaser", "to film", ""]]}

    with pytest.raises(ValueError, match="no column named 'owner'"):
        gs.append(SHEET, {"owner": "Ada"}, tab="Videos")


def test_update_changes_only_the_named_cells():
    gs, api = sheet_with(TABLE)
    cells = gs.update(SHEET, 4, {"views_7d": 1500, "status": "archived"}, tab="Videos")
    assert cells == {"C4": "1500", "B4": "archived"}
    data = api.batchUpdate.call_args.kwargs["body"]["data"]
    assert data == [{"range": "'Videos'!C4", "values": [["1500"]]},
                    {"range": "'Videos'!B4", "values": [["archived"]]}]


def test_the_header_row_cannot_be_overwritten_by_update():
    gs, api = sheet_with(TABLE)
    with pytest.raises(ValueError, match="header"):
        gs.update(SHEET, 1, {"status": "x"})
    api.batchUpdate.assert_not_called()


def test_a_tab_name_with_a_quote_stays_one_name():
    assert gsheet._tab_range("Bob's tab", "A1") == "'Bob''s tab'!A1"


def test_a_null_cell_is_written_empty_not_as_the_word_none():
    gs, api = sheet_with(TABLE)
    api.append.return_value.execute.return_value = {}
    gs.append(SHEET, {"topic": "Teaser", "status": None, "views_7d": 0})
    assert api.append.call_args.kwargs["body"] == {"values": [["Teaser", "", "0"]]}
    assert gs.update(SHEET, 2, {"status": None}) == {"B2": ""}


def test_two_columns_of_one_name_both_survive_and_can_both_be_written():
    gs, api = sheet_with([["topic", "status", "status"], ["Launch", "draft", "paid"]])
    assert gs.read(SHEET) == [{"_row": 2, "topic": "Launch", "status": "draft", "status (2)": "paid"}]
    assert gs.update(SHEET, 2, {"status": "done", "status (2)": "owed"}) == {"B2": "done", "C2": "owed"}


def co_read(*args):
    from typer.testing import CliRunner
    from connectonion.cli.commands import gsheet_commands
    from connectonion.cli.main import app
    gs, api = sheet_with(TABLE)
    with patch.object(gsheet_commands, "_gsheet", return_value=gs):
        return CliRunner().invoke(app, ["gsheet", "read", SHEET, *args]), api


def test_where_on_a_mistyped_column_names_the_real_ones():
    result, _ = co_read("--where", "statsu=filming")
    assert result.exit_code == 2 and result.stdout == ""
    assert "no column named 'statsu'" in result.stderr and "topic, status, views_7d" in result.stderr


def test_where_with_range_is_refused_before_anything_is_read():
    result, api = co_read("--range", "A1:B9", "--where", "status=filming")
    assert result.exit_code == 2 and "--where does not work with --range" in result.stderr
    api.get.assert_not_called()


def test_where_that_matches_no_row_is_still_an_ordinary_empty_answer():
    result, _ = co_read("--where", "status=nothing-like-it")
    assert result.exit_code == 0 and result.stdout == ""

"""`co monday` (#4228), offline: one invented board that remembers what was changed."""

import json
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import monday
from connectonion.cli.commands.experiments.api import ExperimentError
from connectonion.cli.main import app

runner = CliRunner()


def status_column(number, title, *labels):
    return {"id": number, "title": title, "settings": {"labels": list(labels)}}


def label(number, text, **more):
    return {"id": number, "label": text, "index": number + 10, **more}


STATUS = status_column("status", "Status", label(0, "Working on it"), label(1, "Done"), label(2, "Stuck"), label(5, ""),
                       label(7, "Old", is_deactivated=True))
YEAR = status_column("year", "Year", label(3, "2023"), label(4, "2024"))


def cell(title, text, **more):
    return {"text": text, "column": {"id": title.lower(), "title": title}, **more}


@pytest.fixture
def board(monkeypatch):
    """monday.com with one board and one item. board.calls holds (query, variables); board.answer replaces the reply."""
    board = SimpleNamespace(calls=[], answer=None, columns=[STATUS, YEAR], status="Stuck", cursor=None, token="tok_secret")
    item = {"id": "901", "name": "Book the venue", "url": "u", "updated_at": "2026-12-20", "group": {"title": "This week"}}

    def reply(query, variables):
        about = {"id": "111", "name": "Launch", "url": "b", "columns": board.columns, "top_group": {"id": "g", "title": "This week"}}
        if query == monday.BOARDS:
            row = {"name": "Launch", "url": "b", "items_count": 1, "workspace": None}
            return {"boards": [{**row, "id": "111", "type": "board"}, {**row, "id": "112", "type": "sub_items_board"}]}
        if query == monday.BOARD:
            return {"boards": [about] if variables["board"] == "111" else []}
        if query == monday.ITEMS:
            cells = [cell("Status", board.status), cell("Due", ""), cell("Budget", None, display_value="400"),
                     cell("Budget", "7")]
            return {"boards": [{"name": "Launch", "items_page": {"cursor": board.cursor, "items": [{**item, "column_values": cells}]}}]}
        if query == monday.ITEM:
            return {"items": [{**item, "board": about, "column_values": [{"id": "status", "text": board.status}]}]}
        if query == monday.ADD:
            return {"create_item": {**item, "name": variables["name"]}}
        return {"change_simple_column_value": {**item, "column_values": [{"text": "Done"}]}}

    def respond(method, url, headers=None, json=None, **kwargs):
        assert (method, url, headers["Authorization"]) == ("POST", "https://api.monday.com/v2", "tok_secret")
        board.calls.append((json["query"], json["variables"]))
        return board.answer or httpx.Response(200, json={"data": reply(json["query"], json["variables"])})

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: board.token)
    return board


def co(*args):
    result = runner.invoke(app, ["monday", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def refused(*args):
    result = runner.invoke(app, ["monday", *args])
    assert isinstance(result.exception, ExperimentError), (result.output, result.exception)
    return str(result.exception)


def writes(board):
    return [variables for query, variables in board.calls if query.startswith("mutation")]


def test_boards_leaves_out_the_hidden_boards_of_subitems(board):
    assert [one["board"] for one in co("boards")["boards"]] == ["111"]
    assert co("boards", "--limit", "2")["next"] == "co monday boards --limit 2 --page 2"


def test_items_print_filled_columns_by_title_also_mirrored_ones(board):
    page = co("items", "111")
    assert page["items"][0]["columns"] == {"Status": "Stuck", "Budget": "400", "Budget (budget)": "7"}
    assert "next" not in page


def test_a_status_is_filtered_by_its_id_and_not_by_its_place_in_the_list(board):
    co("items", "111", "--status", "stuck")
    assert board.calls[-1][1]["filter"] == {"rules": [{"column_id": "status", "compare_value": [2], "operator": "any_of"}]}


def test_the_next_page_sends_only_the_cursor_because_the_two_cannot_be_combined(board):
    board.cursor = "abc"
    assert co("items", "111", "--status", "Stuck")["next"] == "co monday items 111 --limit 50 --cursor abc"
    co("items", "111", "--status", "Stuck", "--cursor", "abc")
    assert board.calls[-1][1] == {"board": "111", "limit": 50, "cursor": "abc"}


def test_add_previews_the_board_and_the_group_first(board):
    preview = co("add", "111", "Order the cake")
    assert preview["body"] == {"name": "Order the cake", "group": "This week"} and preview["target"]["board"] == "Launch"
    assert writes(board) == []
    assert co("add", "111", "Order the cake", "--yes")["name"] == "Order the cake"
    assert writes(board) == [{"board": "111", "group": "g", "name": "Order the cake"}]


def test_update_previews_the_old_and_the_new_status(board):
    preview = co("update", "901", "--status", "done")
    assert preview["body"] == {"column": "Status", "from": "Stuck", "to": "Done"}
    assert writes(board) == []


@pytest.mark.parametrize("word,column,number", [("Done", "status", "1"), ("2023", "year", "3")])
def test_update_sends_the_labels_id_so_a_label_made_of_digits_is_not_taken_for_one(board, word, column, number):
    co("update", "901", "--status", word, "--yes")
    assert writes(board) == [{"board": "111", "item": "901", "column": column, "value": number}]


def test_a_status_it_already_has_is_not_set_again(board):
    board.status = "Done"
    assert "Nothing changed" in co("update", "901", "--status", "Done", "--yes")["note"]
    assert writes(board) == []


@pytest.mark.parametrize("word", ["Late", "Old"])
def test_a_status_the_board_does_not_use_is_answered_with_those_it_has(board, word):
    said = refused("update", "901", "--status", word, "--yes")
    assert "Status: Working on it, Done, Stuck; Year: 2023, 2024" in said


def test_two_columns_with_the_same_word_need_a_name(board):
    board.columns = [STATUS, status_column("review", "Review", label(9, "Done"))]
    assert 'add --column "Status"' in refused("update", "901", "--status", "Done")
    assert co("update", "901", "--status", "Done", "--column", "review")["body"]["column"] == "Review"
    assert "Status, Review" in refused("update", "901", "--status", "Done", "--column", "Budget")
    board.columns = []
    assert "no status column" in refused("items", "111", "--status", "Done")


def test_what_is_not_there_says_so(board):
    assert "No board 999" in refused("add", "999", "x")
    board.answer = httpx.Response(200, json={"data": {"items": []}})
    assert "No item 5" in refused("update", "5", "--status", "Done")


def test_an_id_that_is_not_a_number_is_refused_before_anything_is_asked(board):
    assert "not a board ID" in refused("items", "Launch")
    assert "not an item ID" in refused("update", "Book the venue", "--status", "Done")
    assert board.calls == []


def test_an_error_inside_a_successful_answer_is_an_error(board):
    board.answer = httpx.Response(200, json={"errors": [{"message": "User unauthorized to perform action",
                                                         "extensions": {"code": "UserUnauthorizedException"}}]})
    assert "User unauthorized to perform action (UserUnauthorizedException)" in refused("boards")


def test_a_refused_and_a_missing_token_name_the_problem_without_the_token(board):
    board.answer = httpx.Response(401, json={"errors": ["Not Authenticated"]})
    said = refused("boards")
    assert "saved credential was refused" in said and "tok_secret" not in said
    board.token = None
    assert "co env set MONDAY_API_TOKEN" in refused("boards")

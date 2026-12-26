"""`co postgres` (#4253), offline: psql is replaced by the answers that a Postgres 17 server gave through psql 16."""

import json
import re
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from connectonion import environment
from connectonion.cli.commands.experiments import api, postgres
from connectonion.cli.main import app

runner = CliRunner()
PASSWORD = "n0t/a-real@one"
URL = "postgresql://co_reader:n0t%2Fa-real%40one@db.example.com:5432/shop"
AT = "psql:<stdin>:4: ERROR:  "
WHERE = "\nCONTEXT:  PL/pgSQL function inline_code_block line 1 at OPEN\nLOCATION:  SPI_cursor_open_internal, spi.c:1630\n"
TIMED_OUT = AT + "57014: canceling statement due to statement timeout\nLOCATION:  ProcessInterrupts, postgres.c:3398\n"


@pytest.fixture
def db(monkeypatch):
    """psql, with an answer that a test can replace. db.calls holds how it was started and what it was sent."""
    db = SimpleNamespace(url=URL, calls=[], out="n\n1\n0\n", err="", code=0)

    def run(args, input, stdout, stderr, timeout, env):
        db.calls.append(SimpleNamespace(args=args, script=input.decode(), env=env))
        if stdout == subprocess.PIPE:
            return SimpleNamespace(returncode=db.code, stdout=db.out.encode(), stderr=db.err.encode())
        stdout.write(db.out.encode())
        return SimpleNamespace(returncode=db.code, stdout=None, stderr=db.err.encode())

    monkeypatch.setattr(postgres.subprocess, "run", run)
    monkeypatch.setattr(postgres.shutil, "which", lambda name: name)
    monkeypatch.setattr(environment, "load_environment", lambda: None)
    monkeypatch.setattr(environment, "setting", lambda name: {"POSTGRES_URL": db.url}.get(name))
    return db


def ask(*args):
    result = runner.invoke(app, ["postgres", *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(*args):
    error = runner.invoke(app, ["postgres", *args]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def test_the_first_rows_come_with_the_total_of_all_rows(db):
    db.out = "status,count\nopen,8333\npaid,8333\n24996\n"
    answer = ask("query", "select status, count(*) from orders group by 1", "-n", "2")
    assert (answer["columns"], answer["rows"]) == (["status", "count"], [["open", "8333"], ["paid", "8333"]])
    assert (answer["shown"], answer["total"]) == (2, 24998)
    assert "fetch 2 from" in db.calls[0].script and "--output" in answer["note"]


def test_null_empty_text_and_a_line_break_inside_a_value_stay_apart(db):
    db.out = f'id,note\n1,\n2,"line one\nline ""two"", with a comma"\n3,{postgres.NULL}\n0\n'
    answer = ask("query", "select id, note from customers")
    assert answer["rows"] == [["1", ""], ["2", 'line one\nline "two", with a comma'], ["3", None]]
    assert "note" not in answer


def test_a_single_empty_value_is_still_a_row(db):
    db.out = "note\n\n0\n"
    assert ask("query", "select ''")["rows"] == [[""]]


def test_no_rows_is_an_answer(db):
    db.out = "id\n0\n"
    assert ask("query", "select id from orders where false") == {"columns": ["id"], "rows": [], "shown": 0, "total": 0}


def test_a_wide_table_does_not_flood_the_conversation(db):
    row = ",".join(["x" * 400] * 120)
    db.out = ",".join(f"c{i}" for i in range(120)) + "\n" + f"{row}\n" * 100 + "200\n"
    answer = ask("query", "select * from wide")
    assert (answer["shown"], answer["total"]) == (1, 300)
    assert "120 values were cut" in answer["note"]


def test_the_password_goes_through_the_environment_and_not_on_the_command_line(db):
    ask("query", "select 1")
    [call] = db.calls
    assert call.env["PGPASSWORD"] == PASSWORD
    assert "postgresql://co_reader@db.example.com:5432/shop" in call.args
    assert not [one for one in call.args if "n0t" in one]


@pytest.mark.parametrize("url", [
    "postgresql://co_reader:n0t/a@db.example.com/shop", "postgresql://co_reader:n0t#a@db.example.com/shop",
    "postgresql://co_reader:n0t?a@db.example.com/shop", "postgresql://co_reader:n0t[a@db.example.com/shop",
    "postgresql://db.example.com/shop?password=n0t", "host=db.example.com password=n0t", "mysql://u:n0t@db.example.com/shop",
])
def test_an_address_that_cannot_be_read_is_refused_without_being_repeated(db, url):
    db.url = url
    said = failure("tables")
    assert "%2F" in said and "co env set POSTGRES_URL" in said and "n0t" not in said
    assert not db.calls


def test_the_query_cannot_end_the_quotes_around_it(db):
    ask("query", "select 1$co$; commit; drop table orders; select $co$")
    script = db.calls[0].script
    tag = re.search(r"for execute (\$co\w+\$)", script)[1]
    assert script.count(tag) == 2 and script.split(tag)[1] == "select 1$co$; commit; drop table orders; select $co$"


def test_everything_runs_in_a_read_only_transaction_with_a_time_limit(db):
    ask("query", "select 1", "--timeout", "7")
    script = db.calls[0].script
    assert script.index("begin read only;") < script.index("statement_timeout = '7s'") < script.index("select 1")


def test_a_notice_from_a_function_cannot_hide_the_error(db):
    ask("query", "select noisy()")
    script = db.calls[0].script
    assert script.index("client_min_messages = error") < script.index("select noisy()")


@pytest.mark.parametrize("words", [
    "42P11: cannot open multi-query plan as cursor", "42P11: cannot open DELETE query as cursor",
    "25006: cannot execute DELETE in a read-only transaction",
])
def test_a_write_is_refused_and_psql_is_named_for_it(db, words):
    db.out, db.err, db.code = "", AT + words + WHERE, 3
    said = failure("query", "delete from orders")
    assert words.split(": ")[1] in said and "Next: use psql" in said and "LOCATION" not in said


def test_a_slow_query_says_the_limit_and_how_to_raise_it(db):
    db.out, db.err, db.code = "", TIMED_OUT, 3
    said = failure("query", "select pg_sleep(60)", "--timeout", "2")
    assert "2 s" in said and "--timeout 8" in said


def test_rows_that_came_in_time_are_kept_when_counting_the_rest_did_not(db):
    db.out, db.err, db.code = "i\n1\n2\n", TIMED_OUT, 3
    answer = ask("query", "select i from slow", "-n", "2")
    assert (answer["rows"], answer["total"]) == ([["1"], ["2"]], None)
    assert "total is unknown" in answer["note"]


def test_a_wrong_column_shows_where_and_what_the_server_suggests(db):
    db.out, db.code = "", 3
    db.err = (AT + '42703: column "statu" does not exist\nLINE 1: select statu from orders\n               ^\n'
              'HINT:  Perhaps you meant "orders.status".\nQUERY:  select statu from orders' + WHERE)
    said = failure("query", "select statu from orders")
    assert "LINE 1" in said and "Perhaps you meant" in said and "describe" in said and "CONTEXT" not in said


def test_a_wrong_password_names_the_setting(db):
    db.out, db.code = "", 2
    db.err = ('psql: error: connection to server at "db.example.com" (192.0.2.7), port 5432 failed: FATAL:  password '
              'authentication failed for user "co_reader"\n')
    said = failure("tables")
    assert "password authentication failed" in said and "co env set POSTGRES_URL" in said and "192.0.2.7" not in said


def test_a_server_that_stops_midway_is_not_called_a_wrong_login(db):
    db.out, db.code = "", 2
    db.err = "psql:<stdin>:5: server closed the connection unexpectedly\npsql:<stdin>:5: error: connection to server was lost\n"
    assert "closed the connection" in failure("query", "select 1")


def test_output_saves_every_row_and_prints_none(db, tmp_path):
    db.out = 'id,note\n1,"two\nlines"\n2,\n'
    answer = ask("query", "select * from customers", "--output", str(tmp_path / "rows.csv"))
    assert (answer["columns"], answer["total"]) == (["id", "note"], 2) and "rows" not in answer
    assert (tmp_path / "rows.csv").read_bytes() == db.out.encode()
    assert "fetch all from" in db.calls[0].script


def test_a_file_that_is_there_is_never_replaced(db, tmp_path):
    (tmp_path / "rows.csv").write_text("mine")
    assert "already there" in failure("query", "select 1", "--output", str(tmp_path / "rows.csv"))
    assert (tmp_path / "rows.csv").read_text() == "mine" and not db.calls


def test_a_query_that_fails_leaves_no_half_file(db, tmp_path):
    db.out, db.err, db.code = "id\n1\n", TIMED_OUT, 3
    failure("query", "select * from slow", "--output", str(tmp_path / "rows.csv"))
    assert not list(tmp_path.iterdir())


def test_describe_prints_what_the_server_built(db):
    built = {"table": "orders", "columns": [{"name": "id", "type": "integer", "nullable": False}]}
    db.out = 'json_build_object\n"' + json.dumps(built).replace('"', '""') + '"\n0\n'
    assert ask("describe", "orders") == built


def test_an_unknown_table_leads_to_a_search_for_its_name(db):
    db.out = "json_build_object\n0\n"
    assert "co postgres tables --match orders" in failure("describe", "shop.orders")


def test_a_missing_psql_says_how_to_install_it(db, monkeypatch):
    monkeypatch.setattr(postgres.shutil, "which", lambda name: None)
    assert "apt install postgresql-client" in failure("tables")


def test_a_missing_address_is_asked_for_by_name(db):
    db.url = None
    assert failure("tables").startswith("POSTGRES_URL is missing")

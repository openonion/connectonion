"""Postgres (#4253): list tables, describe one, and run one query that can only read, through the user's own psql."""

import csv
import io
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit

import typer

from .api import ExperimentError, emit, group, key

postgres_app = group(
    "postgres",
    "Postgres: list tables, describe one, and ask one question in SQL.",
    "install psql 12 or later (brew install libpq && brew link --force libpq, or apt install postgresql-client). Make a "
    "login that can only read, on Postgres 14 or later with: create user co_reader password '<password>'; grant "
    "pg_read_all_data to co_reader; and save it with co env set POSTGRES_URL "
    "postgresql://co_reader:<password>@<host>:5432/<database> --secret. With a login that can write, read-only guards "
    "against mistakes, and a function in the database can still get around it",
    'query "select status, count(*) from orders group by 1"',
    writes="Read-only.",
)

NULL = "co:null"  # psql's CSV writes NULL and empty text the same way unless NULL is given a name
VALUE_CHARS, ANSWER_CHARS = 200, 20_000  # what one value, and all rows together, may put in the conversation
SET_URL = "Next: co env set POSTGRES_URL postgresql://<user>:<password>@<host>:5432/<database> --secret"
TIMED_OUT, NOT_ONE_READ, READ_ONLY = "57014", "42P11", "25006"  # the server's SQLSTATE codes, same in every language

TABLES = """select n.nspname as schema, c.relname as name,
  case c.relkind when 'v' then 'view' when 'm' then 'materialized view' when 'f' then 'foreign table'
    when 'p' then 'partitioned table' else 'table' end as kind,
  case when c.relkind in ('r', 'm', 'p') and c.reltuples >= 0 then c.reltuples::bigint end as rows_estimate
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where c.relkind in ('r', 'p', 'v', 'm', 'f') and not c.relispartition
  and n.nspname !~ '^pg_' and n.nspname <> 'information_schema'
  and position(lower({match}) in lower(n.nspname || '.' || c.relname)) > 0
order by 1, 2"""

DESCRIBE = """select json_build_object(
  'table', c.oid::regclass::text,
  'columns', (select json_agg(json_strip_nulls(json_build_object('name', a.attname,
      'type', format_type(a.atttypid, a.atttypmod), 'nullable', not a.attnotnull,
      'default', pg_get_expr(d.adbin, d.adrelid), 'comment', col_description(c.oid, a.attnum))) order by a.attnum)
    from pg_attribute a left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
    where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped),
  'constraints', (select json_agg(pg_get_constraintdef(k.oid)) from pg_constraint k
    where k.conrelid = c.oid and k.contype <> 'n'),
  'indexes', (select json_agg(pg_get_indexdef(i.indexrelid)) from pg_index i where i.indrelid = c.oid))
from pg_class c where c.oid = to_regclass({name})"""


def _login() -> tuple:
    """The connection URL without its password, and the password, so that no process list shows it."""
    wrong = ExperimentError("POSTGRES_URL is not a usable postgresql:// address. In the password, write @ as %40, "
                            f"/ as %2F, # as %23, ? as %3F and % as %25. {SET_URL}")
    saved = key("POSTGRES_URL")
    try:
        parts = urlsplit(saved)
    except ValueError:  # its message can quote the address
        raise wrong from None
    named = parse_qs(parts.query).keys() & {"password", "sslpassword"}
    if parts.scheme not in ("postgres", "postgresql") or parts.fragment or "@" in parts.path + parts.query or named:
        raise wrong
    login, at, host = parts.netloc.rpartition("@")
    user, _, password = login.partition(":")
    return urlunsplit(parts._replace(netloc=user + at + host)), unquote(password)


def _quoted(text: str) -> str:
    """text as an SQL string. The random tag means that nothing inside can end it."""
    tag = f"$co{uuid.uuid4().hex}$"
    return tag + text + tag


def _script(sql: str, fetch: str, seconds: int, count: bool) -> str:
    """The server opens a cursor for exactly one statement that returns rows, and refuses anything else. Without that,
    a query holding COMMIT would end the read-only transaction and could then write."""
    opened = f"declare c refcursor := 'co'; begin open c for execute {_quoted(sql)}; end"
    lines = ["\\set VERBOSITY verbose", "begin read only;", f"set local statement_timeout = '{seconds}s';",
             "set local client_min_messages = error;",  # a notice from a function would be read as the error
             f"do {_quoted(opened)};", f"fetch {fetch} from co;"]
    return "\n".join(lines + ["move forward all from co;", "\\echo :ROW_COUNT"] * count) + "\n"


def _psql(script: str, seconds: int, out=subprocess.PIPE) -> tuple:
    """psql's output, the SQLSTATE of an error in the query, and the server's words for it."""
    program = shutil.which("psql")
    if not program:
        raise ExperimentError("psql is not installed. Next: brew install libpq && brew link --force libpq, or "
                              "sudo apt install postgresql-client, or https://www.postgresql.org/download/")
    url, password = _login()
    login = {"PGPASSWORD": password} if password else {}
    try:
        done = subprocess.run(
            [program, "-X", "-q", "--csv", "-P", f"null={NULL if out == subprocess.PIPE else ''}", "--no-password",
             "-v", "ON_ERROR_STOP=1", "-f", "-", "-d", url],
            input=script.encode(), stdout=out, stderr=subprocess.PIPE, timeout=2 * seconds + 20,
            env={**os.environ, "PGCONNECT_TIMEOUT": "10", "PGCLIENTENCODING": "UTF8", "PGAPPNAME": "co postgres", **login})
    except subprocess.TimeoutExpired:
        raise ExperimentError("The database stopped answering. Next: co postgres tables") from None
    said = done.stderr.decode("utf-8", "replace")
    if "connection to server was lost" in said:
        raise ExperimentError("The database closed the connection before it answered. Next: co postgres tables")
    if done.returncode == 2:
        what = " ".join(said.split("failed: ")[-1].removeprefix("psql: error: ").split())
        raise ExperimentError(f"No connection to the database: {what}\nIf the address or login is wrong, save it again. "
                              + SET_URL)
    state = re.search(r":  ([0-9A-Z]{5}): (.*?)(?=\nQUERY: |\nCONTEXT: |\nLOCATION: |\Z)", said, re.DOTALL)
    if done.returncode and not state:
        raise ExperimentError(f"psql failed: {said.strip()[:300]}\nNext: psql --version (12 or later is needed)")
    return (done.stdout or b"").decode("utf-8", "replace"), *(state.groups() if done.returncode else ("", ""))


def _refused(code: str, words: str, seconds: int) -> ExperimentError:
    if code == TIMED_OUT:
        return ExperimentError(f"Stopped at the time limit of {seconds} s. Next: narrow it with where, or add "
                               f"--timeout {min(3600, seconds * 4)}")
    if code in (NOT_ONE_READ, READ_ONLY):
        return ExperimentError(f"Nothing was run that changes data: {words}\nGive one statement that only "
                               "reads. Next: use psql for a change")
    return ExperimentError(f"Postgres refused the query ({code}): {words}\nNext: co postgres tables, or co postgres "
                           "describe <table> for the exact names")


def _ask(sql: str, limit: int, seconds: int) -> tuple:
    """Column names, the first rows, and how many rows there are; None when counting them hit the time limit."""
    text, code, words = _psql(_script(sql, str(limit), seconds, True), seconds)
    if code and not (code == TIMED_OUT and text):  # rows that came before the count timed out are an answer
        raise _refused(code, words, seconds)
    csv.field_size_limit(2**31 - 1)
    names, *rows = csv.reader(io.StringIO(text, newline=""))
    left = None if code else int(rows.pop()[0])
    rows = [[None if value == NULL else value for value in row or [""]] for row in rows]  # a lone empty value is a blank line
    return names, rows, None if left is None else len(rows) + left


def _show(sql: str, limit: int, seconds: int, more: str) -> None:
    names, rows, total = _ask(sql, limit, seconds)
    shown, size, cut = [], 0, 0
    for row in rows:
        short = [value if value is None or len(value) <= VALUE_CHARS else value[:VALUE_CHARS] + "…" for value in row]
        size += len(json.dumps(short, ensure_ascii=False))
        if shown and size > ANSWER_CHARS:
            break
        shown.append(short)
        cut += sum(value != whole for value, whole in zip(short, row))
    notes = [f"Counting every row passed the time limit of {seconds} s, so total is unknown."] * (total is None)
    notes += [f"{cut} values were cut at {VALUE_CHARS} characters."] * bool(cut)
    if notes or len(shown) != total:
        notes.append(more)
    emit({"columns": names, "rows": shown, "shown": len(shown), "total": total, **({"note": " ".join(notes)} if notes else {})})


def _save(sql: str, seconds: int, output: Path) -> None:
    path = output.expanduser().absolute()
    if path.exists() or not path.parent.is_dir():
        raise ExperimentError(f"--output {path}: " + ("it is already there, and no file is ever replaced."
                              if path.exists() else "that folder does not exist.") + " Next: give another path")
    try:
        with path.open("xb") as out:
            _, code, words = _psql(_script(sql, "all", seconds, False), seconds, out)
        if code:
            raise _refused(code, words, seconds)
    except ExperimentError:
        path.unlink()  # half an answer looks like a whole one
        raise
    csv.field_size_limit(2**31 - 1)
    with path.open(encoding="utf-8", newline="") as saved:
        lines = csv.reader(saved)
        emit({"saved": str(path), "columns": next(lines), "total": sum(1 for _ in lines)})


TIMEOUT = typer.Option(30, min=1, max=3600, help="Seconds before the server stops the query")


@postgres_app.command("tables", epilog="Example: co postgres tables  |  co postgres tables --match sales.")
def postgres_tables(match: str = typer.Option("", help="Only names holding this text; the name is schema.table")):
    """List the first 100 tables and views with their schema and estimated row count. Read-only."""
    _show(TABLES.format(match=_quoted(match)), 100, 30, "Narrow the list with --match <text>.")


@postgres_app.command("describe", epilog="Example: co postgres describe orders  |  co postgres describe sales.orders")
def postgres_describe(table: str = typer.Argument(..., help='Table or view from tables, such as orders or sales.orders; '
                                                  'write "Orders" in double quotes when it has capitals')):
    """Show one table's columns, types, defaults, keys and indexes. Read-only."""
    _, rows, _ = _ask(DESCRIBE.format(name=_quoted(table)), 1, 30)
    if not rows:
        raise ExperimentError(f"There is no table {table}. Next: co postgres tables --match {table.split('.')[-1]}")
    emit(json.loads(rows[0][0]))


@postgres_app.command("query", epilog='Example: co postgres query "select status, count(*) from orders group by 1"  |  '
                                      'co postgres query "select * from orders" --output rows.csv')
def postgres_query(
    sql: str = typer.Argument(..., help="One statement that returns rows, such as select, explain or show"),
    limit: int = typer.Option(100, "--limit", "-n", min=1, max=1000, help="How many rows to print"),
    timeout: int = TIMEOUT,
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="New CSV file for all rows, instead of printing them"),
):
    """Run one query and print its first rows and the total row count. The server refuses a statement that changes data. Read-only."""
    if not sql.strip():
        raise ExperimentError('The query is empty. Next: co postgres query "select 1"')
    if output:
        _save(sql, timeout, output)
    else:
        _show(sql, limit, timeout, "For the rest: name fewer columns, add where, or save everything with --output rows.csv.")

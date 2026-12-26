# co postgres

Ask a Postgres database a question in SQL, and get an answer that fits in a conversation. It only reads.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co postgres tables                    # tables and views, with an estimated row count
co postgres tables --match sales.     # only names holding this text
co postgres describe sales.orders     # columns, types, defaults, keys, indexes
co postgres query "select status, count(*) from sales.orders group by 1"
co postgres query "select * from sales.orders" --output rows.csv   # every row, to a new file
```

## Setup

`co postgres` runs your own `psql`, version 12 or later:

```bash
brew install libpq && brew link --force libpq    # macOS
sudo apt install postgresql-client               # Debian, Ubuntu
```

Create a login that can only read, on Postgres 14 or later:

```sql
create user co_reader password '<password>';
grant pg_read_all_data to co_reader;
```

On an older server, or to show it one schema only:

```sql
create user co_reader password '<password>';
grant usage on schema sales to co_reader;
grant select on all tables in schema sales to co_reader;
```

Then save the address. Add `?sslmode=require` when the database is reached over the internet.

```bash
co env set POSTGRES_URL "postgresql://co_reader:<password>@<host>:5432/<database>" --secret
```

In the password, write `@` as `%40`, `/` as `%2F`, `#` as `%23`, `?` as `%3F` and `%` as `%25`. The password reaches `psql` through its environment, so it is in no output and in no process list.

## What it prints

```json
{"columns": ["status", "count"], "rows": [["open", "8333"], ["paid", "8333"], ["sent", "8332"]], "shown": 3, "total": 3}
```

- Every value is text, exactly as Postgres writes it. `null` is NULL.
- `query` prints the first 100 rows (`--limit`, up to 1000) and `total` counts them all. The rest never leaves the server.
- Values longer than 200 characters are cut, and rows stop at about 20,000 characters in all. A note says so when it happens.
- `--output` writes every row, uncut, to a new CSV file. NULL and empty text are both empty there.
- `--timeout` is how long the server may work on one step, 30 seconds by default. When the first rows arrive in time and counting the rest does not, `total` is `null`.

## What read-only means here

Each query runs in a read-only transaction, and the server is asked to open it as a cursor. A cursor takes exactly one statement that returns rows. `insert`, `commit`, and two statements in one are refused.

That guards against a mistake. It is not a wall: a function such as `dblink_exec` opens a second connection of its own and can write there, and with an administrator's login `pg_terminate_backend` or `pg_reload_conf` acts on the server itself. The login that can only read is what stops these, so use one.

Not included: changing data (use `psql`), and more than one saved database. For a second one, put another `POSTGRES_URL` in its own file and add `co --env-file <file> postgres ...`.

Sources: [psql](https://www.postgresql.org/docs/current/app-psql.html), [read-only transactions](https://www.postgresql.org/docs/current/sql-set-transaction.html), [cursors](https://www.postgresql.org/docs/current/plpgsql-cursors.html), [predefined roles](https://www.postgresql.org/docs/current/predefined-roles.html). Issue [#4253](https://github.com/openonion/connectonion/issues/4253).

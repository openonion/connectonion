# The read-only transaction with a door

*2026-12-26*

An agent that needs one number from a database should be able to ask for it without any chance of changing the rest. Postgres has a setting for that. Open the transaction with `begin read only`, and an `update` inside it fails.

So the first idea for `co postgres` was one line: begin read only, then the agent's query. We tried it on a Postgres 17 container with 25,000 made-up orders, and gave it this query:

```sql
commit; delete from sales.orders where id = 2
```

`DELETE 1`. The query had closed the read-only transaction itself, and what followed ran in an ordinary one.

Searching the text for the word `commit` is a losing game, so the check belongs to the server. `co postgres` now asks Postgres to open the query as a cursor. A cursor holds one statement that returns rows, and the server answers the same text with "cannot open multi-query plan as cursor". `commit` alone, `call` and `copy ... to program` were refused too.

The cursor paid for itself twice. It hands over the first 100 rows, then moves to the end and says how many it passed. The agent gets the total, and the other rows stay on the server.

One door is still open. Logged in as the superuser, we called `dblink_exec`, a function that makes a second connection. It deleted a row from inside the read-only transaction. With a login that can only read, Postgres refused the same call. The help of `co postgres` therefore carries the two lines of SQL that create such a login.

`co postgres` is experimental. If a query changes something, or a harmless one is refused, write to aaron@openonion.ai with the query and your Postgres version.

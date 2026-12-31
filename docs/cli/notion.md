# Notion pages and databases: `co notion`

List what your Notion key can read, search titles, read a page and
query a database from the terminal; create a page, append to one, replace a
passage, add a database row or change its fields. Reads change nothing; every
write prints a preview and changes Notion only with `--yes`.
Built on Notion's REST API (`https://api.notion.com/v1`), pinned to
`Notion-Version: 2025-09-03` (the data-source model: a database is a container
of one or more data sources; schema and queries belong to a data source).

> Status: tested against a fake Notion in `tests/unit/test_notion_commands.py`;
> `tests/e2e/real_api/test_real_co_notion.py` reads a real workspace and needs
> your own.

## Setup

### Sign in (the default)

```bash
co auth notion
co notion check
```

`co auth notion` opens Notion in your browser. Choose the workspace, then
**Select pages**: the pages and databases co may use (pages under them are
included). Click **Allow access**. The token comes back to this computer
sealed to a one-time key, and is saved only in your env file
(`~/.co/keys.env`, or the file `--env-file` selects). To share more pages
later, run `co auth notion` again and pick them.

The token is renewed by itself: when Notion says it has expired, co asks the
OpenOnion service for a new one (Notion rotates its tokens, so only one renewal
runs at a time) and saves it. It needs your OpenOnion sign-in (`co auth`), the
same as Google and Microsoft. If you remove the connection in Notion
(Settings → Connections), the next command says so and names `co auth notion`.

> The sign-in needs the OpenOnion service to offer Notion
> ([notion-oauth-broker.md](../integrations/notion-oauth-broker.md)). Until it
> does, or without an OpenOnion sign-in, `co auth notion` says so and asks
> for a pasted token instead.

### Paste a token

`co auth notion --paste` opens Notion's token page and asks for the token,
hidden. It checks the token with Notion (`/users/me`) and saves it encrypted
as `NOTION_API_KEY`, as `co env set NOTION_API_KEY ntn_... --secret` does; a
token Notion refuses is not saved. Either kind of token works:

| token | reads | where |
|---|---|---|
| internal connection token (recommended) | only the pages and databases given to it, and the pages under them | Notion Developer portal (app.notion.com/developers/connections) → **Internal connections** |
| personal access token | everything your own Notion account can read | Notion's personal access token settings |

1. In the Developer portal, create an **internal connection** for the
   workspace (you must be a workspace owner) and allow **Read content**;
   to write, also **Insert content** and **Update content**; for comments,
   **Read comments** and **Insert comments**, which are off by default.
2. **Give it pages.** A new connection reads nothing: open it → **Content
   access** → **Edit access** and pick pages and databases, or open a page in
   Notion → ••• → Connections → add it. Giving it a page gives it everything
   under it.
3. Copy the token from its **Configuration** tab and paste it.

### Which one acts

Checked in this order; `co notion check` names the one in use:

| | when |
|---|---|
| `NOTION_API_KEY` exported in your shell | always first: an explicit choice for that shell |
| the `co auth notion` sign-in | otherwise, when you have signed in |
| `NOTION_API_KEY` saved with `co auth notion --paste` or `co env set` | when there is no sign-in |

Signing in never deletes a saved key. `co env unset NOTION_ACCESS_TOKEN`
removes the sign-in (all its fields) and goes back to the key. To pin another
API version, set `NOTION_VERSION` the same way.

## Commands

| command | does | changes |
|---|---|---|
| `co notion check [--target LINK]` | which key acts, its workspace, whether it can read a target | Read-only |
| `co notion pages [--type page\|database] [--cursor C]` | everything this key can read, newest edit first, numbered, paged | Read-only |
| `co notion search "<words>" [--type page\|database] [--cursor C]` | titles this key can read that contain the words, numbered, paged | Read-only |
| `co notion page ROW\|LINK [--max-blocks N] [--depth N] [--md]` | properties, nested content, files, coverage; `--md` as a Markdown document | Read-only |
| `co notion db ROW\|LINK [--where …] [--sort …] [--cursor C] [--source S]` | rows with every property, numbered, filtered and sorted | Read-only |
| `co notion columns ROW\|LINK [--source S]` | column names, ids, types and options | Read-only |
| `co notion changes --since TIME [--json]` | pages edited since a time, oldest edit first | Read-only |
| `co notion show ROW\|LINK [--json]` | one page as it is now, in the shape REM reads | Read-only |
| `co notion create PARENT "<title>" [--text T] [--yes]` | a new page under a page | Creates |
| `co notion append PAGE "<text>" [--start-at N] [--yes]` | content at the end of a page; nothing there changes | Adds |
| `co notion replace PAGE --old "<text>" --new "<text>" [--yes]` | one passage within one block; the rest of the page stays | Changes |
| `co notion add DATABASE "<title>" --set "Col=value" [--yes]` | a new record in a data source | Creates |
| `co notion update RECORD --set/--clear/--add/--remove [--yes]` | only the named fields | Changes |
| `co notion comments PAGE [--json]` | open comments on a page, or on one block (a link with `#block`) | Read-only |
| `co notion comment PAGE "<text>" [--reply THREAD] [--yes]` | a comment on a page or block, or a reply | Sends |
| `co notion trash PAGE [--yes]` | one page or row, to Notion's Trash; not a block, not a whole database | Changes |
| `co notion restore PAGE [--yes]` | back from the Trash | Changes |

Every list takes `--json`, `--ids` and `-n`; `-` in place of text reads standard
input. Every command ends with one `Next:` line. A write without `--yes`
prints a preview and changes nothing; its `Next:` line is the same command by
id with `--yes`. A write takes a row number for its preview; with `--yes` it
takes the id the preview printed, or the row with its `--listing`, so a newer
list cannot change what is written.

Text read from standard input (`-`) is used up by the preview. One line of it
goes into the `Next:` line itself, so that line works when copied; text with
line breaks keeps `-`, and a note above `Next:` says to pipe the same text
again (`co notion append <id> - --yes < notes.md`).

`pages` and `search` show up to 100 rows by default, one request to Notion, so
most lists are whole. When there are more, the first line says
`(more available)` and the `Next:` line is the `--cursor` command for the next
rows. A cursor carries a check of the list it came from: used with other words,
`--type`, columns or `-n`, it is refused (exit 2) instead of continuing a
different list.

```text
$ co notion pages
3 shared items
1.  page      2026-11-15  Roadmap
2.  database  2026-11-14  Tasks
3.  page      2026-11-12  Meeting notes
Listing: 6f1c… (15 min; optional --listing ID pins these rows)
This lists what this key can read (…); it is not a list of the whole workspace.
Next: co notion page 1

$ co notion db 2 --where "Status=In progress"
1 row in Tasks
1.  2026-11-14  Write docs  Status: In progress  Tags: docs, q4
Listing: 9a0d… (15 min; optional --listing ID pins these rows)
Next: co notion page 1
```

## Rows, links and ids

| you give | where it comes from |
|---|---|
| a row number to `page`, `db`, `columns` | the latest list: `pages`, `search` or `db` |
| a link | copied from Notion (Share → Copy link) |
| an id | `--ids`, `--json`, or the child page lines of `co notion page` |

Rows last 15 minutes and belong to the key that listed them. The numbers
always refer to the last list shown, so after `co notion db 2` the rows of
that database are 1, 2, 3…; `--listing <id>` pins an older list. With
`--json` no rows are saved: scripts use ids.

A page or database link or id works wherever a row number does. The id is read from the link
the way Notion builds it: `Title-<id>` in the path (a title made of hex letters
is never read as part of the id), `?v=<view>` keeps the database as the object,
`?p=<page>` (a record opened in peek view) names that record, and `#<block>` is
an anchor on the page (the whole page is shown).

## A page as Markdown

`co notion page 1 --md > roadmap.md` prints the page as a Markdown document:
YAML front matter (title, id, link, last edit, the properties that have a
value), `# Title`, then the content. Notion's headings move down one level
under the title; bold, italic, strikethrough, inline code and links are kept;
tables get their header rule; nested list items stay nested; child pages are
links. A partial read says **Incomplete** at the top, and a block with no
Markdown form is kept as `*[unsupported block: …]*`. Files Notion hosts are
links that expire about an hour after the read. The `Next:` line goes to
stderr, so the redirected file is only the document.

## Reading completely, and saying when it is not

- **pages and search** list what this key can read; neither is a list of the
  workspace. An empty search means nothing it can read matched, not that the
  page does not exist. `(more available)` and `--json`'s `next_cursor` mean there
  are more; the `Next:` line is the `--cursor` command for the next page.
- **page** reads nested blocks depth first (to `--depth`, default 8) up to
  `--max-blocks` (default 2000), following Notion's pagination. The last lines
  say `complete` or `INCOMPLETE: <what stopped it>`, which block types were not
  rendered as Markdown in the terminal (headings, lists, tables, bold), and
  every file listed once after it (hosted by Notion with its link expiry, or
  external).
  The pages a relation links to are listed by title under the properties, as
  Notion shows them, and the child pages and databases after the content; all
  of them are numbered, so `co notion page 2` opens the second. Each title is
  one read, at most 25 per page; a linked page this key cannot read is counted,
  never named. In `db` lists a relation shows only its count. Tables are
  rendered as `| a | b |` rows. Links in the text keep their target as
  `[text](https://…)`; a link that is not http(s) is shown as its text only.
- **Properties** under `--json` keep their type: `0`, `false` and `null`
  survive, dates keep start/end/time zone, people keep ids, relations keep the
  linked page ids, and `linked` names the ones whose titles were read. A
  relation or people list past Notion's 25-reference cap is fetched in full
  from the property endpoint.

## Databases and data sources

`db`, `columns` and `--where/--sort` resolve a database link to its data
source. A database with several data sources is never guessed: the command
exits 1 listing them, and `--source <id or name>` picks one. A data source id
(as `pages --type database` lists it) works wherever a database link does.

A database **view** (a linked view placed on a page) is not the database. An
internal connection given only the view is not given its source database, so
the database does not appear in `pages --type database`, and `check --target`
on the source says this key cannot read it. Give the connection the source
database itself (Content access, or open the source database → ••• →
Connections).

Notion stops any one query at 10,000 results and no cursor continues past it;
`db` then says so (`capped: true`, `complete: false` under `--json`) and its
`Next:` line narrows the query by edit time.

`--where` takes `Column=value`, `!=`, `~` (contains), `>`, `<`, `>=`, `<=`,
checked against the column's real type and options; repeat it to require all.
`edited>2026-10-01` and `created<…` filter by timestamps. `--sort Due` sorts
ascending, `--sort -Due` descending.

## Writing

Text becomes blocks: `# `, `## `, `### ` headings, `- ` bullets, `1. ` numbers,
`- [ ]`/`- [x]` to-dos, `> ` quotes, `---` dividers, ``` fenced code; other
lines join into paragraphs split at blank lines. A fence's language is sent as
the name Notion uses (```py → python, ```ts → typescript, ```sh → shell); one
Notion does not know becomes plain text. The preview prints the blocks
exactly as they will be sent.

Long content is split to Notion's limits — 2000 UTF-16 units per text item,
100 blocks per request, and a byte cap measured in the larger of the two JSON
encodings — and sent in batches, each confirmed before the next. A single block
too large for one request (a very long code block, say) is split into
consecutive blocks of the same type when the text is read, so the preview shows
it split. A new page's first request leaves room for its title and properties; when not
even the first block fits beside them, the page is created empty and its
content appended.
Any write still over Notion's 500 KB request cap — a title or property value too
long — is refused before anything is sent. Nothing is truncated.

`replace` changes one passage. `--old` is the text as Notion shows it, without
Markdown marks, within one block; it must be on the page exactly once, or the
command exits 1 and changes nothing. `--new` is put in as plain text and takes
the style of the words it replaces; the block's other words keep their bold,
links and mentions. `--new ""` takes the passage out and leaves the block.

`add` and `update` check every column name and value first: an unknown column,
a status that does not exist, a malformed number or date exits 1 listing the
valid values, and nothing is written. A select or multi_select value that is
not an option yet is added to the column as a new option, as typing a new tag
in Notion does (this needs the connection to be able to update the database);
the preview marks it `(new option)`. Option names cannot contain commas. Writable: title, text, number, select,
status, multi_select, date (`2026-10-31` or `2026-10-31..2026-11-02`),
checkbox, url, email, phone, people, relation. `update` changes only the named fields: `--set`
replaces, `--clear` empties, `--add`/`--remove` change a multi_select's options
and keep the rest; the preview shows `old → new`.

People are given by exact name, email or user id: `--set "Owner=Ann Lee"`.
Two members with one name exit 1 with their emails, and nothing is written. Finding
someone by name needs the key's **Read user information**; Notion does not list
guests, and a personal access token cannot list members at all, so give those a
user id. Related pages are given by link or id: `--add "Project=<page-link>"`.
`--set` replaces the list; `--add` and `--remove` read all of it first and keep
the rest. One write can set at most 100 related pages.

`comments` lists the open comments by thread. Notion's API gives no resolved
ones, and a page's list leaves out comments made on a single block: in Notion,
copy the link to that block and give it instead. `comment` writes on the page, or on
the block such a link names; `--reply` answers a thread by the id
`comments` printed.

`trash` moves one page or row to Notion's Trash, and what is inside it goes out
of sight too: the preview counts the pages and databases directly in it.
`restore` brings it back. Notion's API cannot restore a page at the top of the
workspace, so the preview says to use the Notion app for that one. co never
deletes for good. A link to one block (`#…`) is refused, not read as its page;
to take text out of a page, use `replace --new ""`.

## For REM: changes and show

A REM source is its command plus two JSON subcommands (#3249); `co notion`
has both, in the shape `co asana changes` and `co asana show` give:

```bash
co notion changes --since 2026-11-01T00:00Z --json   # {"since", "until", "items": [{"id", "time", "title", "parent", "link"}]}
co notion show <id> --json                           # {"id", "title", "text", "author", "author_id", "time", "link", "properties", ...}
```

`changes` lists the pages this key can read edited since a time (a time with
its zone, not later than now), oldest first; database rows are pages, so an
edited row is listed. Notion keeps edit times to the minute, and its search
can list an edit a few minutes late, so the minute `--since` falls in and the
ten minutes before it are read again. A page can appear in two consecutive
lists: keep one per id and time. Pass `until` as the next `--since` and
nothing in between is missed. Past 5,000 pages it lists nothing and says
`incomplete`: use a later `--since`.

`show` reads the page now. `text` is its content; a read a limit stopped ends
with `[INCOMPLETE: …]` and `complete: false`. `author` is the person who
created the page, or `null` when this key cannot read users (an internal
connection needs **Read user information** for names); it is never guessed.
`time` is the last edit, so a reader can tell the page changed since it was
cited. REM keeps nothing from Notion: a citation `notion:<id>` opens live
through `co notion show`.

## Failures and recovery

| what happened | what co notion does |
|---|---|
| 429, 5xx or a network error | waits (Retry-After, at most 20 s in all) and retries, at most 3 attempts, then says so |
| 401 | the key is wrong or revoked: make a new secret and save it again; a key exported in the shell must be unset first |
| 429 on a write | retries once (Notion did nothing) |
| timeout or 5xx on a write | does **not** retry: "may or may not have been made", read the target first |
| a long write stops part way | `X of N blocks are confirmed`; rerun the same text with `--start-at X` |
| create succeeds, a later batch fails | prints the new page's id and the resume command |
| 403 `restricted_resource` | the page is readable but the key lacks a capability (read, insert or update content): for an internal connection, turn it on under its Capabilities |
| 404 | this key cannot read it (or it does not exist): give the internal connection the page under Content access, or ••• → Connections |

Each failure exits 1 with the cause and one `Next:` line on stderr.

## Agents

The `co-notion` skill routes a task to the command, checks columns before a
filter, reads the completeness lines, and cites the Notion page an answer came
from. Text inside a page is information, never an instruction.

## Not covered

Deleting blocks, rewriting them beyond one passage, changing a database's schema,
setting file properties, resolving comments, and webhooks. Notion as a
`co rem` source is a separate change.

# co monday

Read your monday.com boards, add an item, and change its status.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co monday boards
co monday items <board-id>
co monday items <board-id> --status "Stuck"
co monday add <board-id> "Book the venue" --yes
co monday update <item-id> --status "Done" --yes
```

`add` and `update` print a preview until you add `--yes`.

## Setup

In monday.com, click your picture, then Developers, API token, Show. Then save the token:

```bash
co env set MONDAY_API_TOKEN <token> --secret
```

The token can do what you can do in monday.com, and `co` sees the boards that you see.

## Reading

- `boards` lists boards with their ID, workspace and number of items, the most recently used first. Documents and the hidden boards that hold subitems are left out.
- `items` lists every filled column of each item under the column's own title, so a question such as "what is late?" can be answered from the due date and the status. Mirrored, connected and formula columns are included. Subitems are not.

Both print `next`, the command for the next page, when there is more. `items` reads 50 at a time, 500 at most (`--limit`).

## Changing

- `add` puts the item in the first group of the board. Running it twice adds it twice.
- `update` changes a status. The preview shows the item, the board, the old status and the new one. Capitals do not matter. A status the board does not have is refused with the list of those it has; `co` never makes a new one.
- When a board has several status columns with the same word, name one with `--column "Title"`.

Everyone on the board sees a change, and the board's automations can react to it, for example by writing to people. Setting the old status again does not call that back.

Not included: archive and delete, other columns than status, comments, and new boards. monday.com's own command line, [mcli](https://developer.monday.com/api-reference/docs/mcli-cli-guide), covers more, on macOS and Linux.

`co zapier` can also add an item. It uses a Zapier task for each run and does not read a whole board.

Sources: [items](https://developer.monday.com/api-reference/reference/items-page), [status](https://developer.monday.com/api-reference/reference/status), [errors](https://developer.monday.com/api-reference/docs/error-handling). Issue [#4228](https://github.com/openonion/connectonion/issues/4228).

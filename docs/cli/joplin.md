# co joplin

Search the notes in Joplin on your computer, read one, and add one.

**Experimental:** if something fails, email aaron@openonion.ai or open a [GitHub issue](https://github.com/openonion/connectonion/issues) with the command and what it printed.

```bash
co joplin search "tax"
co joplin search 'notebook:"Tax 2026" tag:receipt'      # Joplin's own search syntax
co joplin show c8fbe1aa924b42cf97568de7de3554ed
co joplin add "Meeting" --file ./notes.md               # a preview
co joplin add "Meeting" --file ./notes.md --notebook Work --yes
```

## Setup

1. Open Joplin on this computer. It has to stay open.
2. In its Options, Web Clipper, press "Enable Web Clipper Service".
3. Copy the token from the same page, once:

```bash
co env set JOPLIN_TOKEN <token> --secret
```

With Joplin's terminal program, type `:server start` in it. `joplin config api.token` prints the token.

Nothing leaves the computer: `co` talks to the Joplin program itself, at 127.0.0.1.

## What each command prints

- `search`: for each note its ID, title, notebook, last change, and the line that matched. Several words must all be in one note.
- `show`: the note's title, notebook, tags, dates and text in Markdown. A note in the trash has `"in_trash": true`.
- `add`: a preview, and with `--yes` the new note's ID and notebook. Without `--notebook` Joplin picks the notebook. `--file -` reads the text from stdin.

## How it searches

Joplin keeps an index of whole words. A search for `quart` finds nothing there when the note says "Quarterly", and a note needs about ten seconds to get in. So `co` also asks for Joplin's plain search, which reads the notes themselves and finds parts of words, and prints both results without repeats. A search in Joplin's own syntax, with `:`, quotes, `*` or `/`, goes to Joplin as you typed it.

## Limits

- No changing or deleting of notes. Do that in Joplin.
- Attached pictures and files are not fetched. Their links stay in the text.
- A note that is still encrypted on this computer cannot be read until you enter the master password in Joplin.

Sources: [Joplin Data API](https://joplinapp.org/help/api/references/rest_api/), [search syntax](https://joplinapp.org/help/apps/search/). Issue: [#4219](https://github.com/openonion/connectonion/issues/4219).

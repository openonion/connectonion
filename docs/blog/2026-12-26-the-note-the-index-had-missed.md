# The note the index had missed

*2026-12-26*

`co` could already search Obsidian, Notion and OneNote. People who keep their notes in Joplin had nothing, although Joplin answers other programs on the same computer and has a page that documents how.

We installed Joplin's own terminal program, wrote a note called "GST return" and searched for `gst`. The answer was an empty list.

An agent reading that would tell you the note does not exist. It did. Joplin's search looks in an index of words, and the terminal program had not built one while it was only answering requests. With its window open the index appeared, about ten seconds after a note changed. "GST return" was still missing from it, because it had been written before.

The index has a second habit. It holds whole words. `quart` does not find "Quarterly".

Joplin has another search for this. Put a slash in front of the words and it reads the notes themselves. So `co joplin search` asks twice and merges the answers:

```bash
co joplin search "quart"
```

```json
{"notes": [{"title": "GST return", "notebook": "Tax 2026", "line": "Quarterly GST is due on 28 February. Keep the *receipts*.", ...}]}
```

Adding a note had a trap as well. We sent one with a notebook ID that does not exist. Joplin accepted it, and the note belonged to no notebook. `co joplin add` looks the notebook up by its name first, and lists the real ones when it is not there.

`co joplin` is experimental. If it says there is no such note and you can see it, write to aaron@openonion.ai with the words you searched for.

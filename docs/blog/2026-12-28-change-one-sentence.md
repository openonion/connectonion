# Change one sentence

`co notion` could create a page and add to the end of one. If a page said "Due Friday" and the date moved, an agent could only write "Correction: due Monday" at the bottom.

```bash
co notion replace <page-link> --old "Due Friday" --new "Due Monday"
```

It prints the sentence as it is and as it would be, and changes Notion when you add `--yes`. The text must be on the page exactly once. If it is there twice, the command says so and changes nothing, because guessing which one you meant would be worse.

Notion stores a line as pieces: plain words, a bold word, a link, somebody's name. Sending the line back as plain text would have been simpler, and it would have dropped the bold, the link and the mention. So only the piece that holds the old words changes. The others go back as they came.

This was tested against a stand-in Notion that keeps pages in memory, not on a real workspace yet.

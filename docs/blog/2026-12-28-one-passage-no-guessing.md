# One passage, no guessing

`co obsidian` could make a note and add to the end of one. It could not change what a note already said. If a plan said "Due Friday" and the date moved to Monday, the best an agent could do was add a second line that disagreed with the first.

```bash
co obsidian replace Course/Plan.md --folder Course --old "Due Friday" --content "Due Monday"
```

The danger with an edit like this is changing the wrong place. So the old text has to occur exactly once. If it is not in the note, or is there twice, nothing happens and the message asks for more of the line. There is no "replace all" and no "closest match".

Like the other two writes, it shows a preview first and prints the command that saves it. That command carries a code made from the note as it was, the old text and the new text. Change any of them and the code no longer fits.

One limit comes from that printed command. The old text must sit within a single line, without tabs, because the command has to survive being copied from a terminal. The new text can be as many lines as you like: pipe it in, once for the preview and once to save.

Everything outside the passage stays as it was, byte for byte, including Windows line endings and the properties at the top.

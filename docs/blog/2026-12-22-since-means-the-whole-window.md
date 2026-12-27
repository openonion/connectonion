# `--since` means the whole window

`co gmail inbox --since 7d` says in its help that it lists everything in the window. It printed ten mails. `-n` defaulted to 10, and that default still applied with `--since`, so the walk stopped after the ten newest and the rest of the week never showed up. `co outlook inbox --since 7d` did the same, unless you also named a folder or a mailbox. The only sign was a yellow line on stderr saying "there are more".

Now `-n` has no default when you give `--since`. No `-n` means the whole window. Give `-n` and it still caps the window, keeping the newest, as before. Without `--since`, nothing changed: the inbox is still the newest 10.

While fixing that, we found a quieter version of the same bug. A window is fetched a week at a time, and one provider call returns at most 200 mails. A week with 300 came back as its newest 200, and the walk moved on to the week before. Nothing said so. Now an answer that comes back full is taken to mean there is more, so that span is split in half and both halves are asked again. A window is whole even in a busy week.

There are two limits, and the help now names them. A numbered list holds 500 rows, because the listing that lets `co gmail read 3` find row 3 keeps 500 ids. A bigger window is refused before all of it is fetched, and the message says what to do: `--json`, `-n 500`, or a shorter `--since`. Gmail's `--json` envelope pages 500 at a time, and `data.next_cursor` gets the next page. Outlook's `--json` returns the whole window as one array.

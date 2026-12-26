# A status called 2023

*2026-12-26*

"Move the venue to Done" is one sentence for a person and one request for monday.com. The request takes the item, the column, and a piece of text with the new status. Sending the word as the agent typed it looks enough.

monday.com's documentation has a warning about that text. It can be a label or the number that stands for a label, and for a label made of digits, such as "2023", it says to always use the number. So `co monday update` reads the board's labels first, finds the one you mean, and sends its number.

Reading the labels first paid for itself twice more. The preview can show the old status beside the new one:

```json
{"column": "Status", "from": "Stuck", "to": "Done"}
```

And a word the board does not have gets an answer that an agent can act on:

```
No status is called Late. Next: use one of these. Status: Working on it, Done, Stuck
```

The plan had been to wrap monday.com's own command line, mcli. It comes ready-made for macOS and Linux, with a login of its own. The four commands here need six short requests, so `co monday` sends them itself with one saved token, on Windows too.

mcli still helped. Its source holds monday.com's full API description. We put a small board behind that description and ran every command against it, so a field that does not exist would have failed there.

One more line in the documentation changed the output: a mirrored column, which shows a value from another board, answers null as text. The words are in a different field, and `co monday items` reads that one.

`co monday` is experimental. If it gets something wrong, write to aaron@openonion.ai with the command and what it printed.

# The draft that stopped 26 turns

The investigation counter said 12 out of 12. A few lines above it, REM reported 25 consecutive failures. Both counts were right. The investigations had finished earlier in the night. At three in the morning, REM started failing while it was deciding what to do next. The first run the following evening made it 26.

The error asked for a Markdown page. The name it printed was a string of 32 hexadecimal characters. I looked for a draft with that ID and found one.

When REM sets work aside, it saves a reason. For a person, the record might be `people/rowan.md`. For an email reply, the same field carries a draft ID. The page retry queue had inherited both. It checked whether each page still existed before offering any work. Asking that question about a draft stopped the whole queue.

I replayed just that check against the 112 entries due for retry. Two were draft IDs. Of the 110 page paths left, 109 pointed to files. The missing page was fine. REM already knew how to skip a page that had gone away.

Deleting the two entries would have made that night hard to explain later. Instead, the queue now checks the name against the same rules the notebook uses before admitting a retry. The old entries still tell us what happened to those drafts. Tomorrow's investigation can get on with reading its first page.

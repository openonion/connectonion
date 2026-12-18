# The calendar that stopped on the twenty-second

Agenda had been empty since 22 November, and nobody had touched a calendar setting. The week's
reads all reported success. `calendar.json` was there, valid JSON, nine events in it — the same nine
events, for seven days.

The cause was a cache with no expiry. `calendar_round(native=True)` reads the calendar once and
saves the block into the round cursor so the rest of the night's tasks can share it; that cursor
outlives midnight. Nothing in it said *which day* the block was for, so the first block a round ever
saved was served every night after it. `save_upcoming` was never called again, the file was never
rewritten, and the freeze was perfectly silent: every read succeeded, from the cache.

The fix is a date on the block. A block is today's only while the day it was read for is today, so
the same day still reuses it — one read per day, not one per task — and another day reads again
through `save_upcoming`, which keeps the events and records the errors when a provider fails. A
block written by an older `co` carries no stamp, so it is read once more rather than trusted
forever; that is the only safe assumption about data that predates the field.

The regression test is written from the symptom, not from the function: a cursor holding 22
November's block, one native round on the 29th must call both providers and rewrite the file with
today's `read_at`, and a second round that same day must not read again. On the code before this
branch it fails with `[] == ['google', 'microsoft']` — it never reached a provider. The failed-read
case is covered too: the same path must reach `save_upcoming`'s "keep the events, record the
errors" branch rather than serve a stale block or drop what it had.

What this teaches is that a cache needs a witness for the thing it is standing in for. This one
remembered the data and forgot the day, and the day was the whole point.

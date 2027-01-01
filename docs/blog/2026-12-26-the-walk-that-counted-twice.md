# The walk that counted twice

*2026-12-26*

"How did I train and sleep this week?" An iPhone knows. A computer cannot ask it, but the Health app exports everything as one file, so `co health` reads that file.

A watch and a phone record the same walk, and the export holds both. We made up 1,200 days of walks, recorded each one the way two devices would, and added every record. The total was 56% too high. `co health` counts one device at a time: the one that recorded the most that day goes first, and another device's record counts only where nothing overlaps it. On the same days that came within 0.02% of the steps we had invented, and the worst single day was 1.2% off.

Then we opened exports that open source projects publish for their own tests.

Two of them stopped the import. They have a stray `>` in the format description at the top, and the project added them as examples of malformed exports. A strict XML reader gives up there. `co health` now starts reading below that part.

The dates were the bigger surprise. A record from 30 November 2021 said `+0200`. The same file names Europe/Paris as the phone's zone, and Paris is at `+0100` in November. The export writes every date with the offset of the day it was made, here a day in May. We counted days by the text and then by the zone: 320 steps moved from 2 December to 1 December. So days follow the zone that the export names.

A made-up export of 630 MB with 1.4 million records imports in about 10 seconds and needs about 100 MB of memory.

`co health` is experimental. If a number differs from your Health app, write to aaron@openonion.ai with the command and both numbers.

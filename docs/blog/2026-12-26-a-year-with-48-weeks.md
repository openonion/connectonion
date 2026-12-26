# A year with 48 weeks

*2026-12-26*

You hear a bird, record it, and want its name. The BirdNET team has a model for that, and it runs on an ordinary computer. A second model of theirs knows which species to expect at a place in a given week, so a cardinal is not suggested in Sydney.

Our plan for `co birds` had this line in it:

```bash
co birds name morning.wav --place Sydney --week 52
```

We asked the place model for week 52. It refused. Its weeks go from 1 to 48, four to every month, so 26 December is week 48.

That refusal was lucky. Most calendar weeks are numbers the model accepts, and it takes them for another time of the year. 15 October is week 42 in a calendar and week 39 for the model. We asked it both for Ithaca, New York. The right week expects 253 species. The wrong one expects 209 and leaves out 59 of the 253, among them the American Woodcock, the Brown Thrasher and the Common Yellowthroat. Nothing in the answer hints at a mistake. A woodcock on your recording would simply never be named.

So the option is gone, and the command takes the day:

```bash
co birds name morning.m4a --lat -33.87 --lon 151.21 --date 2026-12-26
```

The file name changed too. Phones save voice memos as `.m4a`, which the model's own library cannot open, so FFmpeg reads every file first.

`co birds listen` does the same at the microphone. It keeps no sound unless you ask, and drops a clip when it recognises a voice in it.

`co birds` is experimental. If it names a bird that cannot be there, write to aaron@openonion.ai with the place, the day and the name.

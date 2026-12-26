# Where a sentence really ends

*2026-12-26*

An agent reads the transcript of an hour-long podcast and finds the ten minutes you asked about. You want to hear them on a walk. Cutting a sound file is one FFmpeg command, once you know where to cut.

A published transcript is a list of captions, each with a start and an end. So the edge of a caption looked like a good place. We checked the 560 transcripts that Talk Python publishes. They hold 603,562 captions, and 23% of them do not end with a full stop or a question mark. Other shows break lines by length alone.

To measure it we had one of those transcripts read aloud by a speech program, 63 minutes with a known pause after each of its 686 sentences, and wrapped the captions at 45 letters. Then we picked 150 moments at random and counted how many cuts fell inside a real pause:

| where the cut goes | in a pause |
|---|---|
| the exact moment asked for | 20 |
| the nearest caption edge | 11 |
| the edge of the sentence, estimated from its place in the caption | 144 |
| that estimate, then the quietest 0.4 seconds near it | 150 |

The nearest caption edge did worse than not trying. `co podcast cut` uses the last row. Recorded people talk over each other and leave shorter gaps, so expect less from a lively show.

```bash
co podcast transcript 3fa21c07 --search "code review"
co podcast cut 3fa21c07 --from 12:40 --to 22:10 --out walk.mp3
```

The same files taught us one more thing. 541 of the 560 name no speaker. An agent will happily write "the guest said", so the command now tells it that nobody is named.

`co podcast` is experimental. If a cut starts in the middle of a word, write to aaron@openonion.ai with the show and the time.

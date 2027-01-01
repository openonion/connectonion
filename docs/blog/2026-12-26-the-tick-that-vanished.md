# The tick that vanished

*2026-12-26*

TRMNL is an e-ink screen for a desk or a wall. An agent can leave one thing there: the plan for today, or a build that failed. Its webhook takes any JSON and a small template draws it, so `co trmnl show` looked like a single request.

TRMNL publishes its preview server, `trmnlp`, and the design system its screens are drawn with. We ran both, posted notes to them and looked at the pictures.

The first note was a test result, `tests: ✅ 412 ❌ 3`. The picture said `tests:   412 ✕ 3`. Emoji are drawn in colour, and turning the picture into black and white made the green tick as white as the paper. The red cross stayed. A green circle was gone and a red one had become a black dot. A plain `✓` came through well.

The second note was a day with sixteen lines. The server answered 200. The template centred the text, so the picture began in the middle of line 3 and ended in the middle of line 14. The start of the day was missing, and nothing said so.

Both notes were accepted, and the sender would never have known. So `co trmnl` checks before it sends. It refuses emoji and names the ones it found, and it refuses more than about 9 rows of 54 characters. The template now starts at the top.

```bash
co trmnl show "Build failed on main" --title CI --yes
```

Every note also carries the time it was written, because paper that keeps its picture without power will happily show yesterday.

`co trmnl` is experimental. If a note looks wrong on your screen, write to aaron@openonion.ai with the note and a photo.

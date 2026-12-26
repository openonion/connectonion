# The greeting the pen left out

*2026-12-26*

`co plotter` gives an agent a pen. It hands an SVG to an AxiDraw, a machine that draws on real paper, and it works through `axicli`, the maker's own program. The first file we gave it was a card: a frame, a circle, and the word Hello.

`axicli` can simulate a drawing with no machine attached. It said 14 seconds and 0.614 metres of ink, and exited with 0. Below that stood a note. The word was plain text, and a pen only follows lines, so the card would come out without its greeting.

The second file had a line that ran off the edge of the page. This time there was no note at all. `axicli` cut the line at the edge and gave a time for what was left.

On a screen you would see both and fix them. With ink, you find out after the paper is spent. So `co plotter check` asks twice, once as usual and once with the cut at the page edge switched off. When the second answer has more ink, some lines were lost, and it says so:

```json
{"page_mm": [100.0, 80.0], "time": "5.161 Seconds", "ink_m": 0.12,
 "problems": ["Some lines lie outside the page and will not be drawn."]}
```

`draw` shows the same list before it moves.

Drawings are slow, and commands get cut off. We killed `co plotter draw` in the middle of the card. The maker's program had been started in a session of its own, so the drawing went on, `co plotter pause` from another terminal lifted the pen, and `co plotter resume` finished the circle.

`co plotter` is experimental. If your drawing comes out wrong, write to aaron@openonion.ai with the file and the command.

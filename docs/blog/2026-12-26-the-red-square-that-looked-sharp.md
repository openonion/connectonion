# The red square that looked sharp

*2026-12-26*

A holiday leaves two hundred photos on a phone, and most of them stay there. The book fails at the first step: choosing forty.

`co photobook pick` makes a first choice. It measures how sharp each photo is and drops the blurred ones. It keeps one of several pictures of the same scene, and spreads the rest over the days.

We built a test holiday from camera sample photos: 194 pictures of 54 scenes, with bursts of the same view and 45 blurred copies. The first version found 6 of the 45. The other 39 went out only because each had a sharp sister beside it, so the result looked perfect: no blurred photo among the chosen forty.

A test gave it away. It drew a picture, blurred it beyond recognition, and `pick` still kept it. We measured a plain red square, which has nothing sharp in it at all. It scored a quarter of what the sharp test picture scored.

The cause was one pixel wide. The filter that finds edges leaves the outermost row of pixels as it was, and that thin frame counted as contrast. Without the frame the red square scores nearly nothing, and the test finds all 45.

```bash
co photobook pick ./japan --count 40 --out picks
co photobook layout picks --title "Japan 2026" --out book.pdf
```

`pick` also saves two overview pictures, one of the chosen photos and one of the rest, because a blurred photo can still be the one that matters.

`layout` makes the file a printer asks for: 42 single pages at 300 dots per inch, the cover first. That took 11 seconds.

`co photobook` is experimental. If your book comes out wrong, write to aaron@openonion.ai.

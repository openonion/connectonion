# The row that swapped its buttons

The owner walked through his own notebook in the reader and filed four issues in an afternoon. The first one began with a row. In the list of things waiting for him, each row showed who it was from and how old it was. When he moved the pointer to it, those disappeared, two buttons took their place, a checkbox appeared, and a line of quoted text opened underneath, so the row grew and every row below it moved down. The thing he had been reaching for was no longer where it had been.

We had built that on purpose. A resting row was meant to be quiet, and hover was meant to reveal more. Each piece looked reasonable alone: hide the chip to make room, show the actions, open the quote. Together they made a control that changed under the hand. The rule we took from it is short: hover may add to a row, in space the row already keeps, and it may never remove or replace anything or change the row's height. The two actions now have a reserved place beside the age and simply become visible.

The quote was the part that would not fit the rule. It was what changed the height, and showing it always would have made every row three lines tall. We took it out of the row and left it in the detail, and said so in the pull request rather than calling the row finished.

The same walk found that the page was not white. Every card sat on a cool grey-blue, and the cards had no shadow at all: they were visible only because the page behind them was tinted. The owner wanted white on white. That cannot be done by changing one colour, because on a white page a white card with no shadow is not there. So the page went to near pure white and the three elevation steps gained a contact shadow and a soft layer, and the lists came back.

That change has a cost we could measure only in part. Anything else that had relied on the tint to be seen is now on white too, and we looked at five pages, not all of them. Small surfaces drawn in the inset colour, which used to blend into the page, now read as chips. The three other skins inherit the shadows and were not captured again. The strengths were chosen by eye.

Three more fixes shipped beside it, each on its own branch and each tested on its own: the Principles place, the Sessions list and the Public only level. This candidate is the first time the four run together.

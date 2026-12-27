# The space below an avatar

On a phone, a task about receipts ended just as we reached the part about who owed what. The preview had two lines. Both ran out early.

We checked the padding first. Zero. The old hover actions had already given their space back. Yet on a 390 pixel screen the sentence still had only 266 pixels to work with.

The clue was the circle beside the task. It sat halfway between the sender and the sentence. The circle and the sender’s initials each occupied two rows of the grid. Every line of text had to wait for both of them.

Shrinking the circle would buy a few pixels at the cost of a harder tap. Instead we lined it up with the sender, left its 44 pixel target intact and let the sentence start under the initials. Keeping the area below the circle clear still gives the eye a straight path down the list.

The same preview now gets 300 pixels. At 320 pixels the gain was also 34 pixels. At desktop width the line stayed exactly where it was. Long sentences can still trail off, but the reader gets a few more words before deciding to open one.

[Before](../images/rem-narrow/before.png) and [after](../images/rem-narrow/after.png) show the same sample inbox.

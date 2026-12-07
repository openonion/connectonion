# What a reader skin should control

The first Porcelain mock-up gave the nightly trace a dark surface and left the
rest of the notebook close to white. That held up in the reader. The problems
appeared when we took the same notebook through a phone, a tablet-sized window
and a desktop window. Thursday's temperature sat over Friday in the weekly
calendar. A phone cut “Unfinished” in the middle of the word. Opening an empty
People directory moved its title two hundred pixels.

We could have made exceptions in the Porcelain stylesheet. All four skins
would then need the same corrections again. We kept the page geometry and
interaction rules in shared components. A skin takes care of the colour roles,
the shape of a control and how one surface reads against another. The directory
frame sets one title edge. A table can use its full width while a short list
keeps a narrower body on that same edge.

One of the most consequential changes took no colour at all. A remote notebook
began with labelled passages hidden but the private sections still visible.
The menu used the same “Public only” words after a person explicitly chose to
close those sections. We gave the two scopes separate labels and put the
current one on the phone's top bar. A reader can now see which view is active
before sharing their screen.

Larger text and touch targets use space. On the narrow skills table the sort
heading can wrap within its column, and the search line moves to a second row
when necessary. The board and session filters each get two rows on a phone.
The night summary stays at the top of Today, with a visible boundary in dark
mode and a stronger count leading into the work underneath.

We checked the reply, calendar, sessions and empty-directory cases with
fictional data at several widths. The checks include a reply with an unanswered
question and a simulated refusal that keeps the draft. We would revisit the
shared geometry if ordinary long names or translated actions routinely needed
per-skin layout exceptions. The [candidate notes](../releases/1.9.7rc45.md) record
what changed and the [reader guide](../cli/rem-visual-system.md) records the rules.

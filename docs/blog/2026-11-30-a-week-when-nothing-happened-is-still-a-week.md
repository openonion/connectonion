# A week when nothing happened is still a week

The Projects place in the REM reader has a timeline: one strip per project, one cell per week, darker when more happened. It had been redesigned recently, and the issue we picked up listed what the finished page should do. We expected to find most of it built, and did. So this work started as an audit: open the page on an invented notebook, and tick the issue's list against what was on the screen.

Most lines ticked. Weeks and months share one scale. Each cell says its count in words on hover and on tap. A sentence sits beside each strip. The order is stated in words.

Then we looked at a project with quiet weeks in the middle of its history. Its strip had a gap in it. Not pale cells: no cells. The strip seemed to stop and start again further on.

The cells were there. An empty week was filled with the lightest step of the scale, and the lightest step was the same colour as the page. A week in which nothing happened was drawn as nothing. That reads differently from what it means. A gap says "no data"; a quiet week is data, and often the most useful kind, since it shows when a project stalled.

An empty week now has a ring. The quiet stretch reads as weeks that passed.

The second find was in the list view. A project with no last words, or no open items, printed a dash in that column. The dash carries no information, and a column of them makes a page look broken. A row with nothing to say now prints nothing.

The audit also found two things we did not fix, and they are written in the pull request. The "Jan 2026" label is clipped to its last character at the timeline's scroll edge. And a project's record still shows "Not investigated yet" above its first sentence. The second needs a design decision, because that head is shared with other kinds of record.

Two older tests had gone stale against the main branch and asserted things the page no longer drew. They were updated to what it renders, and a new assertion requires an empty week to be visibly drawn.

The lesson is small and easy to repeat: zero on a scale needs its own mark. When the lowest value shares a colour with the background, the chart shows absence where it should show a measurement.

What ran: 896 unit tests and 23 browser tests for the timeline and the board.

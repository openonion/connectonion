# Raw material goes last

The REM reader has a rail down its left side, one line for each place in the notebook: Today, People, Organisations, Projects, Knowledge, and so on. On a short window the rail folds, and whatever does not fit moves under More. That part already worked.

The issue that sent us back to it asked for something we assumed was done: the rail should run from what you act on, through what the notebook knows, to the raw material it was built from. We opened the reader on a tall window, where everything fits, and read the rail from top to bottom as a sentence. It ended: Agent sessions, Opportunities, Works, Memory changes.

Agent sessions is the rawest thing in the notebook. It is the transcript pile the rest was distilled from. Yet two places of distilled knowledge, Opportunities and Works, came after it. The order was not designed that way. Those two places were added later, and new things get appended.

The tests had not helped, and could not have. The rail's order was pinned in a test, place by place. But a test that pins an order protects whatever order it was handed. It recorded the list as it stood, and it passed.

The change itself is small. Opportunities and Works move up into the group of what the notebook knows, after Skills. The last group is now the raw material, Memory changes and then Agent sessions, which is the last place on the rail. The phone's More sheet reads from the same list, so it follows without a second edit.

The complication was in the test, not the code. One rail test at 900 pixels began to fail now and then on a branch stacked on this one. It read the rail a moment after navigating, before the rail had redrawn for the new place. The test now waits for the rail to mark the current place before it reads anything.

What we took from it: a list that grows by appending drifts away from its own rule, and a test that records the list drifts with it. The rule itself, raw material last, now sits as a comment beside the pinned order and as a sentence in the docs, so the next place to be added has something to be checked against.

What ran: 424 unit tests for the reader and the 6 browser tests for the rail.

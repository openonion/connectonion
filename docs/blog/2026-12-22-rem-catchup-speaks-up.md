# The catchup that looked stuck

Three lines on the screen, each ending in "Deepening (round 1)…". Then nothing for an hour and a half.

The run was fine. A second command, `co rem logs`, showed it finishing investigations, abstracts and translations the whole time. The terminal just never said so. If you were watching it, the sensible thing to do was press Ctrl-C, and that throws away a turn you have already paid for.

`co rem catchup` did have a way to speak. It used it when a page started to deepen and never when one ended, and the tasks that run before the deepening said nothing at all.

Now every task gets two lines, one when it starts and one when it ends, with the page and the stage. A failed or refused task says why in the same line. They go to standard error, so `--json` output is unchanged.

That still leaves the long turn. One page can take more than an hour, and start and end lines don't help in the middle of it. So when ten minutes pass with nothing printed, catchup says what it is still working on and for how long.

The test makes a task slower than the silence we allow and waits for that line. We haven't sat through a two-hour run with a real model to watch it happen.

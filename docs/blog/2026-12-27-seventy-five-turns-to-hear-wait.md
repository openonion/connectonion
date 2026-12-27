# Seventy-five turns to hear "wait"

REM starts a Codex session every fifteen minutes at night. On one real notebook, three nights
in a row did almost nothing, and the first guess was the weekly quota. The turn records said
otherwise. There were two causes, and both of them kept themselves going.

## Told to wait, seventy-five times

When preparing a round passes its deadline five times in a row, REM holds that step for six
hours. That is sensible, but the scheduler did not know about it. Every fifteen minutes it
started Codex, Codex ran `co rem next`, and the answer was "held". That happened 75 times and
used about 980,000 fresh tokens.

The scheduler now reads the hold itself before starting anything. The morning note, the
night's figures and the calendar are still done, because none of them needs a model.

## An error only a person could clear

REM reads mail in batches and remembers how far it had read when a batch was opened. If other
work saves reading progress in the meantime, the two no longer match. The answer was an error
that said to run `co rem next --discard`. At night nobody does. The same error came back 52
times in two days.

Now only that batch is given up. The newer progress is kept, the batch's material is read again
from there, and the rest of the round goes on. `--discard` would have thrown all of it away.

A batch given up near its end may have some mail read twice. That costs a little, and it is
better than two days in which none is read.

# A test that borrowed my laptop

*2026-12-23*

`main` had been red for a day with one failing test: a long Chinese handoff was
supposed to fit in one command-line argument on Linux, and it came out at 405 KB
instead of under 120.

It passed on every developer's machine. That was the clue.

The size limit applies when Claude Code will read the handoff. The code asks two
questions to find out: who reads it, and which coding agents are installed. The
test answered the first one ("Claude Code reads it") and forgot the second. On a
laptop the second question answered itself, because Claude Code was there. On a
CI runner nothing is installed, so the code took the branch for ConnectOnion's
own model, which has no such limit.

No user could reach that state: an agent that reads the handoff is always an
installed one. The product was right and the test was describing a computer that
cannot exist. One line now says what is installed.

To see it fail locally, we ran it with an empty `PATH`. The old test failed and
the new one passed. A test that fakes half of an environment gets the other half
from whoever runs it.

The same change moves `pypdf` to 7.x for CVE-2026-150312. It is a major version,
so we read 40 PDFs from a real downloads folder with it. 36 gave their text and
three were scans, which say so. One path was cut short by our own script.

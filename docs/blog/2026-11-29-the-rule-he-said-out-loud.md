# The rule he said out loud

There is a sentence in the REM investigate skill that says: when the owner states a standing rule,
name it in your reply. It is good advice. Nothing reads replies. A native task is confined to writing
its one page ("Write one new page only"), so a rule the owner said out loud had no page to become,
and the reply that named it was read by no one.

The same shape hid a second, larger gap. Decisions were collected from session `## Decisions` and
project `## Key decisions` sections. Mail and chats do not land on session pages; they land on
**person** pages, where a choice appears as a dated `## History` line. Abstract only ever read the
session sections, so a decision made by mail was never shown to the stage that writes decisions. The
counts were low for a reason that had nothing to do with the owner.

Both fixes are about giving a stated thing somewhere to land. Person `## History` is now a captured
section — but only the lines that carry the owner's own bound quote, so a paraphrase cannot become a
decision. And Abstract may write a **stated principle** from a single captured line, instead of
waiting for three decisions to point at each other. A principle with fewer than three links is still
reviewed: exact captured words, a bound source, and the owner's authorship checked.

The hidden-memory report (#2828) came back mostly already fixed on `main`, with one real hole: a
worker confined to its task folder could not write memory at all. It now writes `memory-note.md`,
and accepting the task appends at most three lines of four hundred characters, exactly as the worker
wrote them, to `.state/memory.md` — outside the reader's page list, which is where memory belongs.

The acceptance run is honest about its own limits: 7,999 passed, 14 skipped, 3 failed, and all three
fail on `main` as well (two need `openpyxl`; one is an install test that does not touch this path).
There is no count from the owner's own notebook in this work, and the PR says so rather than
implying one.

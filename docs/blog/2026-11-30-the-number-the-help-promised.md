# The number the help promised

`co trust remove 3` was a no-op that reported success. The help for every address argument said "Row number from 'co trust list', or full 0x address" — and no resolver existed, so `3` was parsed as an identity, removed from lists that never held it, and answered with a check mark.

Nothing failed. That is the shape of the bug: the command had a story about what you could type, and the story was in the help rather than in the code. The review that found it (`co audit co trust --review`) flags exactly that class — `short_reference` — on seven pages, which is the useful part: the words and the behaviour were checkably different, and only the words were being read.

The tempting fix is the wrong one. Telling the reader to save the address in a variable first, `$addr`, makes the help pass the checker and leaves a person retyping 64 hex characters on every call. The issue rejected that, correctly: a help page that is technically true and practically useless is the same failure one layer down.

So the number works now, and three things had to be true for it to be honest:

- **The list numbers its rows, across sections.** Admins, whitelist, handoffs-only, contacts, blocklist share one counter, so `3` is one address and not one per heading. Row numbers are positional and short-lived: they describe the list as you just saw it.
- **A reference is resolved and echoed before anything is written.** `Row 3 = 0x…` prints first, then the write happens. If the reference is ambiguous — a four-character prefix that two entries share — the command lists the candidates and exits 2 instead of guessing. A typed full address passes through without the redundant echo.
- **A number past the end is refused.** `co trust remove 9` on a four-row list says there is no row 9 and how many there are, rather than removing nothing.

The e2e suite already asserted that `co trust list` shows full addresses; it now also has an entry point per handler, so the promise in the help is a test rather than a paragraph. Eight new unit tests cover numbering, resolution, ambiguity, an out-of-range row, a remove that must not store the digit, and the silent pass-through.

What this does not fix: the review still flags `short_reference` on pages outside `co trust`, and each needs the same treatment — behaviour first, then wording. The lesson generalises, which is why the fix is worth writing down: a help page is an API surface, and if it can describe a call that does nothing, it will.

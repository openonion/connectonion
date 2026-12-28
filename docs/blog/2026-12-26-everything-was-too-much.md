# Everything was too much

*2026-12-26*

`co gmail inbox --since 7d` promises everything from the last seven days. A few days ago it printed ten emails, because the usual limit of ten still applied, and we fixed that. Now it really did list everything: sent mail, drafts and archived mail too, under the title of an inbox. `co outlook inbox --since 7d` went further and showed deleted and junk mail as well.

The listing borrows a function written for `co rem`, which reads a whole mailbox on purpose, because what you sent says as much as what you received. The inbox command took that function and never said which part of the mailbox it meant. While it was at it, it dropped `--unread` without a word. `--until` with no `--since` did nothing either, so asking for mail before December showed today's.

We had all of this right in one place. `co gmail inbox --json` builds its own search, and that one says inbox and unread. The two outputs of one command disagreed, and nobody had put them side by side.

Now the command says what it wants and the function passes it on. `co rem` asks for nothing extra, so it still reads the whole mailbox. `--until` alone gives the newest mail before that date.

We checked the requests against a fake Gmail and a fake Outlook with made-up mail, and compared them with what `--json` sends.

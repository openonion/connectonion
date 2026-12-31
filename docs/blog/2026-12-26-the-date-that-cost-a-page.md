# The date that cost a page

*2026-12-26*

REM starts a person's page with a map: a few lines filled in from mail headers, such as `First contact: 2026-10-08`. Later, `co rem investigate` reads the mail itself and writes the page properly.

On one page the reading went well. It even found an older message, so the first contact was really on September 28. The new page said so, with its source, and added a line to explain:

```
- Superseded: First contact — 2026-10-08 was the date of the group invitation; an earlier one replaces it [8][6].
```

Then REM threw the whole page away. Another try cost another model run and ended the same way. On the version we tested that day it failed three times out of three.

The check that refused it exists for a good reason. A model that rewrites a page can lose a sentence nobody notices, so every cited line the page had must still be there, or be named as replaced. The model did name it. It wrote the name of the field, `First contact`, and the check wanted the old line repeated word for word.

[nikhiljangid120](https://github.com/nikhiljangid120) sent the first half of the fix from outside the team: under Facts, the field's name is enough when the new value has a source. We kept that commit as it was written and added the second half. While a page has only ever been mapped, the first investigation may correct the first contact and the company with no explanation at all, as long as the new value has a source. Those two lines were the map's best guess, and replacing guesses is what an investigation is for.

Everything else is still guarded. A new value without a source is refused, a changed email address is refused, and a private mark on the old line has to be on the new one.

**December 27 follow-up.** A correction can put the privacy mark on the explanation alone. Someone reading just the new company line would then see the employer the owner had marked private. REM now checks both lines when the explanation names the field. The new value and the explanation must each carry the old mark.

# One investigate

REM fills a page about a person with a command called `investigate`. Over the autumn it grew three neighbours. `enrich` followed the links and attachments a page had not followed yet. `muse` asked twenty questions about a page and studied five. `deepen` picked the pages with much activity and little detail and ran the other two on them.

Each name made sense on the day we added it. An agent reads them all at once, though, and has to work out that four commands do one thing to a page, only further and further. In November we had already decided that `enrich` belonged inside `investigate`. The help page still listed it beside the others.

Now there is one command. `co rem investigate person "Mara Ostrowski"` writes the page or adds what is new. `--enrich` goes on to its leads, and `--insights` goes on to think it through. `co rem investigate all --deepen` does both on the pages that need it most, which is what the night runs anyway.

The old names work. They say the new spelling once, and they left the help page, together with three help pages of their own. What an agent needs from those now stands in one place.

One thing turned up while we joined them. If the first step added something to a page and a later step failed, REM kept what was added but forgot what the page was before, so `--undo` had nothing to go back to. With three steps in one command that would have happened more often. Undo is now recorded either way, and there is a test that fails a step on purpose.

`--deepen` refuses to be combined with the other steps. It does them already, and it pays from its own weekly allowance, so a mix would have left you guessing which budget you were spending.

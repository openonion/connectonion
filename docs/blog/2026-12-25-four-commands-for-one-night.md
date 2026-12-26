# Four commands for one night

Every night REM does the same round of work. It reads new mail, fills pages, writes down decisions, translates and tags. `co rem catchup` runs that round when you ask for it.

Four of those steps were also commands of their own: `collect`, `abstract`, `translate` and `tag`. So the help page listed `catchup` and, right beside it, four parts of `catchup`. An agent that reads the page has to work out that they belong together before it can choose one. We counted 52 commands at the first level of `co rem`, and an agent that opens the help reads all of them.

Now there is one command. `co rem catchup` does the night, and `co rem catchup --only tag` does one step of it.

The obvious way to merge them was to give `catchup` every option the four steps have. But `translate` takes a language and a category, `collect` takes a source, and `tag` takes a kind and a name. One page would have explained them all, and most would be wrong for whatever you were running. So `--only` hands everything after it to that step. `co rem catchup --only tag --help` prints the tagging page and nothing else, and a flag from another step is refused.

The old names still work. We can't see which scripts call `co rem translate`, and a tidier help page is no reason to break one. The old name runs the same step and prints the new spelling on standard error, so JSON on standard output stays clean. Every "Next:" line now gives the new spelling too, which matters more than the notice. An agent copies the next command far more often than it reads why the last one moved.

This is the first step of a larger cut: 52 commands down to 24. The other two parts of the night, `investigate` and `deepen`, keep their own names for now, because `investigate` does much more than its nightly share.

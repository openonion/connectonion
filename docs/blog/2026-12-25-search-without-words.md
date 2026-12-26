# Search without words

An agent that wants to know what you decided about pricing had four places to look in REM. `co rem decisions` counted decision pages without naming one. `co rem list decisions` named them all. `co rem search pricing` looked everywhere, and `co rem reflections` held your corrections.

We noticed this while making drafts start from earlier decisions. The pages were there, written every night, and the commands beside them were good at counting. The one step we wanted agents to take, looking before they ask, was the step the help never mentioned.

So `search` now does the looking. With words, it finds the lines that hold them. Without words, it lists: every kind of page with its count, or one kind with `--in`. `co rem search "pricing" --in decisions` is the question an agent should ask first, and it stands in the help as an example with the reason above it.

`list` and `decisions` still work and print the new spelling. `reflections` went to a different place than we first planned. Those records are what `reflect` writes, so `co rem reflect` without a statement now reads them back. Search would have needed a rule for a kind of page that isn't a page.

One small thing helped a lot. Every command ends by naming the next one, and more than thirty of those lines said `list`. They are data in the code, a list of words, so one function now spells them the new way and none of those places had to change.

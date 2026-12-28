# A merge you can take back

REM makes a page for each address it meets, so one person can end up on two pages. Every
day a model reads pairs that look alike and answers whether they are the same person. A yes
folds one page into the other. The answer is sometimes wrong, and until now a wrong one
stayed: the old page was in `.state/archived/`, and nothing put it back.

```bash
co rem merge --undo people/alice-copy.md
```

## What comes back

The archived page returns byte for byte, and its name stops being an alias. Links in other
pages point to it again. Pages that had been merged into it earlier belong to it again.

The page that absorbed it is harder. The merge renumbers citations and joins facts into one
line, so taking single lines out later could leave a sentence citing a source that is gone.
The undo therefore does one of two things. If nothing has changed the page since the merge,
it gets its earlier text back. If something has, the page is left alone and the result says
`"kept_restored": false`: it still holds the other person's lines, and somebody has to
read it.

## It has to stay undone

Restoring two pages that look alike would only offer them to the same model again. The undo
records that the owner separated the pair, and the daily run never asks about it again.

That is also why only people can be undone. Two project pages are merged because they are the
same repository, by a rule and not a judgement. The next map would merge them again.

## Trying it

On a copy of a real notebook with 328 pages, four pairs of the most linked people were merged
and undone. Each merge changed links in five to nine pages, and after each undo every page
was identical to its earlier bytes. Five merges from before this change were undone too.
Their pages came back, but a merge that old kept no record of which links it had changed, so
those links stay as they are and the result says so with `"links_unknown": true`.

# A hundred people were not talking about us

*2026-12-26*

`co hn` started as the smallest connection on the list. Hacker News has a public API with no key, and a public search with no key. Three read-only commands, and an agent could check every morning whether anyone had mentioned us.

The first search came back with good news. "connectonion" appeared in 102 comments, the latest an hour old.

The latest was about Freenet. The one after it was about a Christmas tree with a thousand lights. Asked again a little later, the same search returned a thousand comments. Every one contained the word "connection", and none contained our name.

The search service forgives spelling mistakes unless told otherwise, and one letter is a small mistake. For a person typing in a box this is a kindness: they see the wrong results and look again. A scheduled agent has nobody looking. It would have reported 102 mentions, and tomorrow some other number.

With spelling tolerance off, the count is 0. That is the true answer, and `co hn` now gives it:

```bash
co hn search "connectonion" --since 1d --comments
```

```json
{"found": 0, "page": 1, "results": [], "note": "Nothing matches these words exactly. Try fewer words, or a longer --since."}
```

New names are often one letter away from a common word, so any product with one would have met the same crowd.

The other two commands are `co hn top` for the front page and `co hn show` for a discussion. `show` prints ten top-level comments in the order the page ranks them, and says how many it left out. Give it a comment's ID and it opens the replies.

`co hn` is experimental. If it misses something you can see on the site, write to aaron@openonion.ai.

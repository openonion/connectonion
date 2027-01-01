# Everything after the second equals sign

*2026-12-26*

Weibo published its own command line for agents in June. It signs in, searches, reads comments and posts. `co weibo` puts it next to the other places `co` can reach, so our part was small: pass the text on.

There are two usual ways to hand a text to a program. `--status "text"` has a known weakness: a text that starts with two dashes may be taken for the next option. `--status="text"` avoids that, so careful wrappers prefer it. We gave Weibo's own parser a link both ways:

```
--status "看 https://example.com/?a=1&b=2"   ->  看 https://example.com/?a=1&b=2
--status="看 https://example.com/?a=1&b=2"   ->  看 https://example.com/?a
```

The second form keeps the text up to the next equals sign and drops the rest without a word. A post with a tracking link would have gone out in public with half its address, and Weibo would have answered that all was well.

`co weibo` uses the first form. It joins the two only for a text that starts with dashes, and refuses a text that has both dashes in front and an equals sign, because neither form can carry it.

The name needed care too. The packages called plain `weibo-cli` on npm and PyPI are by other people, and the one on PyPI installs a command with exactly the name of Weibo's. `co` looks at where the program lives before it starts it.

Weibo keeps its list of calls on its server, and the list differs by plan. So `co weibo post` asks the list for the call that takes a text. If two fit, it names both and posts nothing.

`co weibo` is experimental. If a post looks wrong, write to aaron@openonion.ai with the command and what you saw.

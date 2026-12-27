# The command worked. The tutorial didn't.

I wanted the README to link to our setup guides, so I followed them the way a new reader would. The commands were right. The guides still failed in three places.

**In a fresh Codex.** `co youtube` worked in my terminal and failed inside Codex with "YouTube request failed". It read like a sign-in problem. Codex runs commands in a sandbox, and the sandbox had blocked the network. One line in `~/.codex/rules/default.rules` fixed it:

```python
prefix_rule(pattern=["co", "youtube"], decision="allow")
```

That rule allows `co youtube` and nothing else. The Codex guide now shows the error first, because that is what a reader will search for.

**On Python 3.10.** `pip install connectonion` succeeded, and then `co --version` crashed. Newer releases need Python 3.11, so pip had quietly picked 1.9.2, which breaks with today's typer. On 3.12 and 3.13 the same two commands work. Every guide that installs `co` now names the Python version before step one.

**On a busy inbox.** Our daily summary fetched mail with `co gmail inbox --since 1d --json`. The help promises everything in the window. It returned ten emails out of twelve, with `"truncated": true` in the JSON. A reader would have trusted a summary with two emails missing. The guide now adds `-n 100`, and the command has [its own issue](https://github.com/openonion/connectonion/issues/4048).

None of these showed up when I compared the guides with `--help`. We do that check too: a script compared 185 commands and their options with both the stable and preview releases. It catches a renamed flag. It can't tell you that the reader's computer is different from yours.

So each new guide ends with a sentence about what we ran and what we only read in the help. Several say we have not used a live account yet. I would rather a reader knew that before they started.

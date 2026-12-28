# The attachment that stayed behind

Alice hands Bob a small job with a CSV attached. Bob runs `co handoff open`,
his Codex starts, and its first report says:

```
Still open
- The CSV attachment is missing.
```

Alice had attached it. The server had it. Bob's Codex had simply been told not
to fetch it.

## One prefix

A handoff code starts with a version: `coh1.` to `coh4.`. From `coh3.` on, the
handoff waits on the server, and `co handoff accept <code>` fetches the brief,
the code, the files and the sender's session. Older codes carry none of that, so
`open` adds `--brief <file>` for them, and `accept` then keeps only the brief.

`open` decided which kind it had by asking whether the code starts with `coh3.`.
When handoffs became sealed in October the prefix became `coh4.`, and every new
handoff was treated as an old one. No error was shown. The person got a good
report about work whose files were not there.

Pasting the line into Codex by hand kept working, because that path never adds
`--brief`.

## What changed

`open` now reads the code and asks whether it names something to fetch, so the
next prefix cannot break it in the same way.

Fetching everything had a side effect. Inside Codex, `accept` also writes the
sender's conversation as a thread of its own, and `open` had just made that
thread. So `open` now passes `--no-thread`.

The old test had a made-up `coh3.xyz` in it, and stayed green for two months.
The new one sends a file, takes the exact command `open` gives the agent, runs
it, and looks for the file.

## The same command with Claude Code

`co handoff open --agent claude` did not start at all. It put the prompt after
`--allowedTools`, and Claude Code 2.1.358 reads whatever follows that option as
one more tool. The prompt now goes in on stdin.

Then Claude asked Alice to paste the CSV into an answer. Accept had saved it, but
outside the work folder, where Claude Code may not read. It may now read the
folder of this one handoff. It still cannot open the rest of `~/.co`, which holds
keys.

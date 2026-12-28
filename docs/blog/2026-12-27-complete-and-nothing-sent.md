# Complete, and nothing sent

A scheduled agent wrote a digest every morning and mailed it with
`co email send`. After an upgrade the send needed a permission nobody had
written down. The agent was refused, wrote its file, and finished:

```
✓ complete · 8.1k tokens · $0.012 · 41.0s
```

The mail stopped. The last line of the log looked the same as the day before.

"Complete" is true in a narrow sense: the model stopped by itself. It says
nothing about the calls that never ran. The refusal was in the log, some forty
lines higher, where nobody reads after a green tick.

## What changed

The summary now names them:

```
✓ complete · 8.1k tokens · $0.012 · 41.0s
  1 call was refused and did not run:
    bash: co email send bob@example.com Digest
```

Only refusals from the turn that just ended are listed. A command that ran and
failed is a different thing, and it is not in this list.

## What did not change

The exit code is still 0. An agent that is refused one command often finds
another way and finishes the job, and a scheduler that saw a failure there would
run the whole thing again. Whether an unattended run should fail on a refusal is
a choice for the person who schedules it.

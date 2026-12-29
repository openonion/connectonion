# Nobody was listening

Alice hands a task to Bob from her Codex session. Codex runs
`co handoff status <id> --wait` in the background and tells her it will be back
when Bob is done. Bob finishes. Alice's Codex says nothing until she asks,
"did Bob finish?"

The command had done its job. It returned. But Codex does not start a turn when
a background command ends, so there was nobody there to read the output. The
skill told the agent to make a promise that the program it runs in cannot keep.

## What already reached her

Since the Host watches handoffs its own identity sent, it mails the sender each
question and each result. That is the real notification, and it depends on two
things: a Host running for this agent, and an address to mail. `co handoff send`
mentioned neither.

## What changed

`send` now checks both and prints one line:

```
The Host on this machine mails alice@example.com when they ask something or finish.
```

or, when one of them is missing:

```
Nothing will tell you when they ask something or finish: no Host is running for
this agent (co host shows how to start it). Ask for the status when you want to know.
```

A Host that serves another agent does not count, because it reads another inbox.

The skill now tells the agent to say "ask me and I'll check" and to look when
the user next writes. Claude Code does start a turn when a background command
ends, so there the agent still waits as well.

Waiting is only useful if something wakes up at the end of it.

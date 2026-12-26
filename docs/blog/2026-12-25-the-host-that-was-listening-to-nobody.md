# The Host that was listening to nobody

You hand a piece of work to a colleague with `co handoff` and close your laptop's terminal. Their agent gets going, and halfway through it asks something only you can decide: which values are valid? The docs said that question would be mailed to you, because your Host is always on and checks for replies every minute.

The Host was on. We started one the way `co init` does, put a question in its inbox, and left it for more than two minutes. No mail went out, and its log said nothing about it.

The cause was a comparison of two folders. In October we had found a Host reading handoffs that belonged to somebody else's setup, and fixed it with a rule: watch the handoffs only if your folder is `~/.co`. But the Host that `co init` leaves running keeps its files one level down, in `~/.co/runtime/host`. It speaks with your key and it serves your notebook. By the letter of the rule, it was a stranger.

A folder was the wrong thing to compare. A handoff is sent under an identity, and the answer comes back to that identity, so now the Host that answers as that identity is the one that watches. A Host with a key of its own still sees nothing of yours, which is what the October rule was for.

Turning a watcher on for weeks at a time then showed what had been tolerable in one that ran for an afternoon. A single 502 from the server ended its thread, and every later question went unread. Two readers, the Host and `co handoff status`, could save over each other's notes and mail you the same thing twice. A handoff written from a notes file has no conversation to answer from, and there a question was printed in a log and told to no one. Each of these has a test that failed before the change.

The last one is small. The mail that says the work is done used the other agent's first words as its subject, so it could open with a path like `/home/bob/work/repo`, on a computer you have never seen. The subject is now the title you gave the handoff. What they wrote is inside.

We ran the same Host again, against a local stand-in for our server: one mail for the question, one for the result, and nothing more on the checks that followed. A real mailbox is the next thing to try.

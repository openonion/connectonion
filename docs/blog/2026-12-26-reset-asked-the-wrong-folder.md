# The folder reset did not ask about

*2026-12-26*

One computer can hold more than one ConnectOnion identity. You keep a second folder of keys, point `AGENT_CONFIG_PATH` at it, and every command acts as that identity. `co status` shows its address, `co env` reads its settings, `co auth` signs in as it.

`co reset` did not. It went straight to `~/.co`. So somebody who wanted to throw away a test identity, and had selected it properly, would have confirmed the reset and lost the keys of their main account. The test identity would have stayed exactly where it was.

We found this while running every command before a release, with two made-up identities in a temporary folder.

What made it worse is that the command told the truth about itself. The warning said `~/.co/keys/`, and that is the folder it deleted. But the text was fixed, the same words for everybody, so it read like a general description and not like the name of the folder about to go.

Now reset asks the same function as the rest of the commands which identity is selected, and the warning prints the path it got back. If you selected `/work/test/.co`, those are the words above the question.

A confirmation protects you only when it names the thing it is about to touch. One written in advance can be correct every day for a year, and still not be about you.

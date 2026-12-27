# Eleven verbs for one file

REM keeps a small file about each person or agent it deals with: who they are to you, what may be sent to them, what must never be mentioned. The file is maybe twenty lines long. `co rem policy` had eleven subcommands for it.

Each made sense on the day it was added. `open` opened a topic, `ask` marked one as ask-first, `never` added a forbidden word, `topic` did all three but as the owner. After any of the first two you had to run `compile`, or nothing you had written counted yet. Forgetting that step printed no error.

There are three now. `show` reads. `write` is what an agent may put down. `set` is the owner's own choice.

We could have gone to two, with a flag saying who is speaking. We kept `write` and `set` apart because the difference between them is the one thing in this file that matters. When an agent opens a topic it has to cite something you did, like a mail you sent that person yourself. When you choose, your word is the evidence. If those were one command with a `--by-owner` flag, an agent would sooner or later add the flag to make an error go away.

`compile` is gone as a step. Every write takes effect when it returns, and `show` rereads a file you edited by hand. The old names still work and print the new spelling.
